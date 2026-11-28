"""Search several queries under the same filters and merge the lists (task 4.9; product code since
task 5.2, for step 6a's query understanding, which writes 1-3 report-term queries per question).

    from backend.search.multi_query import multi_query_search
    merged = multi_query_search(search, ["연구개발비용", "연구개발 실적"], filters, k=50)
    [m.hit for m in merged]   # the chunks, best first

Each query is searched to `SEARCH_DEPTH` (100, hybrid search's own depth) with `search`, and the
lists are merged by equal RRF (k = 60). Every result is a `MergedHit`: the chunk as one search
returned it, plus its merged rank and score and its rank in each query's list. The chunk's own
`score` and layer ranks come from one of the searches that found it, so they describe one
sub-search, not the merge: read `rank` and `score` on the `MergedHit` instead.
The reranker (`backend.search.rerank`) sits outside this merge and reorders its top 50.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from backend.search.rrf import rrf

SEARCH_DEPTH = 100  # chunks taken per query before merging (hybrid search's own depth)

Search = Callable[[str, Any, int], Sequence[Any]]  # (query, filters, k) -> hits with rcept_no, chunk_index


@dataclass(frozen=True)
class MergedHit:
    """One chunk after the merge: 1-based merged rank, RRF score, and its 1-based rank in each
    query's list (None where that query didn't find it), in the order the queries were given."""

    hit: Any
    rank: int
    score: float
    query_ranks: tuple[int | None, ...]


def multi_query_search(search: Search, queries: Sequence[str], filters: Any, k: int) -> list[MergedHit]:
    """The k best chunks over all `queries`, best first; an empty list with no queries."""
    lists = [search(q, filters, SEARCH_DEPTH) for q in queries]
    keyed = [[((h.rcept_no, h.chunk_index), h) for h in hits] for hits in lists]
    by_key = {key: h for pairs in keyed for key, h in pairs}
    fused = rrf([[key for key, _ in pairs] for pairs in keyed])
    return [MergedHit(by_key[f.key], n, f.score, f.ranks) for n, f in enumerate(fused[:k], start=1)]
