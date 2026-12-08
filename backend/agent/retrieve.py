"""Search node (task 6a.4, SPEC §10.3 step 3 in 6a): one search per resolved company × period.

    from backend.agent.retrieve import retrieve
    out = retrieve(understanding, search=search, reranker=VoyageReranker.from_env())
    for r in out.results:                 # one per target, in order
        r.target                          # company, period label or event date range, written basis
        r.passages                        # kept: top 5 at or above the cutoff, best first
        r.dropped                         # top 5 under the cutoff (also logged as `passages_dropped`)
    out.skipped                           # targets past MAX_SEARCHES, for the answer to name
    out.fallbacks, out.retries            # reranker counts for the trace and eval

`search` is any `(query, filters, k) -> hits` (in the app and eval, hybrid search bound to a connection
and embedder); hits need `rcept_no`, `chunk_index`, `header` and `content`.

`search_filings(question, queries, filters, ...)` is one search, the tool 6b's research loop reuses:
the question and each report-term query are searched under the same filters to hybrid search's depth
and merged by equal RRF (`backend.search.multi_query`; row 3ps-rq's pool, ADR 0041 decision 8); the
merge's top 50 are reranked against the question (ADR 0043, with ADR 0048's one retry); the top 5 at
or above the cutoff are kept. Each passage carries its source id
(`rcept_no#chunk_index`, what citations resolve, ADR 0042) and its scores: reranker score and rank,
merged-pool rank, RRF score and its rank in each query's list. The cutoff is chosen by the language of
the reranked question (ADR 0055: Korean if it holds any Hangul) unless the caller passes one; the result
records the value used. On a reranker fallback the merge order
is kept, unscored, and no cutoff applies (6b's evidence check grades it with the LLM, ADR 0055).
Shared across parallel loops (task 6b.5): with `budgets`, a search first checks each (cancel flag, time,
Voyage token cap) and then charges the Voyage tokens it was billed (none for a disk-cache hit, `cached`);
a query whose vector search failed was searched by keyword only and sets `vector_error`.

Filters come from the understand node, never from the model (SPEC §10.3): corp code, then the period
label (fiscal year + Q1/H1/Q3/FY) or the event date range on 주요사항보고서. Basis filters only when
the question wrote one: the default 연결 is the answer's to state, since a company with no
subsidiaries files 별도 statements only and the default would hide them. Searches run one after
another on the caller's connection; at most `MAX_SEARCHES` per question (a cap in code), the rest
reported in `skipped`.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from backend.agent.resolve import Company
from backend.agent.understand import Understanding
from backend.llm.call import Budget
from backend.search.keyword import SearchFilters
from backend.search.multi_query import Search, multi_query_search
from backend.search.rerank import MODE_CUTOFFS, Reranker, cutoff_for, rerank

log = logging.getLogger("retrieve")

TOP_K = 5  # passages kept per search (SPEC §10.2)


class _ByLanguage:
    """The default cutoff: chosen by the reranked text's language (`rerank.cutoff_for`)."""

    def __repr__(self) -> str:
        return "BY_LANGUAGE"


BY_LANGUAGE = _ByLanguage()
RERANK_DEPTH = 50  # merged candidates reranked (ADR 0041)
MAX_SEARCHES = 6  # per question; the development set needs at most 3 (task 6a.3's resolved filters)


@dataclass(frozen=True)
class Target:
    """One sub-question's scope: a company and a period label, or an event date range."""

    company: Company
    period: str | None = None  # e.g. "2025FY", "2026Q3"
    date_range: tuple[date, date] | None = None  # event filings filed in it
    basis: str | None = None  # only a basis the question wrote

    def filters(self, base: SearchFilters | None = None) -> SearchFilters:
        f = replace(base or SearchFilters(), corp_codes=(self.company.corp_code,), basis=self.basis)
        if self.period:
            return replace(f, fiscal_years=(int(self.period[:4]),), periods=(self.period[4:],))
        if self.date_range:
            start, end = self.date_range
            return replace(f, report_types=("주요사항보고서",), filed_from=start, filed_to=end)
        return f

    def label(self) -> str:
        if self.period:
            return f"{self.company.name} {self.period}"
        if self.date_range:
            return f"{self.company.name} {self.date_range[0]}..{self.date_range[1]}"
        return self.company.name


@dataclass(frozen=True)
class Passage:
    """A chunk kept (or dropped) by one search, with its source id and every score."""

    source_id: str  # rcept_no#chunk_index
    hit: Any  # the chunk as hybrid search returned it (header, content, section path, filing)
    rerank_score: float | None  # None on a reranker fallback
    rank: int  # 1-based, after reranking
    pool_rank: int  # 1-based, in the merged pool
    rrf_score: float  # the merge's score
    query_ranks: tuple[int | None, ...]  # its rank in each query's list, in `queries` order


@dataclass(frozen=True)
class SearchResult:
    queries: tuple[str, ...]  # searched, the question first
    passages: tuple[Passage, ...]
    dropped: tuple[Passage, ...]  # top-k passages under the cutoff
    pool: int  # merged candidates found (at most RERANK_DEPTH)
    fallback: bool
    error: str | None
    retried: bool
    model: str | None
    total_tokens: int | None
    search_ms: float
    rerank_ms: float
    target: Target | None = None
    cutoff: float | None = None  # the value applied (None: no cutoff)
    cached: bool = False  # reranker scores from the disk cache (no Voyage tokens billed)
    vector_error: str | None = None  # some query was searched by keyword only (the first error)
    # a `read_section` result (task 6b.12): the section path read whole; no search or rerank ran, so its
    # passages are unscored and `queries` is empty
    read: tuple[str, ...] = ()


