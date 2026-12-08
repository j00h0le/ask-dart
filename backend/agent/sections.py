"""The browsing reads (task 6b.12, SPEC §10.3, ADR 0035): what the tools `list_filings`, `list_sections`
and `read_section` show, read from the stored filings and chunks. No model, no search: plain reads.

    from backend.agent import sections
    sections.filings(conn, corp_code, rcept_nos=snapshot)   # a company's filings on file, newest first
    sections.filing(conn, rcept_no)                         # one filing, or None
    sections.sections(conn, rcept_no)                       # its contents, in document order
    sections.read(conn, rcept_no, ("II. 사업의 내용",), limit=10)  # a section's chunks, in order
    sections.table(conn, rcept_no, chunk_index, limit=10)  # every piece of that chunk's table (6b.13)
    sections.table_pieces(conn, [(rcept_no, table_no)])  # each table's pieces, to mark split ones

- Contents come from the stored section paths (the chunker's, ADR 0059): every distinct path with its
  chunk count, in the order its first chunk appears, so the standard I–XII order holds.
- A section is read with everything under it (the path is a prefix, as `SearchFilters.section_prefix`),
  in chunk order, up to `limit` chunks; `total` says how many the section has.
- A table is read whole from any of its pieces: every chunk of the filing with that chunk's `table_no`,
  in chunk order (the chunker's split, ADR 0017), for `get_table` (task 6b.13).
- Every query is parameterized and served by the `(rcept_no, chunk_index)` unique index; a filing's
  chunks number at most a few thousand.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from backend.search.keyword import Hit


@dataclass(frozen=True)
class Filing:
    rcept_no: str
    corp_code: str
    report_name: str
    report_type: str
    filing_date: date
    fiscal_year: int | None  # regular reports only
    period: str | None  # Q1 | H1 | Q3 | FY, regular reports only
    event_type: str | None  # 주요사항보고서 only

    @property
    def period_key(self) -> str | None:
        """The house period, e.g. 2025FY; None for an event filing."""
        return f"{self.fiscal_year}{self.period}" if self.fiscal_year and self.period else None


@dataclass(frozen=True)
class Section:
    path: tuple[str, ...]
    chunks: int


@dataclass(frozen=True)
class Read:
    hits: tuple[Hit, ...]  # in chunk order, at most the limit
    total: int  # chunks under the section


_FILING = (
    "select rcept_no, corp_code, report_name, report_type, filing_date, fiscal_year, period, event_type"
    " from public.filings"
)


def filings(conn: Any, corp_code: str, rcept_nos: Sequence[str] = ()) -> list[Filing]:
    """A company's filings on file, newest first; only `rcept_nos` when given (the eval's snapshot)."""
    rows = conn.execute(
        _FILING + " where corp_code = %(corp)s and (cardinality(%(only)s::text[]) = 0"
        " or rcept_no = any(%(only)s::text[])) order by filing_date desc, rcept_no desc",
        {"corp": corp_code, "only": list(rcept_nos)},
    ).fetchall()
    return [Filing(*r) for r in rows]


def filing(conn: Any, rcept_no: str) -> Filing | None:
    row = conn.execute(_FILING + " where rcept_no = %s", (rcept_no,)).fetchone()
    return Filing(*row) if row else None


def sections(conn: Any, rcept_no: str) -> list[Section]:
    """Every section path of a filing with its chunk count, in document order."""
    rows = conn.execute(
        "select section_path, count(*) from public.chunks where rcept_no = %s"
        " group by section_path order by min(chunk_index)",
        (rcept_no,),
    ).fetchall()
    return [Section(tuple(path), n) for path, n in rows]


def read(conn: Any, rcept_no: str, path: Sequence[str], limit: int, basis: str | None = None) -> Read:
    """The chunks under `path` (the section and its subsections), in order: the first `limit`, and how
    many there are in all. With a basis, only its chunks and those with none (narrative text), as search
    filters them (`SearchFilters.basis`)."""
    rows = conn.execute(
        _HITS + " where c.rcept_no = %(r)s and c.section_path[1:cardinality(%(p)s::text[])] = %(p)s::text[]"
        " and (%(b)s::text is null or c.basis in (%(b)s, 'none'))"
        " order by c.chunk_index limit %(k)s",
        {"r": rcept_no, "p": list(path), "k": limit, "b": basis},
    ).fetchall()
    return _read(rows)


def table(conn: Any, rcept_no: str, chunk_index: int, limit: int, basis: str | None = None) -> Read:
    """Every piece of the table that chunk `chunk_index` is part of, in order (task 6b.13): the first
    `limit`, and how many there are. Empty when that chunk is text or not on file. With a basis, as
    `read` (a table has one basis, so a table of the other basis reads as empty)."""
    rows = conn.execute(
        _HITS + " where c.rcept_no = %(r)s and c.table_no = (select t.table_no from public.chunks t"
        " where t.rcept_no = %(r)s and t.chunk_index = %(i)s)"
        " and (%(b)s::text is null or c.basis in (%(b)s, 'none'))"
        " order by c.chunk_index limit %(k)s",
        {"r": rcept_no, "i": chunk_index, "k": limit, "b": basis},
    ).fetchall()
    return _read(rows)


def table_pieces(conn: Any, keys: Sequence[tuple[str, int]]) -> dict[tuple[str, int], tuple[int, ...]]:
    """For each (rcept_no, table_no), its pieces' chunk indexes in order; a key not on file is left out.
    One grouped query for every table a search or read showed (task 6b.13)."""
    if not keys:
        return {}
    rows = conn.execute(
        "select c.rcept_no, c.table_no, array_agg(c.chunk_index order by c.chunk_index)"
        " from public.chunks c join unnest(%(r)s::text[], %(t)s::int[]) k(rcept_no, table_no)"
        " on c.rcept_no = k.rcept_no and c.table_no = k.table_no group by c.rcept_no, c.table_no",
        {"r": [k[0] for k in keys], "t": [k[1] for k in keys]},
    ).fetchall()
    return {(r, t): tuple(indexes) for r, t, indexes in rows}


_HITS = (
    "select c.id, 0.0, c.rcept_no, c.chunk_index, c.corp_code, f.company, f.report_name,"
    " f.report_type, f.filing_date, c.fiscal_year, c.period, c.event_type, c.section_path, c.kind,"
    " c.basis, c.unit, c.page_start, c.page_end, c.table_no, c.row_no, c.header, c.content,"
    " count(*) over ()"
    " from public.chunks c join public.filings f on f.rcept_no = c.rcept_no"
)


def _read(rows: Sequence[Any]) -> Read:
    return Read(tuple(Hit(*r[:-1]) for r in rows), rows[0][-1] if rows else 0)


# ---------------------------------------------------------------- what the model reads


def filing_line(f: Filing) -> str:
    what = f.period_key or f"event: {f.event_type}"
    return f"{f.rcept_no} | {f.filing_date.isoformat()} | {f.report_name} | {what}"


def contents_lines(rows: Sequence[Section]) -> list[str]:
    """The contents as an indented outline, two spaces a level, each stored path with its chunk count
    (a heading with no chunks of its own is shown bare, once); the cover page (no path) is left out."""
    lines: list[str] = []
    shown: set[tuple[str, ...]] = set()
    first = True
    for row in rows:
        if not row.path:
            continue
        for depth in range(1, len(row.path)):
            head = row.path[:depth]
            if head not in shown:
                shown.add(head)
                lines.append("  " * (depth - 1) + head[-1])
        count = f"{row.chunks} chunk{'s' if row.chunks != 1 else ''}" if first else str(row.chunks)
        first = False
        shown.add(row.path)
        lines.append("  " * (len(row.path) - 1) + f"{row.path[-1]} ({count})")
    return lines
