"""Vector search: metadata filters, then cosine similarity to the question's embedding (task 4.4).

Same filters and the same `Hit` shape as keyword search, so the agent's `search_filings` tool and
the eval can swap layers or merge them (task 4.5's RRF):

    from backend.search.vector import search_vector
    hits = search_vector(conn, "연구개발비용은 매출액 대비 얼마나 되나요?",
                         SearchFilters(corp_codes=("00126380",), fiscal_years=(2025,)), k=10)

The question is embedded with the active model and text variant (`embed.ACTIVE`, ADR 0028, 0036),
the same way chunks were. Only chunks with a vector for that model and variant can be found; the
rest are invisible to this layer (keyword search still sees them).

Two scans (ADR 0035; task 4.7 picks the default from measurements on the full corpus):
- `exact` (default): every chunk that passes the filters is compared. It always returns k rows
  when k exist, and is the reference the approximate scan is measured against. Its ORDER BY uses
  the column without the index's cast, so the planner can't pick the HNSW index; the filters'
  own indexes still apply.
- `hnsw`: the model's partial HNSW index with iterative scanning (`relaxed_order`), so a narrow
  filter keeps scanning until k rows pass instead of returning fewer; a materialized CTE restores
  strict order. Settings are SET LOCAL in a transaction of their own, so the connection must be in
  autocommit mode (`store.connect()` is), or they would last until the caller's transaction ends.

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
EF_SEARCH = 100  # candidates per HNSW pass; pgvector's default of 40 is below our k of 50-100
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
    and {filters}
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
    )


def search_vector(
    conn: psycopg.Connection,
    query: str,
    filters: SearchFilters | None = None,
    k: int = 20,
    *,
    embedder: Embedder | None = None,
    scan: str = "exact",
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
    statement = _query(scan, where, spec)
    if scan == "exact":
        rows = conn.execute(statement, params).fetchall()
    else:
        with conn.transaction():
            conn.execute("select set_config('hnsw.iterative_scan', 'relaxed_order', true)")
            conn.execute("select set_config('hnsw.ef_search', %s, true)", (str(EF_SEARCH),))
            conn.execute("select set_config('hnsw.max_scan_tuples', %s, true)", (str(MAX_SCAN_TUPLES),))
            rows = conn.execute(statement, params).fetchall()
    return [Hit(*row) for row in rows]


def scan_settings(scan: str) -> dict:
    """What the eval records about the scan."""
    if scan == "exact":
        return {"scan": "exact"}
    return {
        "scan": "hnsw",
        "iterative_scan": "relaxed_order",
        "ef_search": EF_SEARCH,
        "max_scan_tuples": MAX_SCAN_TUPLES,
    }
