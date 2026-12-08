"""Rerank a search's candidates with Voyage rerank-3 over the API (task 5.2; ADR 0043, ADR 0041).

What `search_filings` (step 6a) and the eval's `--rerank` call, on the top 50 of hybrid search
(or of the multi-query merge), against the question text:

    from backend.search.rerank import VoyageReranker, rerank
    out = rerank("연구개발비용은 얼마인가요?", hits[:50], k=5, cutoff=None,
                 reranker=VoyageReranker.from_env())
    [r.hit for r in out.hits]   # best first; r.score, r.rank, r.pool_rank for the trace
    out.below_cutoff            # top-k passages the cutoff dropped, for the log (SPEC §10.3)
    out.fallback                # True: the call failed and `hits` is the pool's own order

The reranker reads each chunk as header + newline + content, the text both indexes hold. Equal
scores keep the pool order. The cutoff splits the top k: those at or above it are `hits`, the rest
`below_cutoff`; chunks past k are dropped by k, not by the cutoff. `CUTOFFS` holds the final values per
language of the reranked text (ADR 0055, set at task 6a.14 by `evals.rerank_eval`; `cutoff_for` picks
one), tied to `INSTRUCTION`; `provisional_cutoff` computes task 5.4's earlier rule. Cutoffs are kept per
mode (task 6b.7, ADR 0060 decision 1): `MODE_CUTOFFS["pipeline"]` is `CUTOFFS`; the agent's come from ADR 0055
decision 8's rule rerun on its own searches (task 6b.9), with the evidence check's floors (`MODE_FLOORS`).

A failure never raises (ADR 0029, ADR 0043 decision 4, ADR 0048): a 429 or 5xx is retried once after a
short wait if the 2 s total deadline still has room; a timeout, any other HTTP error, a second failure
or a response missing a score returns the pool's top k in its own order, flagged with `fallback` and
the error, unscored (so no cutoff applies; 6b's evidence check sends it to the LLM grade, ADR 0055), and
logged as a `rerank_fallback` warning. `retried` marks a call that needed the retry. Callers count both.

Shared across parallel loops (task 6b.5, ADR 0061 decisions 7 and 8): every Voyage request first waits
for room in `PACER`, one token bucket per process at 80% of rerank-3's limits (2M tokens and 2,000
requests a minute at our tier, https://docs.voyageai.com/docs/rate-limits), reserving an upper estimate
(Voyage counts query tokens × documents + the documents' tokens, and a character is at least a token)
that the reply's `usage.total_tokens` then replaces. `CachedReranker` keeps scores on disk keyed by
reranker, instruction, query and each candidate's text hash in order, so a changed chunk misses; a hit
bills nothing (`total_tokens` 0, `cached`). Failures are never cached. The waits and caches are per
process, so eval runs go one process at a time.

Voyage's REST reference (checked 2026-11-28, as in task 5.1's API spike):
https://docs.voyageai.com/reference/reranker-api — `POST /v1/rerank` with `model`, `query`,
`documents`, `truncation`; the reply lists `data[].index` / `data[].relevance_score` best first,
plus `model` and `usage.total_tokens`. Instructions go inside `query`, before the question
(https://docs.voyageai.com/docs/reranker). The reply is checked before use (untrusted input).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import random
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol

import httpx
from dotenv import load_dotenv

from backend.llm.settings import MAX_LOOPS
from backend.search.embed import embed_text

log = logging.getLogger("rerank")

URL = "https://api.voyageai.com/v1/rerank"
MODEL = "rerank-3"
TIMEOUT_S = 2.0  # on the request path, in total, the retry included (httpx's own timeout is per phase)
# One retry inside TIMEOUT_S on a status that can pass (ADR 0048, amending ADR 0043 decision 4): Voyage
# answers a rate limit with 429 and asks callers to pace (https://docs.voyageai.com/docs/rate-limits).
RETRY_STATUSES = (429, 500, 502, 503, 504)
RETRY_WAIT_S = 0.25  # plus up to as much again of jitter, so parallel searches don't retry in step
RETRIED_NOTE = "rerank: failed after one retry (ADR 0048)"  # added to the error; rerank() counts it
MIN_RETRY_S = 0.8  # the retry needs at least this much of the deadline left (rerank p95 ~0.7 s, task 5.3)
# Frozen with ADR 0043: changing it shifts scores, so the cutoff is tied to it.
INSTRUCTION = (
    "Rank passages from Korean company filings. A passage is relevant only if it contains the "
    "specific figure, table row or statement that answers the question; a general overview of the "
    "same topic is not relevant."
)
# ADR 0055's rule over the resolved development run and the probes' tuning half (task 6a.14,
# evals/results/2026-12-01T155038_cutoff.json); tied to INSTRUCTION. English: the paired offset.
CUTOFFS = {"ko": 0.6666, "en": 0.649}
# Agent mode's own (ADR 0055 decision 8, task 6b.9): the same rule on the research loop's searches,
# evals/results/2026-12-03T201552_cutoff_agent.json. English: its own value.
MODE_CUTOFFS = {"pipeline": CUTOFFS, "agent": {"ko": 0.6669, "en": 0.5714}}
# The evidence check's floor (ADR 0055 decision 8, same run): under it a sub-question fails with no LLM
# grade; between it and the cutoff the grader decides (task 6b.9). Pipeline mode has no evidence check.
FLOORS = {"ko": 0.6089, "en": 0.5913}
MODE_FLOORS = {"pipeline": FLOORS, "agent": {"ko": 0.6318, "en": 0.5363}}  # the same run
CACHE_DIR = Path(__file__).resolve().parents[2] / "data" / "cache" / "rerank"  # git-ignored


@dataclass(frozen=True)
class Scored:
    """A reranker's reply: one score per document in the order sent, the model that served it, and
    the tokens it counted (None when not reported); `retried` when the first try failed and the retry
    served it."""

    scores: list[float]
    model: str | None
    total_tokens: int | None
    retried: bool = False
    cached: bool = False  # served from the disk cache: nothing billed, `total_tokens` 0


class Reranker(Protocol):
    id: str  # e.g. "voyage/rerank-3", recorded on traces and eval results

    def score(self, query: str, documents: Sequence[str]) -> Scored:
        """Scores in document order; raises on any failure (rerank() turns that into a fallback)."""
        ...


@dataclass(frozen=True)
class RerankedHit:
    """A candidate after reranking: 1-based new rank and its 1-based rank in the pool it was given.
    `score` is None on a fallback."""

    hit: Any
    score: float | None
    rank: int
    pool_rank: int


@dataclass(frozen=True)
class Reranked:
    hits: list[RerankedHit]
    below_cutoff: list[RerankedHit]
    fallback: bool
    error: str | None
    model: str | None
    total_tokens: int | None
    ms: float
    retried: bool = False  # the reranker retried once (ADR 0048), whether or not the retry worked
    cached: bool = False  # the scores came from the disk cache (no Voyage call, no tokens billed)


def rerank(
    query: str, hits: Sequence[Any], k: int, cutoff: float | None = None, *, reranker: Reranker
) -> Reranked:
    """The k best of `hits` for `query` by the reranker's score, split by `cutoff`; on any failure
    the pool's own top k, flagged. `hits` need `header` and `content`."""
    if k < 1:
        raise ValueError(f"k must be at least 1, got {k}")
    start = time.perf_counter()
    if not hits:
        return Reranked([], [], False, None, None, None, 0.0)
    scored = None
    try:
        scored = reranker.score(query, [embed_text(h.header, h.content, "full") for h in hits])
        if len(scored.scores) != len(hits):
            raise ValueError(f"{len(scored.scores)} scores for {len(hits)} candidates")
    except (httpx.HTTPError, ValueError) as exc:
        ms = _ms(start)
        retried = RETRIED_NOTE in getattr(exc, "__notes__", ()) or bool(scored and scored.retried)
        error = f"{type(exc).__name__}: {str(exc)[:300]}"
        log.warning(
            "rerank_fallback",
            extra={
                "fields": {
                    "reranker": reranker.id,
                    "candidates": len(hits),
                    "error_type": type(exc).__name__,
                    "error": str(exc)[:300],
                    "retried": retried,
                    "ms": ms,
                }
            },
        )
        top = [RerankedHit(h, None, n, n) for n, h in enumerate(hits[:k], start=1)]
        return Reranked(top, [], True, error, None, None, ms, retried)
    order = sorted(range(len(hits)), key=lambda i: (-scored.scores[i], i))
    ranked = [RerankedHit(hits[i], scored.scores[i], n, i + 1) for n, i in enumerate(order[:k], start=1)]
    kept = [r for r in ranked if cutoff is None or r.score >= cutoff]
    below = [r for r in ranked if cutoff is not None and r.score < cutoff]
    return Reranked(
        kept, below, False, None, scored.model, scored.total_tokens, _ms(start), scored.retried, scored.cached
    )


