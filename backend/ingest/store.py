"""Write filings, their chunks and financial lines to Postgres (local Supabase now, hosted later).

Server-only access (ADR 0016): a direct connection as the database owner, from
SUPABASE_DB_URL in .env. A direct connection (psycopg 3, ADR 0022) lets each filing
be replaced in one transaction, so a crash never leaves a filing half-loaded.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from datetime import date
from typing import TYPE_CHECKING

import psycopg
from dotenv import load_dotenv

from backend.ingest.dart_client import REPO_ROOT

if TYPE_CHECKING:
    from backend.ingest.chunker import Chunk
    from backend.ingest.dart_client import Filing
    from backend.ingest.financials import FinancialLine

CHUNK_COLUMNS = (
    "rcept_no",
    "chunk_index",
    "corp_code",
    "fiscal_year",
    "period",
    "kind",
    "section_path",
    "page_start",
    "page_end",
    "basis",
    "unit",
    "header",
    "content",
    "event_type",
    "table_no",
    "row_no",
)
# Written out rather than built from CHUNK_COLUMNS, so no SQL is assembled at runtime.
COPY_CHUNKS = (
    "copy public.chunks (rcept_no, chunk_index, corp_code, fiscal_year, period, kind, section_path,"
    " page_start, page_end, basis, unit, header, content, event_type, table_no, row_no) from stdin"
)

FINANCIAL_COLUMNS = (
    "rcept_no",
    "line_no",
    "corp_code",
    "fiscal_year",
    "period",
    "basis",
    "statement",
    "account_id",
    "account_name",
    "account_detail",
    "three_month_amount",
    "ytd_amount",
    "balance",
    "currency",
)
COPY_FINANCIALS = (
    "copy public.financials (rcept_no, line_no, corp_code, fiscal_year, period, basis, statement,"
    " account_id, account_name, account_detail, three_month_amount, ytd_amount, balance, currency)"
    " from stdin"
)


def get_db_url() -> str:
    load_dotenv(REPO_ROOT / ".env")
    url = os.getenv("SUPABASE_DB_URL", "").strip()
    if not url:
        raise SystemExit(
            "SUPABASE_DB_URL is missing.\n"
            "1. Start the local stack: supabase start\n"
            "2. Copy DB_URL from `supabase status` into .env as SUPABASE_DB_URL="
        )
    return url


def connect(db_url: str | None = None) -> psycopg.Connection:
    """Autocommit connection: each `replace_filing` runs as its own transaction.
    Docs: https://www.psycopg.org/psycopg3/docs/basic/transactions.html#transaction-contexts
    """
    return psycopg.connect(db_url or get_db_url(), autocommit=True)


def chunk_row(chunk: Chunk) -> tuple:
    """One chunk as a `chunks` row, in CHUNK_COLUMNS order."""
    return (
        chunk.rcept_no,
        chunk.index,
        chunk.corp_code,
        chunk.fiscal_year,
        chunk.period,
        chunk.kind,
        list(chunk.section_path),  # adapted to text[]
        chunk.page_start,
        chunk.page_end,
        chunk.basis,
        chunk.unit,
        chunk.header,
        chunk.text,
        chunk.event_type,
        chunk.table_no,
        chunk.row_no,
    )


def financial_row(line: FinancialLine) -> tuple:
    """One financial statement line as a `financials` row, in FINANCIAL_COLUMNS order."""
    return tuple(getattr(line, column) for column in FINANCIAL_COLUMNS)


def replace_filing(
    conn: psycopg.Connection, filing: Filing, chunks: Sequence[Chunk], lines: Sequence[FinancialLine]
) -> None:
    """Delete the filing's old rows and insert the new ones, all or nothing.

    Old rows are the same receipt (a rerun) or the same company and period (a newer
    correction replacing the original). An event filing has no period, so only its own
    receipt is replaced (a null period never equals another). Chunks and financial lines go with their filing
    (on delete cascade).
    """
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "delete from public.filings"
            " where rcept_no = %s or (corp_code, fiscal_year, period) = (%s, %s, %s)",
            (filing.rcept_no, filing.corp_code, filing.fiscal_year, filing.period),
        )
        cur.execute(
            "insert into public.filings"
            " (rcept_no, corp_code, company, report_name, report_type, fiscal_year, period, filing_date,"
            " event_type)"
            " values (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                filing.rcept_no,
                filing.corp_code,
                filing.corp_name,
                filing.report_name,
                filing.report_type,
                filing.fiscal_year,
                filing.period,
                date.fromisoformat(filing.filing_date),
                filing.event_type,
            ),
        )
        # Docs: https://www.psycopg.org/psycopg3/docs/basic/copy.html#writing-data-row-by-row
        with cur.copy(COPY_CHUNKS) as copy:
            for chunk in chunks:
                copy.write_row(chunk_row(chunk))
        with cur.copy(COPY_FINANCIALS) as copy:
            for line in lines:
                copy.write_row(financial_row(line))


def prune_filings(conn: psycopg.Connection, corp_code: str, keep: Sequence[str]) -> list[str]:
    """Delete the company's filings not in `keep` (they left the corpus: ADR 0013, 0019's rolling
    rule), with their chunks and financial lines. Returns the receipt numbers removed.

    An empty `keep` is refused: it would wipe the company, and only a bug produces one."""
    if not keep:
        raise ValueError(f"Refusing to prune every filing of {corp_code}")
    rows = conn.execute(
        "delete from public.filings where corp_code = %s and rcept_no <> all(%s) returning rcept_no",
        (corp_code, list(keep)),
    ).fetchall()
    return sorted(r[0] for r in rows)
