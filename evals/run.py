"""Run the retrieval eval: search every question on the corpus snapshot, score passage recall@k by
quote containment, and save a dated result to `evals/results/` (SPEC §12.3, §12.5).

    uv run python -m evals.run                       # development set, evals/testset.jsonl
    uv run python -m evals.run --set held_out        # only at the step 7 and step 9 runs (ADR 0020)
    uv run python -m evals.run --testset evals/sample_questions.jsonl
    uv run python -m evals.run --periods             # also limit search to the expected periods
    uv run python -m evals.run --periods --split     # one search per company × period (task 4.0)
    uv run --group embed python -m evals.run --layer vector --periods --split --companies 005930,214150,105560
                                                     # vector search on the embedded slice (task 4.4)
    uv run --group embed python -m evals.run --layer hybrid --periods --split --companies 005930,214150,105560
                                                     # keyword + vector merged by RRF (task 4.5)

Each question is searched as written; a follow-up is searched with its earlier user turns in
front. Search is limited to the snapshot's filings and the question's expected companies
(perfect query understanding, so the layer table measures search alone). With --periods, search
is also limited to the expected periods (regular reports) or filing dates (event questions): what
step 6's query understanding will supply, reported as its own row so a layer's gain is not mixed
with the filter's. A question with both a period and a date range keeps the company filter only,
since one search can't ask for "this report or that event". With --split, a question gets one
search per company (and, with --periods, per period or event) of its expected sources, the way
the agent will split a comparison into sub-questions (SPEC §10.3, ADR 0034); each source is
ranked within its own search. The question text stays the same in every search: the agent's
sub-question wording arrives in step 6, so the split rows measure what the filters add. English duplicates
are summarised separately from the Korean questions. Compare two runs with `evals.compare`.

--layer picks the search: keyword (BM25, the default), vector (the active embedding model; needs
the `embed` dependency group) or hybrid (both, top 100 each, merged by RRF; also needs `embed`).
--scan picks the vector scan (hnsw by default, task 4.7; exact is the reference). --variant picks
what the vector layer searches for tables (task 4.8): `full` (the active vectors), `labels` (table
chunks embedded as words only) or `no-notes` (full, with table chunks under a notes section left out
of vector search; keyword still finds them). --rewrites (task 4.9) searches each question's cached
report-term queries (`evals.rewrite`) instead of its text, under the same filters, and merges the
lists by equal RRF; --with-question also searches the question itself (the control).
--rerank (task 5.2; hybrid layer only, needs VOYAGE_API_KEY) reranks the top --rerank-depth (50, ADR
0041; 100 reported) of each search's pool with Voyage rerank-3 against the question text (also with
--rewrites); the rest of the pool follows in its own order and no cutoff applies, so recall (R@100
added) is scored before any cutoff. Rerank calls are timed apart from search; a failed call keeps
the pool order and is counted as a fallback, by error type; in the eval only, it is first retried
(--rerank-retries, default 3, after a 5 s doubling wait) so every search is really reranked.
Each reranked search saves its expected sources' ranks and scores and its top 5 scores; with --split,
the run also saves and prints the provisional score cutoff (task 5.4, `cutoff_report`): the highest
that keeps an expected source for 95% of the sub-questions with one in the top 5, with the misses
counted apart, the share of all sub-questions it keeps, and what step 6a's evidence check would do.
Every run also counts near-duplicates in each search's top 10 (a chunk repeating word for word one
listed above it from another filing of the same company).
--companies (stock codes) scores only the questions whose sources all sit in those companies: the
way to compare layers while only some companies are embedded (task 4.3's slice).

The result records what produced it: git commit (and whether the tree had uncommitted changes),
test set and snapshot hashes, corpus size, and the search settings. Latency is kept per search
(median, p95, max; S5) with question embedding done up front and timed apart, so a search's time is
the database's alone.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path

import psycopg

from backend.ingest import store
from backend.ingest.dart_client import REPO_ROOT
from backend.search import embed, hybrid, keyword, rerank, vector
from backend.search.keyword import SearchFilters
from evals.scoring import (
    Retrieved,
    normalise,
    question_ranks,
    quote_in_chunks,
    recall_at_k,
    source_rank,
    summarise_by_type,
)
from evals.snapshot import SNAPSHOT_PATH, Snapshot, load_snapshot, missing_filings
from evals.testset import Question, load_testset

TESTSET_PATH = REPO_ROOT / "evals" / "testset.jsonl"
RESULTS_DIR = REPO_ROOT / "evals" / "results"
K_VALUES = (5, 10, 20, 50)  # 50: the reranker's candidate pool (ADR 0034)
RERANK_K_VALUES = (*K_VALUES, 100)  # with --rerank: R@100 is the whole pool's recall
RERANK_DEPTHS = (50, 100)  # 50 fixed by ADR 0041; 100 reported
TABLE_VARIANTS = ("full", "labels", "no-notes")  # task 4.8

Search = Callable[[str, SearchFilters, int], Sequence[Retrieved]]


class CachedEmbedder:
    """Embeds each distinct text once (split runs search the same question several times), and loads
    the model only when the first text needs it."""

    def __init__(self, load: Callable[[], embed.Embedder]):
        self._load = load
        self._model: embed.Embedder | None = None
        self._vectors: dict[str, list[float]] = {}

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        missing = [t for t in dict.fromkeys(texts) if t not in self._vectors]
        if missing:
            if self._model is None:
                self._model = self._load()
            self._vectors.update(zip(missing, self._model.embed(missing), strict=True))
        return [self._vectors[t] for t in texts]


def in_companies(
    questions: Sequence[Question], snapshot: Snapshot, stock_codes: Sequence[str]
) -> list[Question]:
    """The questions with at least one source, all of them in filings of these companies."""
    company = {f.rcept_no: f.stock_code for f in snapshot.filings}
    wanted = set(stock_codes)
    return [q for q in questions if q.sources and all(company.get(s.rcept_no) in wanted for s in q.sources)]


def search_text(question: Question) -> str:
    """What gets searched: the question, after any earlier user turns (follow-ups)."""
    return " ".join([t.text for t in question.turns if t.role == "user"] + [question.question])


def filters_for(question: Question, snapshot: Snapshot, periods: bool = False) -> SearchFilters:
    """The snapshot's filings, narrowed to the expected companies that are in it (an uncovered
    company in a partial question narrows nothing). With `periods`, also to the expected periods,
    or for an event question to its filing dates; a question with both keeps companies only."""
    codes = snapshot.corp_codes
    filters = SearchFilters(
        rcept_nos=snapshot.rcept_nos,
        corp_codes=tuple(codes[c] for c in question.query.companies if c in codes),
    )
    query = question.query
    if not periods or (query.periods and query.date_range):
        return filters
    if query.periods:
        return replace(
            filters,
            fiscal_years=tuple(sorted({int(p[:4]) for p in query.periods})),
            periods=tuple(sorted({p[4:] for p in query.periods})),
        )
    if query.date_range:
        start, end = query.date_range
        return replace(filters, report_types=("주요사항보고서",), filed_from=start, filed_to=end)
    return filters


def split_filters(
    question: Question, snapshot: Snapshot, periods: bool = False
) -> list[tuple[SearchFilters, list[int]]]:
    """One search per sub-question: the question's sources grouped by their filing's company and,
    with `periods`, its period (regular reports) or event filings within the question's date range.
    Returns each group's filters with the indexes of its sources, in order of first appearance."""
    by_receipt = {f.rcept_no: f for f in snapshot.filings}
    groups: dict[tuple, tuple[SearchFilters, list[int]]] = {}
    for i, source in enumerate(question.sources):
        filing = by_receipt.get(source.rcept_no)
        if filing is None:
            raise ValueError(f"{question.id}: source {source.rcept_no} is not in the corpus snapshot")
        filters = SearchFilters(rcept_nos=snapshot.rcept_nos, corp_codes=(filing.corp_code,))
        key: tuple = (filing.corp_code,)
        if periods and (period := filing.period_key):
            key += (period,)
            filters = replace(filters, fiscal_years=(int(period[:4]),), periods=(period[4:],))
        elif periods:
            key += ("event",)
            filters = replace(filters, report_types=("주요사항보고서",))
            if question.query.date_range:
                filters = replace(
                    filters, filed_from=question.query.date_range[0], filed_to=question.query.date_range[1]
                )
        groups.setdefault(key, (filters, []))[1].append(i)
    return list(groups.values())


