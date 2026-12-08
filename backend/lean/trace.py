"""The retrieval trace (task U.7): what a filing search did, for the UI's debug panel. It only reports:
nothing here changes what a search returns, and no filing text or error message is in it.

A search reports itself whole each time it moves on: as it starts, once hybrid search has its
candidates, and once they are reranked. The three parts of hybrid search run as one call, a few tens
of milliseconds, so they are reported together.

v1's searches are reported once, when done (`merged`, task U.10). Each runs hybrid search for several
queries and merges their lists before reranking, so it has one more stage, `merge`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal

from langgraph.config import get_stream_writer

from backend.agent.retrieve import RERANK_DEPTH, TOP_K, SearchResult
from backend.search.embed import ACTIVE
from backend.search.hybrid import DEPTH, RRF_K, WEIGHTS
from backend.search.keyword import K1, B
from backend.search.multi_query import SEARCH_DEPTH
from backend.search.rerank import Reranked
from backend.search.rrf import DEFAULT_K

StageName = Literal["dense", "bm25", "fusion", "merge", "rerank"]
Status = Literal["waiting", "running", "done", "failed", "skipped"]


@dataclass(frozen=True)
class Stage:
    name: StageName
    detail: str  # the model and settings behind it
    k: int  # how many candidates it keeps at most
    status: Status
    found: int | None = None  # how many it kept
    ms: float | None = None
    cached: bool = False  # the reranker's scores came from the disk cache
    queries: int = 1  # run once for each: `k` is per query, `found` and `ms` are over all of them


@dataclass(frozen=True)
class RankedPassage:
    """A passage the model was given, and its 1-based rank after each stage (None: not in its top k).
    From v1, `dense` and `bm25` are the best rank any query gave it, and `fusion` its rank once merged."""

    company: str
    report: str
    section: str
    dense: int | None
    bm25: int | None
    fusion: int
    score: float | None  # the reranker's; None when it failed
    dropped: bool = False  # under v1's score cutoff, so the model never saw it


@dataclass(frozen=True)
class SearchTrace:
    number: int  # this question's first search is 1
    query: str
    filters: Mapping[str, str]
    widened: bool  # run again without the filters that found nothing
    stages: tuple[Stage, ...]
    passages: tuple[RankedPassage, ...] = ()  # best first
    queries: tuple[str, ...] = ()  # v1's: searched beside `query` and merged with it


def started(
    number: int,
    query: str,
    filters: Mapping[str, str],
    widened: bool,
    *,
    pool: int,
    top_k: int,
    reranker: str,
) -> SearchTrace:
    bm25, dense = WEIGHTS
    model = ACTIVE.name.split("/")[-1]
    stages = (
        Stage("dense", f"{model} · {ACTIVE.dims}-d · cosine similarity", DEPTH, "running"),
        Stage("bm25", f"Kiwi morphemes · k1 = {K1} · b = {B}", DEPTH, "running"),
        Stage("fusion", f"RRF k = {RRF_K} · dense : BM25 = {dense:g} : {bm25:g}", pool, "running"),
        Stage("rerank", reranker, top_k, "waiting"),
    )
    return SearchTrace(number, query, filters, widened, stages)


def searched(trace: SearchTrace, hits: Sequence[Any]) -> SearchTrace:
    """`hits` is hybrid search's `HybridHits`; a plain list says nothing about its stages."""
    counts = getattr(hits, "stages", {})
    vector_failed = bool(getattr(hits, "vector_error", None))

    def after(stage: Stage) -> Stage:
        if stage.name == "rerank":
            return replace(stage, status="running" if hits else "skipped")
        found, ms = counts.get(stage.name, (None, None))
        failed = stage.name == "dense" and vector_failed
        return replace(stage, status="failed" if failed else "done", found=found, ms=ms)

    return replace(trace, stages=tuple(after(s) for s in trace.stages))


def reranked(trace: SearchTrace, ranked: Reranked, separator: str) -> SearchTrace:
    *hybrid, rerank = trace.stages
    rerank = replace(
        rerank,
        status="failed" if ranked.fallback else "done",
        found=len(ranked.hits),
        ms=ranked.ms,
        cached=ranked.cached,
    )
    passages = tuple(
        RankedPassage(
            company=r.hit.company,
            report=r.hit.report_name,
            section=separator.join(r.hit.section_path),
            dense=getattr(r.hit, "vector_rank", None),
            bm25=getattr(r.hit, "keyword_rank", None),
            fusion=r.pool_rank,
            score=r.score,
        )
        for r in ranked.hits
    )
    return replace(trace, stages=(*hybrid, rerank), passages=passages)


def merged(
    number: int, result: SearchResult, lists: Sequence[Sequence[Any]], *, reranker: str, separator: str
) -> SearchTrace:
    """One of v1's searches, done. `lists` is what hybrid search returned for each of its queries."""
    question, *others = result.queries
    t = result.target
    filters = {}
    if t:
        filed = "..".join(map(str, t.date_range)) if t.date_range else None
        shown = {"company": t.company.name, "period": t.period, "filed": filed, "basis": t.basis}
        filters = {name: value for name, value in shown.items() if value}
    cutoff = "" if result.cutoff is None else f" · cutoff {result.cutoff:g}"
    trace = started(
        number, question, filters, False, pool=SEARCH_DEPTH, top_k=TOP_K, reranker=reranker + cutoff
    )

    def over_all(stage: Stage) -> Stage:
        counts = [c[stage.name] for hits in lists if stage.name in (c := getattr(hits, "stages", {}))]
        return replace(
            stage,
            status="failed" if stage.name == "dense" and result.vector_error else "done",
            found=sum(found for found, _ in counts) if counts else None,
            ms=round(sum(ms for _, ms in counts), 1) if counts else None,
            queries=len(lists),
        )

    *hybrid, rerank = trace.stages
    merge = Stage("merge", f"RRF k = {DEFAULT_K} · equal weights", RERANK_DEPTH, "done", found=result.pool)
    if result.pool:
        rerank = replace(
            rerank,
            status="failed" if result.fallback else "done",
            found=len(result.passages),
            ms=result.rerank_ms,
            cached=result.cached,
        )
    else:
        rerank = replace(rerank, status="skipped")

    def best(hit: Any, layer: str) -> int | None:
        key = (hit.rcept_no, hit.chunk_index)
        same = (h for hits in lists for h in hits if (h.rcept_no, h.chunk_index) == key)
        return min((rank for h in same if (rank := getattr(h, layer, None))), default=None)

    passages = tuple(
        RankedPassage(
            company=p.hit.company,
            report=p.hit.report_name,
            section=separator.join(p.hit.section_path),
            dense=best(p.hit, "vector_rank"),
            bm25=best(p.hit, "keyword_rank"),
            fusion=p.pool_rank,
            score=p.rerank_score,
            dropped=p in result.dropped,
        )
        for p in (*result.passages, *result.dropped)
    )
    stages = (*map(over_all, hybrid), merge, rerank)
    return replace(trace, stages=stages, passages=passages, queries=tuple(others))


def broken(trace: SearchTrace) -> SearchTrace:
    """The search raised: what was running failed, and the rest never ran."""
    ends: dict[Status, Status] = {"running": "failed", "waiting": "skipped"}
    return replace(trace, stages=tuple(replace(s, status=ends.get(s.status, s.status)) for s in trace.stages))


def stream(trace: SearchTrace) -> None:
    """Into the running agent's stream (LangGraph's `custom` mode); nowhere when no agent is running."""
    try:
        write = get_stream_writer()
    except (RuntimeError, KeyError):
        return
    write(trace)
