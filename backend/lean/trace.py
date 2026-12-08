"""The retrieval trace (task U.7): what a filing search did, for the UI's debug panel. It only reports:
nothing here changes what a search returns, and no filing text or error message is in it.

A search reports itself whole each time it moves on: as it starts, once hybrid search has its
candidates, and once they are reranked. The three parts of hybrid search run as one call, a few tens
of milliseconds, so they are reported together.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal

from langgraph.config import get_stream_writer

from backend.search.embed import ACTIVE
from backend.search.hybrid import DEPTH, RRF_K, WEIGHTS
from backend.search.keyword import K1, B
from backend.search.rerank import Reranked

StageName = Literal["dense", "bm25", "fusion", "rerank"]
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


@dataclass(frozen=True)
class RankedPassage:
    """A passage the agent was given, and its 1-based rank after each stage (None: not in its top k)."""

    company: str
    report: str
    section: str
    dense: int | None
    bm25: int | None
    fusion: int
    score: float | None  # the reranker's; None when it failed


@dataclass(frozen=True)
class SearchTrace:
    number: int  # this question's first search is 1
    query: str
    filters: Mapping[str, str]
    widened: bool  # run again without the filters that found nothing
    stages: tuple[Stage, ...]
    passages: tuple[RankedPassage, ...] = ()  # best first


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