class Timed:
    """Wraps a search and keeps each call's milliseconds."""

    def __init__(self, search: Search):
        self._search = search
        self.ms: list[float] = []

    def __call__(self, query: str, filters: SearchFilters, k: int) -> Sequence[Retrieved]:
        start = time.perf_counter()
        try:
            return self._search(query, filters, k)
        finally:
            self.ms.append(round((time.perf_counter() - start) * 1000, 1))


def duplicate_slots(retrieved: Sequence[Retrieved], company: dict[str, str], n: int = 10) -> int:
    """Top-n slots whose text repeats word for word (whitespace collapsed) a chunk listed above it
    from another filing of the same company (SPEC §15 item 6, the step 3 measure)."""
    seen: dict[tuple[str | None, str], set[str]] = {}
    count = 0
    for r in retrieved[:n]:
        filings = seen.setdefault((company.get(r.rcept_no), normalise(r.content)), set())
        count += bool(filings - {r.rcept_no})
        filings.add(r.rcept_no)
    return count


def near_duplicates(records: Sequence[dict], n: int = 10) -> dict:
    """Over the Korean questions' searches: top-n slots filled, how many are near-duplicates, and
    how many questions have at least one."""
    korean = [r for r in records if r.get("language", "ko") == "ko" and r["searches"]]
    return {
        "slots": sum(r["slots_top10"] for r in korean),
        "duplicates": sum(sum(r["dup_top10"]) for r in korean),
        "questions": len(korean),
        "with_duplicates": sum(1 for r in korean if sum(r["dup_top10"])),
    }


