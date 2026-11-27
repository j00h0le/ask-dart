"""Vector search: metadata filters, then cosine similarity to the question's embedding (task 4.4).

Same filters and the same `Hit` shape as keyword search, so the agent's `search_filings` tool and
the eval can swap layers or merge them (task 4.5's RRF):

    from backend.search.vector import search_vector
    hits = search_vector(conn, "연구개발비용은 매출액 대비 얼마나 되나요?",
                         SearchFilters(corp_codes=("00126380",), fiscal_years=(2025,)), k=10)

The question is embedded with the active model and text variant (`embed.ACTIVE`, ADR 0028, 0036),
the same way chunks were. Only chunks with a vector for that model and variant can be found; the
rest are invisible to this layer (keyword search still sees them).

Two scans (ADR 0035; default chosen at task 4.7, ADR 0039, from measurements on the full corpus):
- `hnsw` (default): the query is written so the model's partial HNSW index can serve it, and the
  planner decides. On a narrow filter (one company, or company + period: ~300-5,000 chunks) it
  skips the index and compares every chunk in the slice; on a wide one (a year, the whole corpus)
  it reads the index with iterative scanning (`relaxed_order`, ef_search 1000), so a filter keeps
  the scan going until k rows pass; a materialized CTE restores strict order. If fewer than k rows
  still come back, the search is redone with the exact scan, so a slice with k chunks always
  returns k (on a slice smaller than k this reruns a cheap exact scan for nothing, ~1-3 ms; kept
  simple, ADR 0039). Settings are SET LOCAL in a transaction of their own, so the connection must be in
  autocommit mode (`store.connect()` is), or they would last until the caller's transaction ends.
- `exact`: every chunk that passes the filters is compared; the reference the HNSW scan is
  measured against. Its ORDER BY uses the column without the index's cast, so the planner can't
  pick the HNSW index; the filters' own indexes still apply. Too slow for wide slices (whole
  corpus: median 150 ms, p95 340 ms; S5 asks p95 <= 400 ms for the whole hybrid search).

Docs checked 2026-11-26, pgvector 0.8.2 (the local stack's version):
  https://github.com/pgvector/pgvector/blob/v0.8.2/README.md
  (#filtering: filters apply after an approximate scan; #iterative-index-scans: relaxed_order with a
  materialized CTE and `ORDER BY distance + 0`; #query-options: ef_search, 40 by default, SET LOCAL;
  #half-precision-indexing: ORDER BY must repeat the index's cast; #why-isnt-a-query-using-an-index)
"""

from __future__ import annotations

from functools import cache

import psycopg
from psycopg import sql

from backend.search import embed
from backend.search.embed import ACTIVE, Embedder, EmbeddingSpec, check_vector, halfvec_literal
from backend.search.keyword import Hit, SearchFilters, build_filters

MAX_K = 100
SCANS = ("exact", "hnsw")
# Candidates per HNSW pass: pgvector's maximum. On the whole corpus at k = 100, ef_search 100 kept
# 0.93 of the exact top 50 (worst search 0.18), 1000 keeps 0.995 (worst 0.90) at ~8 ms a search (task 4.7).
EF_SEARCH = 1000
MAX_SCAN_TUPLES = 20000  # pgvector's default cap on an iterative scan, kept explicit

# {distance} is the scan's distance expression; {model} and {variant} are literals, so the planner
# can match the partial index's predicate. Ties go to the newer filing, as in keyword search; the
# HNSW scan can only cut on distance alone (the index serves a bare `ORDER BY distance`), so its ties
# at the k-th row are cut in index order.
_QUERY = """
with r as materialized (
  select e.chunk_id, {distance} as distance, f.filing_date
  from public.chunk_embeddings e
  join public.chunks c on c.id = e.chunk_id
  join public.filings f on f.rcept_no = c.rcept_no
  where e.model_id = {model} and e.variant = {variant}
    and {filters}{notes}
  order by {order}
  limit %(k)s
)
select c.id, 1 - r.distance, c.rcept_no, c.chunk_index, c.corp_code, f.company, f.report_name,
       f.report_type, f.filing_date, c.fiscal_year, c.period, c.event_type, c.section_path, c.kind,
       c.basis, c.unit, c.page_start, c.page_end, c.table_no, c.row_no, c.header, c.content
from r
join public.chunks c on c.id = r.chunk_id
join public.filings f on f.rcept_no = c.rcept_no
order by r.distance + 0, r.filing_date desc, c.id
"""