@dataclass(frozen=True)
class Retrieval:
    results: tuple[SearchResult, ...]
    skipped: tuple[Target, ...]

    @property
    def fallbacks(self) -> int:
        return sum(r.fallback for r in self.results)

    @property
    def retries(self) -> int:
        return sum(r.retried for r in self.results)

    @property
    def vector_fallbacks(self) -> int:
        return sum(r.vector_error is not None for r in self.results)

    @property
    def cache_hits(self) -> int:
        return sum(r.cached for r in self.results)


def targets(u: Understanding) -> list[Target]:
    """The understand node's companies × periods; only a basis the question wrote filters."""
    return targets_for(u.companies, u.periods.periods, u.periods.date_range, u.form.basis if u.form else None)


def targets_for(
    companies: Sequence[Company],
    periods: Sequence[str],
    date_range: tuple[date, date] | None,
    basis: str | None = None,
) -> list[Target]:
    """Company × period, in order; an event date range adds one search per company; with neither,
    the company alone."""
    out = []
    for company in companies:
        out += [Target(company, period=p, basis=basis) for p in periods]
        if date_range:
            out.append(Target(company, date_range=date_range, basis=basis))
        if not periods and not date_range:
            out.append(Target(company, basis=basis))
    return out


def searched_queries(question: str, queries: Sequence[str]) -> tuple[str, ...]:
    """What one search runs: the question first, then each report-term query, trimmed, each once."""
    return tuple(dict.fromkeys(q.strip() for q in (question, *queries) if q.strip()))


def plan(u: Understanding) -> tuple[list[Target], list[Target]]:
    """The targets searched and those past the cap."""
    all_targets = targets(u)
    return all_targets[:MAX_SEARCHES], all_targets[MAX_SEARCHES:]


def search_filings(
    question: str,
    queries: Sequence[str],
    filters: SearchFilters,
    *,
    search: Search,
    reranker: Reranker,
    k: int = TOP_K,
    cutoff: float | None | _ByLanguage = BY_LANGUAGE,
    budgets: Sequence[Budget] = (),
) -> SearchResult:
    """One search: question + queries merged, top 50 reranked against the question, top k by cutoff."""
    question = question.strip()
    if not question:
        raise ValueError("a search needs a question to rerank against")
    for budget in budgets:
        budget.check(voyage=True)
    if isinstance(cutoff, _ByLanguage):
        cutoff = cutoff_for(question)
    searched = searched_queries(question, queries)
    vector_errors: list[str] = []

    def watched(query: str, f: Any, depth: int):
        hits = search(query, f, depth)
        if error := getattr(hits, "vector_error", None):
            vector_errors.append(error)
        return hits

    start = time.perf_counter()
    merged = multi_query_search(watched, searched, filters, RERANK_DEPTH)
    search_ms = round((time.perf_counter() - start) * 1000, 1)
    out = rerank(question, [m.hit for m in merged], k, cutoff, reranker=reranker)
    for budget in budgets:
        budget.charge_voyage(out.total_tokens or 0)

    def passage(r) -> Passage:
        m = merged[r.pool_rank - 1]
        return Passage(
            f"{m.hit.rcept_no}#{m.hit.chunk_index}", m.hit, r.score, r.rank, m.rank, m.score, m.query_ranks
        )

    passages = tuple(passage(r) for r in out.hits)
    dropped = tuple(passage(r) for r in out.below_cutoff)
    if dropped:
        log.info(
            "passages_dropped",
            extra={
                "fields": {
                    "cutoff": cutoff,
                    "kept": len(passages),
                    "dropped": [
                        {"source_id": p.source_id, "score": p.rerank_score, "rank": p.rank} for p in dropped
                    ],
                }
            },
        )
    return SearchResult(
        queries=searched,
        passages=passages,
        dropped=dropped,
        pool=len(merged),
        fallback=out.fallback,
        error=out.error,
        retried=out.retried,
        model=out.model,
        total_tokens=out.total_tokens,
        search_ms=search_ms,
        rerank_ms=out.ms,
        cutoff=cutoff,
        cached=out.cached,
        vector_error=vector_errors[0] if vector_errors else None,
    )


def retrieve(
    u: Understanding,
    *,
    search: Search,
    reranker: Reranker,
    base: SearchFilters | None = None,
    k: int = TOP_K,
    cutoff: float | None | _ByLanguage = BY_LANGUAGE,
    budgets: Sequence[Budget] = (),
    on_search: Callable[[SearchResult], None] | None = None,
) -> Retrieval:
    """One `search_filings` per target, with the standalone question and its report-term queries.
    `base` narrows every search (the eval passes its corpus snapshot); `on_search` is told of each search
    once it is done."""
    if u.decision != "proceed":
        raise ValueError(f"the search node runs only on a proceed decision, got {u.decision!r}")
    kept, skipped = plan(u)
    results = []
    for t in kept:
        found = search_filings(
            u.question,
            u.queries,
            t.filters(base),
            search=search,
            reranker=reranker,
            k=k,
            cutoff=cutoff,
            budgets=budgets,
        )
        results.append(replace(found, target=t))
        if on_search:
            on_search(results[-1])
    if skipped:
        log.warning("searches_capped", extra={"fields": {"skipped": [t.label() for t in skipped]}})
    return Retrieval(tuple(results), tuple(skipped))


def settings(mode: str = "pipeline") -> dict:
    """What a trace or eval result records about searching in `mode` (its own cutoffs, task 6b.7)."""
    return {
        "top_k": TOP_K,
        "mode": mode,
        "cutoff": {"by": "language of the reranked text (ADR 0055)", **MODE_CUTOFFS[mode]},
        "rerank_depth": RERANK_DEPTH,
        "with_question": True,
        "max_searches": MAX_SEARCHES if mode == "pipeline" else None,  # agent caps: the research loop's
        "basis_filter": "written only",
    }