RETRY_WAIT_S = 5.0  # eval only: first wait before retrying a failed rerank call, doubling each time
EVAL_RERANK_RETRIES = 3  # --rerank-retries default (task 5.3, owner); the request path never retries


def _error_type(out: rerank.Reranked) -> str | None:
    return out.error.split(":", 1)[0] if out.error else None


class Reorder:
    """Reranks the top `depth` of each search's pool against the question text; the rest of the pool
    follows in its own order, so recall is scored before any cutoff and R@100 stays the pool's.
    A call that falls back is retried up to `retries` times after a doubling wait (eval only, so
    every search is really reranked; the first try's fallbacks are counted as the request path would
    see them). Keeps each search's milliseconds (the last try), fallback flags, served model and
    tokens."""

    def __init__(
        self,
        reranker: rerank.Reranker,
        depth: int,
        retries: int = 0,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.reranker = reranker
        self.depth = depth
        self.retries = retries
        self._sleep = sleep
        self.calls: list[dict] = []
        self.last_scores: list[float | None] = []
        self.last_fallback = False

    def __call__(self, query: str, pool: Sequence[Retrieved]) -> list[Retrieved]:
        out = first = rerank.rerank(query, pool[: self.depth], k=self.depth, reranker=self.reranker)
        for attempt in range(self.retries):
            if not out.fallback:
                break
            self._sleep(RETRY_WAIT_S * 2**attempt)
            out = rerank.rerank(query, pool[: self.depth], k=self.depth, reranker=self.reranker)
        self.calls.append(
            {
                "ms": out.ms,
                "fallback": out.fallback,
                "error_type": _error_type(out),
                "first_try_fallback": first.fallback,
                "first_try_error_type": _error_type(first),
                "model": out.model,
                "total_tokens": out.total_tokens,
            }
        )
        self.last_scores = [r.score for r in out.hits]  # aligned with the reranked head; None on a fallback
        self.last_fallback = out.fallback
        return [r.hit for r in out.hits] + list(pool[self.depth :])

    def settings(self) -> dict:
        return rerank.settings(self.reranker, self.depth) | {
            "eval_retries": self.retries,
            "served_models": sorted({c["model"] for c in self.calls if c["model"]}),
            "total_tokens": sum(c["total_tokens"] or 0 for c in self.calls),
            "calls": len(self.calls),
            "first_try_fallbacks": sum(c["first_try_fallback"] for c in self.calls),
            "first_try_errors": dict(
                Counter(c["first_try_error_type"] for c in self.calls if c["first_try_fallback"])
            ),
            "fallbacks": sum(c["fallback"] for c in self.calls),
            "fallback_errors": dict(Counter(c["error_type"] for c in self.calls if c["fallback"])),
        }


def _search_split(question: Question, snapshot: Snapshot, search: Search, k: int, periods: bool):
    """Each source's rank within its own group's search, each search's source indexes, and the first
    search's results."""
    ranks: list[int | None] = [None] * len(question.sources)
    groups = split_filters(question, snapshot, periods)
    first: Sequence[Retrieved] = []
    for n, (filters, indexes) in enumerate(groups):
        retrieved = search(search_text(question), filters, k)
        first = retrieved if n == 0 else first
        for i in indexes:
            ranks[i] = source_rank(question.sources[i], retrieved)
    return ranks, [indexes for _, indexes in groups], first


def score_questions(
    questions: Sequence[Question],
    snapshot: Snapshot,
    search: Search,
    k_values: Sequence[int] = K_VALUES,
    periods: bool = False,
    split: bool = False,
    reorder: Reorder | None = None,
) -> list[dict]:
    """One record per question: each source's rank, recall at each k, the top chunks (of the first
    search, when split), the number of searches, latency per question and per search. With
    `reorder`, each search's pool is reranked, timed apart from the search."""
    records = []
    company = {f.rcept_no: f.corp_code for f in snapshot.filings}
    for q in questions:
        timed = Timed(search)
        before = len(reorder.calls) if reorder else 0
        dups: list[int] = []
        slots: list[int] = []
        scored: list[tuple[list[float | None], bool]] = []  # per search, with reorder

        def find(
            text: str,
            filters: SearchFilters,
            k: int,
            timed: Timed = timed,
            dups=dups,
            slots=slots,
            scored=scored,
        ) -> Sequence[Retrieved]:
            pool = timed(text, filters, k)
            found = reorder(text, pool) if reorder else pool
            if reorder:
                scored.append((reorder.last_scores, reorder.last_fallback))
            dups.append(duplicate_slots(found, company))
            slots.append(min(len(found), 10))
            return found

        start = time.monotonic()
        if not q.sources:
            ranks, groups, retrieved = [], [], []
        elif split:
            ranks, groups, retrieved = _search_split(q, snapshot, find, max(k_values), periods)
        else:
            retrieved = find(search_text(q), filters_for(q, snapshot, periods), max(k_values))
            ranks, groups = question_ranks(q, retrieved), [list(range(len(q.sources)))]
        searches = len(groups)
        ms = round((time.monotonic() - start) * 1000, 1)
        reranked = (
            {
                "rerank_ms": [c["ms"] for c in reorder.calls[before:]],
                "rerank_fallbacks": sum(c["fallback"] for c in reorder.calls[before:]),
                "rerank_scores": [
                    expected_scores(scores, fallback, [ranks[i] for i in indexes])
                    for (scores, fallback), indexes in zip(scored, groups, strict=True)
                ],
            }
            if reorder
            else {}
        )
        records.append(
            reranked
            | {
                "id": q.id,
                "type": q.type,
                "language": q.language,
                "title_overlap": q.title_overlap,
                "tags": sorted(q.tags),
                "sources": len(q.sources),
                "ranks": ranks,
                "recall": {str(k): recall_at_k(ranks, k) for k in k_values},
                "top": [f"{r.rcept_no}#{r.chunk_index}" for r in retrieved[:5]],
                "searches": searches,
                "ms": ms,
                "search_ms": timed.ms,
                "dup_top10": dups,
                "slots_top10": sum(slots),
            }
        )
    return records


def expected_scores(scores: Sequence[float | None], fallback: bool, ranks: Sequence[int | None]) -> dict:
    """One search's rerank scores (task 5.4): each expected source's rank and the score at that rank
    (None past the reranked depth or not found; for a quote split over two chunks, the rank and score
    of the later one), the top 5 scores, and whether the call fell back (then nothing is scored)."""
    return {
        "ranks": list(ranks),
        "expected": [scores[r - 1] if r is not None and r <= len(scores) else None for r in ranks],
        "top5": list(scores[:5]),
        "fallback": fallback,
    }


CUTOFF_KEEP = 0.95  # ADR 0041 decision 5
CUTOFF_TOP_K = 5  # step 6a reads the reranked top 5 (SPEC §3's default k); the cutoff splits those
CUTOFF_NOTE = (
    "tied to the reranker instruction (ADR 0043): changing it shifts scores; step 6a's probe set"
    " sets the final value and the refusal side"
)


def _percentile(values: Sequence[float], p: float) -> float:
    """Nearest-rank percentile of sorted `values`."""
    return values[max(0, math.ceil(p / 100 * len(values)) - 1)]


def _in_top(search: dict, k: int) -> list[float]:
    """The scores of a search's expected sources ranked within the top k."""
    return [x for r, x in zip(search["ranks"], search["expected"], strict=True) if r is not None and r <= k]


def _top_max(search: dict) -> float:
    return max((x for x in search["top5"] if x is not None), default=float("-inf"))


def round_down(x: float, places: int = 4) -> float:
    """`x` rounded down to `places`, never above `x` (floating point can round x * 10**places up)."""
    step = 10**places
    out = math.floor(x * step) / step
    return out if out <= x else round(out - 1 / step, places)


def cutoff_report(records: Sequence[dict], keep: float = CUTOFF_KEEP, k: int = CUTOFF_TOP_K) -> dict | None:
    """The provisional cutoff per language (task 5.4, ADR 0041 decision 5). Each search is a
    sub-question; fallback searches are left out (unscored). Only a sub-question with an expected
    source in the top k can lose it to the cutoff: one whose sources never reached the reranker is a
    recall miss, one whose best source ranks below k is lost by k; both are counted apart. The cutoff
    is the highest that keeps an expected source for `keep` of the sub-questions in the top k (their
    best expected score each). Also reported: how many may fall below it, the share of all scored
    sub-questions it keeps, how many keep every expected source (the answer-not-partial view), the
    evidence check's view (searches with no top-k passage clearing it; searches passing only on
    passages that hold no expected source), the scores' spread, and the top-k passages it would drop.
    The Korean value is the row's cutoff, rounded down to 4 places. None for a run without a rerank."""
    if not any("rerank_scores" in r for r in records):
        return None
    out: dict = {"keep": keep, "top_k": k, "provisional": CUTOFF_NOTE}
    for language in ("ko", "en"):
        searches = [s for r in records if r["language"] == language for s in r.get("rerank_scores", [])]
        live = [s for s in searches if not s["fallback"]]
        if not live:
            out[language] = None
            continue
        in_pool = sum(1 for s in live if any(x is not None for x in s["expected"]))  # within the depth
        reachable = [s for s in live if _in_top(s, k)]
        best = [max(_in_top(s, k)) for s in reachable]
        cutoff = rerank.provisional_cutoff(best, keep) if best else None
        scored = sorted(best)
        top5 = [x for s in live for x in s["top5"] if x is not None]
        out[language] = {
            "sub_questions": len(live),
            "fallbacks_left_out": len(searches) - len(live),
            "outside_depth": len(live) - in_pool,
            "past_top_k": in_pool - len(reachable),
            "in_top_k": len(reachable),
            "cutoff": cutoff,
            "kept": sum(1 for b in best if cutoff is not None and b >= cutoff),
            "allowed_below": len(best) - rerank.kept_needed(len(best), keep) if best else 0,
            "kept_of_answerable": round(
                sum(1 for b in best if cutoff is not None and b >= cutoff) / len(live), 4
            ),
            "evidence_check": {
                "fails": sum(1 for s in live if cutoff is not None and _top_max(s) < cutoff),
                "passes_without_evidence": sum(
                    1
                    for s in live
                    if cutoff is not None
                    and _top_max(s) >= cutoff
                    and not any(x >= cutoff for x in _in_top(s, k))
                ),
            },
            "all_sources_kept": sum(
                1
                for s in reachable
                if cutoff is not None
                and all(
                    r is not None and r <= k and x >= cutoff
                    for r, x in zip(s["ranks"], s["expected"], strict=True)
                )
            ),
            "best_expected": {
                "min": scored[0],
                "p5": _percentile(scored, 5),
                "p10": _percentile(scored, 10),
                "p25": _percentile(scored, 25),
                "median": statistics.median(scored),
                "max": scored[-1],
            }
            if scored
            else None,
            "top5_below_cutoff": {
                "passages": len(top5),
                "below": sum(1 for x in top5 if cutoff is not None and x < cutoff),
            },
        }
    ko_cutoff = (out["ko"] or {}).get("cutoff")
    out["row_cutoff"] = round_down(ko_cutoff) if ko_cutoff is not None else None
    out["no_source_questions"] = [r["id"] for r in records if not r["sources"]]
    return out


def embed_median(ms: Sequence[float]) -> float | None:
    """Median milliseconds to embed a question, leaving out the first (it includes loading the
    model); None with fewer than two."""
    return round(statistics.median(ms[1:]), 1) if len(ms) > 1 else None


def _spread(ms: Sequence[float]) -> dict:
    ms = sorted(ms)
    if not ms:
        return {"median_ms": None, "p95_ms": None, "max_ms": None}
    p95 = statistics.quantiles(ms, n=20, method="inclusive")[-1] if len(ms) > 1 else ms[0]
    return {"median_ms": round(statistics.median(ms), 1), "p95_ms": round(p95, 1), "max_ms": ms[-1]}


def latency(records: Sequence[dict]) -> dict:
    """Milliseconds per search across the run (S5 is per search: median ≤ 150, p95 ≤ 400)."""
    ms = [m for r in records for m in r["search_ms"]]
    return {"searches": len(ms)} | _spread(ms)


def rerank_latency(records: Sequence[dict]) -> dict:
    """Milliseconds per rerank call across the run (the S5 proxy for the reranker), and fallbacks."""
    ms = [m for r in records for m in r.get("rerank_ms", [])]
    fallbacks = sum(r.get("rerank_fallbacks", 0) for r in records)
    return {"calls": len(ms), "fallbacks": fallbacks} | _spread(ms)


def summaries(records: Sequence[dict], k_values: Sequence[int] = K_VALUES) -> dict:
    """Recall@k per type and overall, Korean questions and English duplicates apart."""
    out = {}
    for language in ("ko", "en"):
        group = [r for r in records if r["language"] == language]
        out[language] = {
            str(k): {
                t: asdict(s)
                for t, s in summarise_by_type((r["type"], r["recall"][str(k)]) for r in group).items()
            }
            for k in k_values
        }
    return out


def _shown(path: Path) -> str:
    path = path.resolve()
    return str(path.relative_to(REPO_ROOT)) if path.is_relative_to(REPO_ROOT) else str(path)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_state() -> dict:
    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], capture_output=True, text=True, cwd=REPO_ROOT, check=True
        ).stdout

    # Saved results don't count: each run writes one, which would mark every later run in a batch.
    changes = git("status", "--porcelain", "--", ".", ":(exclude)evals/results")
    return {"commit": git("rev-parse", "HEAD").strip(), "dirty": bool(changes.strip())}


