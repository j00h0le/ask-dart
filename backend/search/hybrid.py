"""Hybrid search: keyword and vector search under the same filters, merged by RRF (task 4.5).

This is what the agent's `search_filings` tool (step 6) and the eval's hybrid layer call:

    from backend.search.hybrid import search_hybrid
    hits = search_hybrid(conn, "연구개발비용은 매출액 대비 얼마나 되나요?",
                         SearchFilters(corp_codes=("00126380",), fiscal_years=(2025,)), k=50)

Each layer returns its top `DEPTH` (100) chunks within the filters; `rrf` merges the two lists by
rank, k = 40 with the vector list weighted × 2 (ADR 0038's setting B, adopted at task 4.6: on 54
questions no spike had used it beat equal RRF k = 60 at R@20 and R@50). An exact tie goes to the
stronger single term, then to the keyword list. The top k are kept.
Every hit is a `HybridHit`: the same fields as `Hit`, with `score` the RRF score and each layer's
1-based rank (None when that layer didn't return the chunk), for the retrieval trace (step 7).

A query with no searchable words gets vector results only. A chunk with no vector for the active
model is found by keyword only, and under the vector weight only keyword ranks 1–4 or so can reach
the top 50, which is why the ingest embeds every new chunk and fails when one is left without.
Step 5's reranker takes the top 50 of this list (ADR 0034), so the merge is judged on that pool,
not on its own top 10 (ADR 0038).

When vector search fails (the embedder or its query raises), the keyword list alone is returned, with
`vector_error` set on the returned `HybridHits` and a `vector_fallback` warning logged (task 6b.5); the
search node carries the flag onto its result. A keyword search failure still raises. The connection is
in autocommit mode (`store.connect()`), so a failed vector query leaves it usable for the keyword one.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, fields

import psycopg

from backend.search.embed import ACTIVE, Embedder, EmbeddingSpec
from backend.search.keyword import Hit, SearchFilters, search_keyword
from backend.search.rrf import rrf
from backend.search.vector import SCANS, search_vector

log = logging.getLogger("hybrid")

DEPTH = 100  # chunks taken from each layer before fusion; also the largest k
RRF_K = 40  # ADR 0038's setting B, adopted at task 4.6 (pre-registered test passed)
WEIGHTS = (1.0, 2.0)  # keyword, vector


@dataclass(frozen=True)
class HybridHit(Hit):
    """A fused hit: `score` is the RRF score; the ranks say where each layer put the chunk."""

    keyword_rank: int | None = None
    vector_rank: int | None = None


_HIT_FIELDS = tuple(f.name for f in fields(Hit))


class HybridHits(list):
    """The fused hits; `vector_error` is set when vector search failed and these are keyword only.
    `stages` is how many hits each stage found and its milliseconds (the question's embedding included)."""

    vector_error: str | None = None

    def __init__(self, hits=()):
        super().__init__(hits)
        self.stages: dict[str, tuple[int, float]] = {}


# What a failed vector search raises: the database (psycopg), the model (torch raises RuntimeError,
# missing weights OSError) or a vector it refuses (BadVector is a ValueError).
VECTOR_ERRORS = (psycopg.Error, RuntimeError, OSError, ValueError)


def fuse(keyword_hits: Sequence[Hit], vector_hits: Sequence[Hit], k: int) -> list[HybridHit]:
    """The top k of the two ranked lists merged by RRF, best first."""
    by_id = {h.chunk_id: h for h in (*vector_hits, *keyword_hits)}
    fused = rrf(
        [[h.chunk_id for h in keyword_hits], [h.chunk_id for h in vector_hits]], k=RRF_K, weights=WEIGHTS
    )
    return [
        HybridHit(
            **{name: getattr(by_id[f.key], name) for name in _HIT_FIELDS}
            | {"score": f.score, "keyword_rank": f.ranks[0], "vector_rank": f.ranks[1]}
        )
        for f in fused[:k]
    ]


def search_hybrid(
    conn: psycopg.Connection,
    query: str,
    filters: SearchFilters | None = None,
    k: int = 20,
    *,
    embedder: Embedder | None = None,
    scan: str = "hnsw",
    spec: EmbeddingSpec = ACTIVE,
) -> HybridHits:
    """The k best chunks for `query` within `filters` by RRF over keyword and vector search, best
    first. An empty list for a blank query, or when neither layer finds anything; keyword only, flagged,
    when vector search fails."""
    if not 1 <= k <= DEPTH:
        raise ValueError(f"k must be between 1 and {DEPTH}, got {k}")
    if scan not in SCANS:  # a caller's mistake, never a keyword-only fallback
        raise ValueError(f"Unknown scan {scan!r}; use one of {SCANS}")
    if not query.strip():
        return HybridHits()
    filters = filters or SearchFilters()
    error = None
    times = [time.perf_counter()]
    try:
        vector_hits = search_vector(conn, query, filters, DEPTH, embedder=embedder, scan=scan, spec=spec)
    except VECTOR_ERRORS as exc:
        vector_hits, error = [], f"{type(exc).__name__}: {str(exc)[:300]}"
        log.warning(
            "vector_fallback",
            extra={
                "fields": {"error_type": type(exc).__name__, "error": str(exc)[:300], "embedding": spec.name}
            },
        )
    times.append(time.perf_counter())
    keyword_hits = search_keyword(conn, query, filters, DEPTH)
    times.append(time.perf_counter())
    hits = HybridHits(fuse(keyword_hits, vector_hits, k))
    times.append(time.perf_counter())
    hits.vector_error = error
    hits.stages = {
        name: (len(found), round((end - start) * 1000, 1))
        for name, found, start, end in zip(
            ("dense", "bm25", "fusion"), (vector_hits, keyword_hits, hits), times, times[1:], strict=False
        )
    }
    return hits