def text_language(text: str) -> str:
    """The language a cutoff is chosen by (ADR 0055 decision 2): "ko" when the text sent to the
    reranker holds any Hangul syllable (a Korean question full of English terms stays Korean), else "en"."""
    return "ko" if any("\uac00" <= ch <= "\ud7a3" for ch in text) else "en"


def cutoff_for(text: str, mode: str = "pipeline") -> float:
    """The cutoff for a search whose reranked text is `text` (ADR 0055 decision 2), in `mode`'s table."""
    return MODE_CUTOFFS[mode][text_language(text)]


def floor_for(text: str, mode: str = "agent") -> float:
    """The evidence check's floor for a search reranked against `text`, in `mode`'s table."""
    return MODE_FLOORS[mode][text_language(text)]


def provisional_cutoff(best: Sequence[float | None], keep: float = 0.95) -> float | None:
    """The highest score cutoff that keeps an expected source at or above it for at least `keep` of
    the sub-questions (task 5.4, ADR 0041 decision 5). `best` holds each answerable sub-question's
    best expected-source score; None (its source never reached the reranker) counts as dropped at any
    cutoff. None when no cutoff keeps that share."""
    if not best:
        raise ValueError("no sub-questions to set a cutoff on")
    needed = kept_needed(len(best), keep)
    scores = sorted((s for s in best if s is not None), reverse=True)
    return scores[needed - 1] if len(scores) >= needed else None