def corpus_size(conn: psycopg.Connection, snapshot: Snapshot) -> dict:
    """Chunks in the snapshot, and in the whole store: BM25 word statistics count the whole store,
    so a later ingest can shift keyword scores slightly even on the same snapshot."""
    in_snapshot = conn.execute(
        "select count(*) from public.chunks where rcept_no = any(%s)", (list(snapshot.rcept_nos),)
    ).fetchone()[0]
    stored = conn.execute("select n from public.keyword_corpus").fetchone()[0]
    return {"snapshot_chunks": in_snapshot, "stored_chunks_for_bm25": stored}


def unfound_quotes(conn: psycopg.Connection, questions: Sequence[Question]) -> list[str]:
    """Sources (and alternatives) whose quote no longer appears in their filing's stored chunks,
    as "question id: rcept_no". A parser or chunker change that rewrites how text or tables are laid
    out can break a quote; then recall would fall for a reason that isn't search (ADR 0034)."""
    locations = [(q.id, loc) for q in questions for s in q.sources for loc in (s, *s.also)]
    contents: dict[str, list[str]] = {}
    for rcept_no in sorted({loc.rcept_no for _, loc in locations}):
        rows = conn.execute(
            "select content from public.chunks where rcept_no = %s order by chunk_index", (rcept_no,)
        ).fetchall()
        contents[rcept_no] = [r[0] for r in rows]
    return [
        f"{qid}: {loc.rcept_no}"
        for qid, loc in locations
        if not quote_in_chunks(loc.quote, contents[loc.rcept_no])
    ]


