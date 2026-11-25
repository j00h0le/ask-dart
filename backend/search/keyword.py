"""Keyword search: metadata filters, then BM25 over Kiwi morphemes, in one SQL query (ADR 0027).

The agent's `search_filings` tool (step 6) calls this, and so does the eval (step 3):

    from backend.search.keyword import SearchFilters, search_keyword
    hits = search_keyword(conn, "연구개발비용은 매출액 대비 얼마나 되나요?",
                          SearchFilters(corp_codes=("00126380",), fiscal_years=(2025,)), k=10)

The question is cut into morphemes the same way chunks were at ingest. A chunk is a candidate if
it passes the filters and contains at least one of the question's words (GIN index). Candidates
are ranked by BM25 (Lucene variant, as in the spike): rare words weigh more than common ones,
and long chunks are discounted. Word statistics come from `keyword_terms` / `keyword_corpus`,
refreshed after every ingest.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from datetime import date

import psycopg
from psycopg import sql

from backend.search.morphemes import morphemes, token_text

K1 = 1.5  # term-frequency saturation (Lucene default; untuned, ADR 0027)
B = 0.75  # length normalisation (Lucene default; untuned)
MAX_K = 100

PERIODS = frozenset({"Q1", "H1", "Q3", "FY"})
BASES = frozenset({"연결", "별도"})
REPORT_TYPES = frozenset({"사업보고서", "반기보고서", "분기보고서", "주요사항보고서"})


@dataclass(frozen=True)
class SearchFilters:
    """What to search within. Every field is optional; an empty one doesn't filter.

    - corp_codes: DART corp codes (resolved from names in code, never by the model).
    - fiscal_years, periods: regular reports only; event filings have neither, so setting either
      leaves events out.
    - basis: '연결' or '별도'. Chunks with no basis (narrative text, basis 'none') are kept, so a
      question that names a basis still finds the business and risk sections.
    - section_prefix: the leading section titles, e.g. ("II. 사업의 내용",) keeps that section and
      everything below it.
    - report_types, filed_from, filed_to (inclusive): from the filing; the way to pick event filings.
    - rcept_nos: only these filings; the eval passes its corpus snapshot (ADR 0024, task 3.3).
    """

    corp_codes: tuple[str, ...] = ()
    fiscal_years: tuple[int, ...] = ()
    periods: tuple[str, ...] = ()
    basis: str | None = None
    section_prefix: tuple[str, ...] = ()
    report_types: tuple[str, ...] = ()
    filed_from: date | None = None
    filed_to: date | None = None
    rcept_nos: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for f in fields(self):  # a bare string would silently become a tuple of characters
            if f.type.startswith("tuple") and not isinstance(getattr(self, f.name), tuple):
                raise TypeError(f"{f.name} must be a tuple, got {type(getattr(self, f.name)).__name__}")
        if unknown := set(self.periods) - PERIODS:
            raise ValueError(f"Unknown period {sorted(unknown)}; use one of {sorted(PERIODS)}")
        if self.basis is not None and self.basis not in BASES:
            raise ValueError(f"Unknown basis {self.basis!r}; use '연결' or '별도'")
        if unknown := set(self.report_types) - REPORT_TYPES:
            raise ValueError(f"Unknown report type {sorted(unknown)}; use one of {sorted(REPORT_TYPES)}")
        if self.filed_from and self.filed_to and self.filed_from > self.filed_to:
            raise ValueError(f"filed_from {self.filed_from} is after filed_to {self.filed_to}")


@dataclass(frozen=True)
class Hit:
    """One ranked chunk, with what a citation needs (ADR 0021)."""

    chunk_id: int
    score: float
    rcept_no: str
    chunk_index: int
    corp_code: str
    company: str
    report_name: str
    report_type: str
    filing_date: date
    fiscal_year: int | None
    period: str | None
    event_type: str | None
    section_path: list[str]
    kind: str
    basis: str
    unit: str | None
    page_start: int
    page_end: int
    table_no: int | None
    row_no: int | None
    header: str
    content: str = field(repr=False)


# Each filter is a fixed SQL fragment with named parameters; only the choice of fragments varies.
_FILTERS = {
    "corp_codes": "c.corp_code = any(%(corp_codes)s)",
    "fiscal_years": "c.fiscal_year = any(%(fiscal_years)s)",
    "periods": "c.period = any(%(periods)s)",
    "basis": "c.basis in (%(basis)s, 'none')",
    "section_prefix": (
        "c.section_path[1:cardinality(%(section_prefix)s::text[])] = %(section_prefix)s::text[]"
    ),
    "report_types": "f.report_type = any(%(report_types)s)",
    "filed_from": "f.filing_date >= %(filed_from)s",
    "filed_to": "f.filing_date <= %(filed_to)s",
    "rcept_nos": "c.rcept_no = any(%(rcept_nos)s)",
}


def build_filters(filters: SearchFilters) -> tuple[sql.Composable, dict]:
    """The WHERE conditions for the filters that are set, and their parameters."""
    params = {}
    for name in _FILTERS:
        value = getattr(filters, name)
        if value is None or value == ():
            continue
        params[name] = list(value) if isinstance(value, tuple) else value
    if not params:
        return sql.SQL("true"), {}
    return sql.SQL(" and ").join(sql.SQL(_FILTERS[name]) for name in params), params


# q:     the question's distinct words that occur in the corpus, with their IDF.
# cand:  chunks that pass the filters and contain at least one of them (GIN index on tsv).
# top:   BM25 per candidate; term frequency = the word's positions in the chunk's tsvector. The
#        tsvector is first cut down to the question's words (setweight marks them 'A', ts_filter
#        keeps only 'A'), so a candidate unpacks a few entries instead of its whole vocabulary
#        (a bank question with 9,145 candidates: 832k rows → 12k, ~400 ms → ~35 ms).
#        Docs: https://www.postgresql.org/docs/17/functions-textsearch.html (setweight, ts_filter)
# Ties go to the newer filing (near-duplicates across years, SPEC §15 item 6).
_QUERY = """
with q as (
  select t.term, ln(1 + (k.n - t.df + 0.5) / (t.df + 0.5))::float8 as idf
  from (select distinct lexeme as term from unnest(to_tsvector('simple', %(tokens)s))) w
  join public.keyword_terms t on t.term = w.term
  cross join public.keyword_corpus k
),
cand as (
  select c.id, c.tsv, c.token_count, f.filing_date
  from public.chunks c
  join public.filings f on f.rcept_no = c.rcept_no
  where c.tsv @@ (select string_agg(quote_literal(term), ' | ')::tsquery from q)
    and {filters}
),
top as (
  select cand.id, cand.filing_date,
         sum(q.idf * u.tf * %(k1_plus_1)s
             / (u.tf + %(k1)s * (1 - %(b)s + %(b)s * cand.token_count / k.avgdl))) as score
  from cand
  cross join public.keyword_corpus k
  cross join lateral (
    select lexeme, array_length(positions, 1) as tf
    from unnest(ts_filter(setweight(cand.tsv, 'A', (select array_agg(term) from q)), '{{a}}'))
  ) u
  join q on q.term = u.lexeme
  group by cand.id, cand.filing_date
  order by score desc, cand.filing_date desc, cand.id
  limit %(k)s
)
select c.id, top.score, c.rcept_no, c.chunk_index, c.corp_code, f.company, f.report_name,
       f.report_type, f.filing_date, c.fiscal_year, c.period, c.event_type, c.section_path, c.kind,
       c.basis, c.unit, c.page_start, c.page_end, c.table_no, c.row_no, c.header, c.content
from top
join public.chunks c on c.id = top.id
join public.filings f on f.rcept_no = c.rcept_no
order by top.score desc, top.filing_date desc, c.id
"""


def search_keyword(
    conn: psycopg.Connection, query: str, filters: SearchFilters | None = None, k: int = 20
) -> list[Hit]:
    """The k best chunks for `query` within `filters`, best first. An empty list when the query
    has no searchable words, or none of them occurs in the filtered chunks."""
    if not 1 <= k <= MAX_K:
        raise ValueError(f"k must be between 1 and {MAX_K}, got {k}")
    words = morphemes(query)
    if not words:
        return []
    where, params = build_filters(filters or SearchFilters())
    params |= {"tokens": token_text(words), "k": k, "k1": K1, "k1_plus_1": K1 + 1, "b": B}
    rows = conn.execute(sql.SQL(_QUERY).format(filters=where), params).fetchall()
    return [Hit(*row) for row in rows]