def kept_needed(n: int, keep: float) -> int:
    """How many of n sub-questions a cutoff must keep for a share of `keep` (rounded up, at least 1)."""
    if not 0 < keep <= 1:
        raise ValueError(f"keep must be in (0, 1], got {keep}")
    return max(1, math.ceil(round(keep * n, 9)))


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


class Pacer:
    """A token bucket shared by every thread of the process: at most `tokens_per_window` tokens and
    `requests_per_window` requests per `window_s`, refilled continuously. `acquire` waits for room and
    returns the seconds waited; a request larger than the whole window waits for a full bucket."""

    def __init__(
        self,
        tokens_per_window: int,
        requests_per_window: int,
        *,
        window_s: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.tokens_per_window = tokens_per_window
        self.requests_per_window = requests_per_window
        self.window_s = window_s
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._tokens = float(tokens_per_window)
        self._requests = float(requests_per_window)
        self._at = clock()

    def _refill(self) -> None:
        now = self._clock()
        share = (now - self._at) / self.window_s
        self._at = now
        self._tokens = min(self.tokens_per_window, self._tokens + share * self.tokens_per_window)
        self._requests = min(self.requests_per_window, self._requests + share * self.requests_per_window)

    def acquire(self, tokens: int) -> float:
        need = min(tokens, self.tokens_per_window)
        waited = 0.0
        while True:
            with self._lock:
                self._refill()
                if self._tokens >= need and self._requests >= 1:
                    self._tokens -= tokens  # the whole request, so an oversized one is paid back later
                    self._requests -= 1
                    return waited
                wait = (
                    max(
                        (need - self._tokens) / self.tokens_per_window,
                        (1 - self._requests) / self.requests_per_window,
                    )
                    * self.window_s
                )
            self._sleep(wait)
            waited += wait

    def settle(self, estimated: int, actual: int) -> None:
        """Replace an acquired estimate with the tokens Voyage counted."""
        with self._lock:
            self._tokens = min(self.tokens_per_window, self._tokens + estimated - actual)


PACER = Pacer(1_600_000, 1_600)  # 80% of rerank-3's 2M tokens and 2,000 requests a minute (ADR 0061)


def estimate_tokens(query: str, documents: Sequence[str]) -> int:
    """An upper estimate of what Voyage bills: query × documents + the documents, a character each."""
    return len(query) * len(documents) + sum(len(d) for d in documents)


class CachedReranker:
    """Any reranker with its successful replies kept on disk, one JSON file per key: reranker id,
    instruction, query and each document's SHA-256 in order. An unreadable or mismatched entry is
    scored again and replaced; files are written whole (temp file + rename), so parallel threads are safe."""

    def __init__(self, inner: Reranker, directory: Path = CACHE_DIR):
        self.inner = inner
        self.id = inner.id
        self.directory = Path(directory)

    def _path(self, query: str, documents: Sequence[str]) -> Path:
        key = json.dumps(
            {
                "reranker": self.inner.id,
                "instruction": INSTRUCTION,
                "query": query,
                "documents": [hashlib.sha256(d.encode("utf-8")).hexdigest() for d in documents],
            },
            ensure_ascii=False,
        )
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return self.directory / digest[:2] / f"{digest}.json"

    def score(self, query: str, documents: Sequence[str]) -> Scored:
        documents = list(documents)
        path = self._path(query, documents)
        if hit := _read_entry(path, len(documents)):
            return hit
        scored = self.inner.score(query, documents)
        if len(scored.scores) == len(documents):
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
                tmp.write_text(json.dumps({"scores": scored.scores, "model": scored.model}))
                os.replace(tmp, path)
            except OSError as exc:  # a full or read-only disk costs the cache, never the search
                log.warning("rerank_cache_write_failed", extra={"fields": {"error": str(exc)[:300]}})
        return scored


def _read_entry(path: Path, n: int) -> Scored | None:
    try:
        body = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(body, dict):
        return None
    scores, model = body.get("scores"), body.get("model")
    if (
        not isinstance(scores, list)
        or len(scores) != n
        or not all(
            isinstance(x, int | float) and not isinstance(x, bool) and math.isfinite(x) for x in scores
        )
    ):
        return None
    return Scored([float(x) for x in scores], model if isinstance(model, str) else None, 0, cached=True)


class VoyageReranker:
    """Voyage rerank-3 over HTTPS with the frozen instruction, a 2 s total deadline and one retry.

    httpx's timeout applies to each phase (connect, write, each read) and a read restarts on every
    chunk, so each try runs on a worker thread and is abandoned once its share of `deadline_s` passes;
    the abandoned request still ends within httpx's per-phase timeout. Missing the deadline raises
    `httpx.ReadTimeout`, which `rerank()` turns into a fallback, and is not retried (no time is left).
    A status in `RETRY_STATUSES` is retried once after `RETRY_WAIT_S` plus jitter, with the time left,
    when at least `MIN_RETRY_S` remains (ADR 0048); an error raised after a retry carries
    `RETRIED_NOTE` in its notes. `sleep`, `clock` and `jitter` are injectable for tests."""

    id = f"voyage/{MODEL}"

    def __init__(
        self,
        api_key: str,
        client: httpx.Client | None = None,
        deadline_s: float = TIMEOUT_S,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        jitter: Callable[[], float] = random.random,
        pacer: Pacer | None = None,
    ):
        self._key = api_key
        self._pacer = pacer or PACER
        self._client = client or httpx.Client()
        self.deadline_s = deadline_s
        self._sleep = sleep
        self._clock = clock
        self._jitter = jitter
        # one worker per parallel research loop (ADR 0061: `MAX_LOOPS`), so loops starting together don't
        # queue here while their deadlines run (task 6b.11); an abandoned request still holds its worker
        # until httpx's own timeout
        self._pool = ThreadPoolExecutor(max_workers=MAX_LOOPS, thread_name_prefix="rerank")

    @classmethod
    def from_env(cls) -> VoyageReranker:
        load_dotenv()
        key = os.getenv("VOYAGE_API_KEY", "").strip()
        if not key:
            raise RuntimeError("VOYAGE_API_KEY is not set in .env")
        return cls(key)

    def score(self, query: str, documents: Sequence[str]) -> Scored:
        documents = list(documents)
        estimate = estimate_tokens(f"{INSTRUCTION}\n{query}", documents)
        self._pacer.acquire(estimate)  # before the deadline starts: a wait for room is not a timeout
        start = self._clock()
        response = self._try(query, documents, self.deadline_s)
        retried = False
        if response.status_code in RETRY_STATUSES:
            wait = RETRY_WAIT_S * (1 + self._jitter())
            left = self.deadline_s - (self._clock() - start) - wait
            if left >= MIN_RETRY_S:
                self._sleep(wait)
                self._pacer.acquire(estimate)
                retried = True
                try:
                    response = self._try(query, documents, left)
                except httpx.HTTPError as exc:
                    exc.add_note(RETRIED_NOTE)
                    raise
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if retried:
                exc.add_note(RETRIED_NOTE)
            raise
        try:
            scored = _parse(response.json(), len(documents))
        except ValueError as exc:  # a malformed reply (bad JSON is a ValueError too)
            if retried:
                exc.add_note(RETRIED_NOTE)
            raise
        if scored.total_tokens is not None:
            self._pacer.settle(estimate, scored.total_tokens)
        return replace(scored, retried=retried)

    def _try(self, query: str, documents: list[str], timeout_s: float) -> httpx.Response:
        future = self._pool.submit(self._post, query, documents, timeout_s)
        try:
            return future.result(timeout=timeout_s)
        except FutureTimeout:
            future.cancel()
            raise httpx.ReadTimeout(f"no reply within {self.deadline_s} s in total") from None

    def _post(self, query: str, documents: list[str], timeout_s: float) -> httpx.Response:
        return self._client.post(
            URL,
            json={
                "model": MODEL,
                "query": f"{INSTRUCTION}\n{query}",
                "documents": documents,
                "truncation": True,
            },
            headers={"Authorization": f"Bearer {self._key}"},
            timeout=timeout_s,
        )


def _parse(body: Any, n: int) -> Scored:
    """Scores in the order sent, checked: every document scored exactly once, by its index in range,
    each score a finite number (Python's json reads NaN and Infinity)."""
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, list):
        raise ValueError("reply has no data list")
    by_index: dict[int, float] = {}
    for item in data:
        if not isinstance(item, dict):
            raise ValueError(f"bad item in reply: {str(item)[:100]}")
        index, score = item.get("index"), item.get("relevance_score")
        if (
            not isinstance(index, int)
            or isinstance(index, bool)
            or isinstance(score, bool)
            or not isinstance(score, int | float)
            or not math.isfinite(score)
        ):
            raise ValueError(f"bad item in reply: {str(item)[:100]}")
        if not 0 <= index < n:
            raise ValueError(f"index {index} out of range for {n} documents")
        if index in by_index:
            raise ValueError(f"document {index} scored twice")
        by_index[index] = float(score)
    if missing := [i for i in range(n) if i not in by_index]:
        raise ValueError(f"no score for documents {missing[:10]}")
    usage = body.get("usage")
    tokens = usage.get("total_tokens") if isinstance(usage, dict) else None
    model = body.get("model")
    return Scored(
        [by_index[i] for i in range(n)],
        model=model if isinstance(model, str) else None,
        total_tokens=tokens if isinstance(tokens, int) else None,
    )


def settings(reranker: Reranker, depth: int) -> dict:
    """What a trace or eval result records about the reranker (the served model and tokens are
    recorded per call)."""
    return {
        "id": reranker.id,
        "instruction": INSTRUCTION,
        "depth": depth,
        "timeout_s": TIMEOUT_S,
        "retries": 1,
        "retry_on": list(RETRY_STATUSES),
    }