def keyword_settings(periods: bool = False, split: bool = False) -> dict:
    filters = "snapshot filings + expected companies"
    return {
        "layer": "keyword",
        "bm25": {"k1": keyword.K1, "b": keyword.B},
        "filters": filters + (" + expected periods (events: filing dates)" if periods else ""),
        "follow_up_query": "earlier user turns + question",
        "query_split": (
            "one search per company (and period, with --periods) of the expected sources;"
            " question text unchanged"
            if split
            else None
        ),
        "quote_match": "same filing, whitespace collapsed, may span two consecutive chunks",
        "k": list(K_VALUES),
        "embedding_model": None,
        "fusion": None,
        "reranker": None,
    }


def spec_for(variant: str) -> embed.EmbeddingSpec:
    """The active model with task 4.8's table variant: stored text variant, or notes tables skipped."""
    if variant not in TABLE_VARIANTS:
        raise ValueError(f"Unknown table variant {variant!r}; use one of {TABLE_VARIANTS}")
    if variant == "no-notes":
        return replace(embed.ACTIVE, variant="full", skip_notes_tables=True)
    return replace(embed.ACTIVE, variant=variant, skip_notes_tables=False)


def run_settings(
    layer: str = "keyword",
    periods: bool = False,
    split: bool = False,
    scan: str | None = None,
    companies: Sequence[str] = (),
    variant: str = "full",
) -> dict:
    """What produced a run: the keyword settings, adjusted for the vector or hybrid layer and a
    company slice."""
    settings = keyword_settings(periods, split) | {
        "scan": None,
        "companies": sorted(companies) if companies else None,
    }
    if layer in ("vector", "hybrid"):
        spec = spec_for(variant)
        settings |= {
            "layer": layer,
            "bm25": settings["bm25"] if layer == "hybrid" else None,
            "embedding_model": {
                "name": spec.name,
                "revision": spec.revision,
                "variant": spec.variant,
                "dims": spec.dims,
                "skip_notes_tables": spec.skip_notes_tables,
            },
            "scan": vector.scan_settings(scan or "hnsw"),
        }
    if layer == "hybrid":
        settings["fusion"] = {
            "method": "rrf",
            "k": hybrid.RRF_K,
            "weights": {"keyword": hybrid.WEIGHTS[0], "vector": hybrid.WEIGHTS[1]},
            "depth_per_layer": hybrid.DEPTH,
        }
    return settings