_SETTINGS = (
    "select set_config('hnsw.iterative_scan', 'relaxed_order', true),"
    " set_config('hnsw.ef_search', %s, true), set_config('hnsw.max_scan_tuples', %s, true)"
)

# Table chunks under a notes section (task 4.8's `skip_notes_tables`); no `%` in it, as psycopg
# reads `%` as a placeholder.
_NOT_NOTES_TABLE = (
    "\n    and not (c.kind = 'table' and position('주석' in array_to_string(c.section_path, ' ')) > 0)"
)

_ORDER = {"exact": "distance, f.filing_date desc, e.chunk_id", "hnsw": "distance"}
_DISTANCE = {
    # No cast on the column: the HNSW index is on the cast expression, so it can't serve this.
    "exact": "e.embedding <=> %(q)s::extensions.halfvec",
    "hnsw": "e.embedding::extensions.halfvec({dims}) <=> %(q)s::extensions.halfvec({dims})",
}


@cache
def default_embedder(spec: EmbeddingSpec = ACTIVE) -> Embedder:
    """The active model, loaded once per process (~2.3 GB; needs `uv sync --group embed`)."""
    return embed.load_embedder(spec)


def _query(scan: str, filters: sql.Composable, spec: EmbeddingSpec) -> sql.Composed:
    distance = sql.SQL(_DISTANCE[scan].replace("{dims}", str(int(spec.dims))))
    return sql.SQL(_QUERY).format(
        distance=distance,
        order=sql.SQL(_ORDER[scan]),
        model=sql.Literal(spec.model_id),
        variant=sql.Literal(spec.variant),
        filters=filters,
        notes=sql.SQL(_NOT_NOTES_TABLE if spec.skip_notes_tables else ""),
    )


def search_vector(
    conn: psycopg.Connection,
    query: str,
    filters: SearchFilters | None = None,
    k: int = 20,
    *,
    embedder: Embedder | None = None,
    scan: str = "hnsw",
    spec: EmbeddingSpec = ACTIVE,
) -> list[Hit]:
    """The k chunks nearest to `query` within `filters`, best first; `score` is cosine similarity.
    An empty list for a blank query, or when no chunk in the filters has a vector."""
    if not 1 <= k <= MAX_K:
        raise ValueError(f"k must be between 1 and {MAX_K}, got {k}")
    if scan not in SCANS:
        raise ValueError(f"Unknown scan {scan!r}; use one of {SCANS}")
    if not query.strip():
        return []
    vector = check_vector((embedder or default_embedder(spec)).embed([query])[0], spec.dims)
    where, params = build_filters(filters or SearchFilters())
    params |= {"q": halfvec_literal(vector), "k": k}
    rows = _fetch(conn, scan, _query(scan, where, spec), params)
    if scan == "hnsw" and len(rows) < k:  # the iterative scan gave up before k rows passed
        rows = _fetch(conn, "exact", _query("exact", where, spec), params)
    return [Hit(*row) for row in rows]


def _fetch(conn: psycopg.Connection, scan: str, statement: sql.Composed, params: dict) -> list[tuple]:
    if scan == "exact":
        return conn.execute(statement, params).fetchall()
    with conn.transaction():  # one statement for all three settings: a round trip each adds up hosted
        conn.execute(_SETTINGS, (str(EF_SEARCH), str(MAX_SCAN_TUPLES)))
        return conn.execute(statement, params).fetchall()


def scan_settings(scan: str) -> dict:
    """What the eval records about the scan."""
    if scan == "exact":
        return {"scan": "exact"}
    return {
        "scan": "hnsw",
        "iterative_scan": "relaxed_order",
        "ef_search": EF_SEARCH,
        "max_scan_tuples": MAX_SCAN_TUPLES,
        "fallback": "exact scan when fewer than k rows come back",
    }