def rewrite_settings(rewrites, path: Path | None, with_question: bool) -> dict | None:
    """What the eval records about cached query rewrites (task 4.9), or None without them."""
    if rewrites is None:
        return None
    return {
        "path": _shown(path),
        "sha256": rewrites.sha256,
        "model": rewrites.model,
        "prompt_version": rewrites.prompt_version,
        "served_by_fallback": rewrites.served_by_fallback,
        "with_question": with_question,
        "fusion": "each query searched with the layer above, lists merged by equal RRF (k = 60)",
    }


def print_table(result: dict) -> None:
    ko = result["summary"]["ko"]
    print(f"{'type':<22}{'n':>4}" + "".join(f"{'R@' + k:>18}" for k in ko))
    first = next(iter(ko.values()))
    for qtype, s in first.items():
        cells = "".join(
            f"{ko[k][qtype]['mean']:>7.2f} [{ko[k][qtype]['ci_low']:.2f}–{ko[k][qtype]['ci_high']:.2f}]"
            for k in ko
        )
        print(f"{qtype:<22}{s['n']:>4}{cells}")


def print_cutoff(report: dict) -> None:
    for language in ("ko", "en"):
        if not (row := report[language]):
            continue
        counts = (
            f"{row['outside_depth']} with no expected source reranked, {row['past_top_k']} with it below"
            f" the top {report['top_k']}, {row['fallbacks_left_out']} fallbacks left out"
        )
        if row["cutoff"] is None:
            print(
                f"Provisional cutoff ({language}): not set ({row['in_top_k']} of {row['sub_questions']}"
                f" sub-questions have an expected source in the top {report['top_k']}); {counts}"
            )
            continue
        spread = row["best_expected"]
        print(
            f"Provisional cutoff ({language}, {report['keep']:.0%} of {row['in_top_k']} sub-questions with an"
            f" expected source in the top {report['top_k']}): {row['cutoff']}; kept {row['kept']}"
            f" ({row['allowed_below']} may fall below; {row['kept_of_answerable']:.0%} of all scored"
            f" sub-questions), every expected source kept {row['all_sources_kept']};"
            f" evidence check: {row['evidence_check']['fails']} with no top-{report['top_k']} passage"
            f" clearing it, {row['evidence_check']['passes_without_evidence']} pass on other passages only;"
            f" {counts}; best expected score min {spread['min']:.4f}, p5 {spread['p5']:.4f},"
            f" median {spread['median']:.4f}; top-5 passages below it {row['top5_below_cutoff']['below']}"
            f" of {row['top5_below_cutoff']['passages']}"
        )
    print(f"Row cutoff (Korean, rounded down; provisional, {report['provisional']}): {report['row_cutoff']}")
    print(f"No-source questions (not searched, description only): {', '.join(report['no_source_questions'])}")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.run", description=__doc__.split("\n")[0])
    parser.add_argument("--set", choices=["development", "held_out", "all"], default="development")
    parser.add_argument("--testset", type=Path, default=TESTSET_PATH)
    parser.add_argument("--out", type=Path, default=RESULTS_DIR)
    parser.add_argument("--periods", action="store_true", help="also filter by the expected periods")
    parser.add_argument("--split", action="store_true", help="one search per company × period of the sources")
    parser.add_argument("--layer", choices=["keyword", "vector", "hybrid"], default="keyword")
    parser.add_argument(
        "--scan", choices=vector.SCANS, default="hnsw", help="vector scan (vector and hybrid layers)"
    )
    parser.add_argument(
        "--variant", choices=TABLE_VARIANTS, default="full", help="table variant (vector and hybrid layers)"
    )
    parser.add_argument(
        "--rewrites", type=Path, help="cached query rewrites (evals.rewrite): search each query, fuse by RRF"
    )
    parser.add_argument(
        "--with-question", action="store_true", help="with --rewrites: also search the question itself"
    )
    parser.add_argument(
        "--companies", default="", help="stock codes, comma-separated: score only their questions"
    )
    parser.add_argument(
        "--rerank", action="store_true", help="hybrid layer: rerank each pool with Voyage (VOYAGE_API_KEY)"
    )
    parser.add_argument(
        "--rerank-depth", type=int, choices=RERANK_DEPTHS, default=50, help="candidates reranked"
    )
    parser.add_argument(
        "--rerank-retries",
        type=int,
        default=EVAL_RERANK_RETRIES,
        help="eval only: retries of a failed rerank call (the request path has none)",
    )
    args = parser.parse_args(argv)
    companies = tuple(c.strip() for c in args.companies.split(",") if c.strip())
    if args.rerank and args.layer != "hybrid":
        print("--rerank needs --layer hybrid", file=sys.stderr)
        return 1
    reorder = None
    if args.rerank:
        try:
            reorder = Reorder(rerank.VoyageReranker.from_env(), args.rerank_depth, args.rerank_retries)
        except RuntimeError as exc:
            print(f"Can't rerank: {exc}", file=sys.stderr)
            return 1
    k_values = RERANK_K_VALUES if reorder else K_VALUES

    snapshot = load_snapshot()
    if unknown := sorted(set(companies) - set(snapshot.corp_codes)):
        print(f"Companies {unknown} are not in the corpus snapshot", file=sys.stderr)
        return 1
    questions = [q for q in load_testset(args.testset) if args.set in ("all", q.set)]
    if companies:
        questions = in_companies(questions, snapshot, companies)
    if not questions:
        print(f"No {args.set} questions in {args.testset}", file=sys.stderr)
        return 1
    with store.connect() as conn:
        if missing := missing_filings(conn, snapshot):
            print(f"{len(missing)} snapshot filings are not stored, e.g. {missing[:3]}", file=sys.stderr)
            return 1
        if unfound := unfound_quotes(conn, questions):
            print(
                f"{len(unfound)} test-set quotes are not in their filings, e.g. {unfound[:3]}",
                file=sys.stderr,
            )
            return 1

        rewrites, by_text = None, {}
        if args.rewrites:
            from evals.rewrite import RewriteFailed, load_rewrites  # evals.rewrite imports this module

            try:
                rewrites = load_rewrites(args.rewrites, questions)
            except RewriteFailed as exc:
                print(f"Can't use the rewrites: {exc}", file=sys.stderr)
                return 1
            by_text = {search_text(q): rewrites.queries[q.id] for q in questions if q.sources}

        embedder = CachedEmbedder(vector.default_embedder)
        embed_ms = []
        if args.layer != "keyword":  # embed up front, so search latency is the database's alone
            for q in questions:
                start = time.perf_counter()
                embedder.embed([search_text(q), *by_text.get(search_text(q), [])])
                embed_ms.append((time.perf_counter() - start) * 1000)

        spec = spec_for(args.variant)

        def search(query: str, filters: SearchFilters, k: int) -> list[keyword.Hit]:
            if args.layer == "vector":
                return vector.search_vector(
                    conn, query, filters, k, embedder=embedder, scan=args.scan, spec=spec
                )
            if args.layer == "hybrid":
                return hybrid.search_hybrid(
                    conn, query, filters, k, embedder=embedder, scan=args.scan, spec=spec
                )
            return keyword.search_keyword(conn, query, filters, k)

        if rewrites:
            from evals.rewrite import rewritten_search

            search = rewritten_search(search, by_text, with_question=args.with_question)
        records = score_questions(
            questions, snapshot, search, k_values, periods=args.periods, split=args.split, reorder=reorder
        )
        corpus = corpus_size(conn, snapshot)

    created = datetime.now().astimezone()
    result = {
        "created_at": created.isoformat(timespec="seconds"),
        "set": args.set,
        "git": git_state(),
        "testset": {"path": _shown(args.testset), "sha256": _sha256(args.testset)},
        "snapshot": {
            "as_of": snapshot.as_of.isoformat(),
            "filings": len(snapshot.filings),
            "sha256": _sha256(SNAPSHOT_PATH),
        },
        "corpus": corpus,
        "settings": run_settings(args.layer, args.periods, args.split, args.scan, companies, args.variant)
        | {
            "rewrites": rewrite_settings(rewrites, args.rewrites, args.with_question),
            "k": list(k_values),
            "reranker": reorder.settings() if reorder else None,
        },
        "summary": summaries(records, k_values),
        "near_duplicates_top10": near_duplicates(records),
        "latency": latency(records)
        | {"embed_median_ms": embed_median(embed_ms), "rerank": rerank_latency(records) if reorder else None},
        "cutoff": cutoff_report(records) if reorder and args.split else None,
        "questions": records,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    layer = (
        args.layer
        + ("_exact" if args.layer != "keyword" and args.scan == "exact" else "")
        + (f"_{args.variant}" if args.layer != "keyword" and args.variant != "full" else "")
        + (("_rewrites-q" if args.with_question else "_rewrites") if rewrites else "")
        + (f"_rerank{'' if args.rerank_depth == 50 else args.rerank_depth}" if reorder else "")
        + ("_periods" if args.periods else "")
        + ("_split" if args.split else "")
        + ("_slice" if companies else "")
    )
    path = args.out / f"{created:%Y-%m-%dT%H%M%S}_{layer}_{args.set}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print_table(result)
    lat = result["latency"]
    print(
        f"\nPer search ({lat['searches']}): median {lat['median_ms']} ms, p95 {lat['p95_ms']} ms,"
        f" max {lat['max_ms']} ms; question embedding median {lat['embed_median_ms']} ms"
    )
    nd = result["near_duplicates_top10"]
    print(
        f"Near-duplicates (Korean): {nd['duplicates']} of {nd['slots']} top-10 slots;"
        f" {nd['with_duplicates']} of {nd['questions']} questions have one"
    )
    if reorder:
        rr = lat["rerank"]
        print(
            f"Per rerank call ({rr['calls']}, {args.rerank_depth} candidates): median {rr['median_ms']} ms,"
            f" p95 {rr['p95_ms']} ms, max {rr['max_ms']} ms; first try fell back"
            f" {reorder.settings()['first_try_fallbacks']} times {reorder.settings()['first_try_errors']},"
            f" {rr['fallbacks']} after retries"
        )
        if result["cutoff"]:
            print_cutoff(result["cutoff"])
        if rr["fallbacks"]:
            print(
                f"Warning: {rr['fallbacks']} of {rr['calls']} rerank calls fell back to the hybrid order"
                f" after retries ({reorder.settings()['fallback_errors']});"
                " recall is mixed for those searches",
                file=sys.stderr,
            )
    print(f"\nSaved {_shown(path)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
