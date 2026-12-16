"""Write filings, their chunks and financial lines to Postgres (local Supabase now, hosted later).

Server-only access (ADR 0016): a direct connection as the database owner, from
SUPABASE_DB_URL in .env. A direct connection (psycopg 3, ADR 0022) lets each filing
be replaced in one transaction, so a crash never leaves a filing half-loaded.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import date
from typing import TYPE_CHECKING, Any

import psycopg
from dotenv import load_dotenv
from psycopg_pool import ConnectionPool

from backend.ingest.dart_client import REPO_ROOT
from backend.search.embed import VARIANTS, embed_text, text_sha256
from backend.search.morphemes import morphemes_many, token_text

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
    "tokens",
    "token_count",
)
# Written out rather than built from CHUNK_COLUMNS, so no SQL is assembled at runtime.
COPY_CHUNKS = (
    "copy public.chunks (rcept_no, chunk_index, corp_code, fiscal_year, period, kind, section_path,"
    " page_start, page_end, basis, unit, header, content, event_type, table_no, row_no, tokens, token_count)"
    " from stdin"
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
    # on Vercel, the name Neon's integration gives its direct connection (ADR 0081)
    url = (os.getenv("SUPABASE_DB_URL") or os.getenv("DATABASE_URL_UNPOOLED", "")).strip()
    if not url:
        raise SystemExit(
            "SUPABASE_DB_URL is missing.\n"
            "1. Start the local stack: supabase start\n"
            "2. Copy DB_URL from `supabase status` into .env as SUPABASE_DB_URL="
        )
    return url


# One connection per parallel branch: LangGraph runs at most 6 research loops at once (ADR 0061 decision 3).
POOL_MAX = 6


def open_pool(db_url: str | None = None, max_size: int = POOL_MAX) -> ConnectionPool:
    """A pool of autocommit connections for the app's parallel branches; use it as a context manager
    (opened on entry, closed on exit) and borrow with `with pool.connection() as conn:`. A borrower that
    waits past `timeout` gets `PoolTimeout` (an `OperationalError`); a connection is checked before it is
    lent, as a hosted database that sleeps when idle (Neon, ADR 0081) closes them all.
    Docs: https://www.psycopg.org/psycopg3/docs/advanced/pool.html (psycopg_pool 3.3, `open` passed
    explicitly as the docs ask)."""
    return ConnectionPool(
        db_url or get_db_url(),
        min_size=1,
        max_size=max_size,
        kwargs={"autocommit": True},
        check=ConnectionPool.check_connection,
        open=False,
        name="ask-dart",
        timeout=10.0,
    )


class OneConnection:
    """One connection behind the pool's `connection()` interface, lent to one borrower at a time (tests,
    and the eval, which answers one question after another on its own connection)."""

    def __init__(self, conn: Any):
        self._conn = conn
        self._lock = threading.Lock()

    @contextmanager
    def connection(self) -> Iterator[Any]:
        with self._lock:
            yield self._conn


def connect(db_url: str | None = None) -> psycopg.Connection:
    """Autocommit connection: each `replace_filing` runs as its own transaction.
    Docs: https://www.psycopg.org/psycopg3/docs/basic/transactions.html#transaction-contexts
    """
    return psycopg.connect(db_url or get_db_url(), autocommit=True)


def search_text(chunk: Chunk) -> str:
    """What keyword search matches a chunk on: its contextual header and its content (ADR 0017)."""
    return f"{chunk.header}\n{chunk.text}"


def chunk_row(chunk: Chunk, words: list[str]) -> tuple:
    """One chunk as a `chunks` row, in CHUNK_COLUMNS order. `words` are the Kiwi morphemes of
    `search_text(chunk)` (ADR 0027), cut for the whole filing at once by the caller."""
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
        token_text(words),
        len(words),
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

    Vectors survive (task 4.3): the old chunks' vectors are set aside first, and each new chunk whose
    embedded text is unchanged (same SHA-256) gets its old vector back, with its original date. A rerun
    therefore keeps every vector, and only changed chunks are left for the embed job.
    """
    words, hashes = _prepare(chunks)  # before the transaction: ~0.3 s a filing
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "create temp table kept_vectors on commit drop as"
            " select ce.model_id, ce.variant, ce.text_sha256, ce.embedding, ce.embedded_at"
            " from public.chunk_embeddings ce"
            " join public.chunks c on c.id = ce.chunk_id"
            " join public.filings f on f.rcept_no = c.rcept_no"
            " where f.rcept_no = %s or (f.corp_code, f.fiscal_year, f.period) = (%s, %s, %s)",
            (filing.rcept_no, filing.corp_code, filing.fiscal_year, filing.period),
        )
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
        _write_chunks(cur, filing.rcept_no, chunks, words, hashes)
        with cur.copy(COPY_FINANCIALS) as copy:
            for line in lines:
                copy.write_row(financial_row(line))


def replace_chunks(conn: psycopg.Connection, filing: Filing, chunks: Sequence[Chunk]) -> None:
    """Replace one stored filing's chunks, all or nothing (task 6b.3's re-chunk). The filing row and
    its financial lines stay as they are; vectors of unchanged text are kept as in `replace_filing`."""
    words, hashes = _prepare(chunks)
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "create temp table kept_vectors on commit drop as"
            " select ce.model_id, ce.variant, ce.text_sha256, ce.embedding, ce.embedded_at"
            " from public.chunk_embeddings ce"
            " join public.chunks c on c.id = ce.chunk_id"
            " where c.rcept_no = %s",
            (filing.rcept_no,),
        )
        cur.execute("delete from public.chunks where rcept_no = %s", (filing.rcept_no,))
        _write_chunks(cur, filing.rcept_no, chunks, words, hashes)


def _prepare(chunks: Sequence[Chunk]) -> tuple[list[list[str]], list[tuple[int, str, bytes]]]:
    """Each chunk's keyword morphemes, and the SHA-256 of what each variant embeds."""
    words = morphemes_many(search_text(c) for c in chunks)
    hashes = [
        (c.index, variant, text_sha256(embed_text(c.header, c.text, variant)))
        for c in chunks
        for variant in VARIANTS
    ]
    return words, hashes


def _write_chunks(
    cur: psycopg.Cursor,
    rcept_no: str,
    chunks: Sequence[Chunk],
    words: Sequence[list[str]],
    hashes: Sequence[tuple[int, str, bytes]],
) -> None:
    """Copy the chunks in, then give back each one whose embedded text is in `kept_vectors` its vector."""
    # Docs: https://www.psycopg.org/psycopg3/docs/basic/copy.html#writing-data-row-by-row
    with cur.copy(COPY_CHUNKS) as copy:
        for chunk, chunk_words in zip(chunks, words, strict=True):
            copy.write_row(chunk_row(chunk, chunk_words))
    # Same text, same vector: identical passages share one (distinct on picks any of them).
    cur.execute(
        "insert into public.chunk_embeddings"
        " (chunk_id, model_id, variant, text_sha256, embedding, embedded_at)"
        " select distinct on (c.id, k.model_id, k.variant)"
        " c.id, k.model_id, k.variant, k.text_sha256, k.embedding, k.embedded_at"
        " from unnest(%s::integer[], %s::text[], %s::bytea[]) as n(chunk_index, variant, sha)"
        " join public.chunks c on c.rcept_no = %s and c.chunk_index = n.chunk_index"
        " join kept_vectors k on k.variant = n.variant and k.text_sha256 = n.sha",
        ([h[0] for h in hashes], [h[1] for h in hashes], [h[2] for h in hashes], rcept_no),
    )


def stored_filings(conn: psycopg.Connection) -> list[Filing]:
    """The stored filings as `Filing`s, by receipt number: what a re-chunk rewrites (task 6b.3).
    Each is the version whose document was stored, so its ZIP is `data/raw/<rcept_no>.zip`."""
    from backend.ingest.dart_client import Filing  # a type-only import at module level

    rows = conn.execute(
        "select rcept_no, report_name, filing_date, fiscal_year, corp_code, company, report_type,"
        " period, event_type from public.filings order by rcept_no"
    ).fetchall()
    return [Filing(r[0], r[1], r[2].isoformat(), *r[3:]) for r in rows]


def financial_line_count(conn: psycopg.Connection) -> int:
    """Stored financial lines: a re-chunk must leave the count as it found it."""
    return conn.execute("select count(*) from public.financials").fetchone()[0]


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


def refresh_keyword_stats(conn: psycopg.Connection) -> None:
    """Recount the BM25 statistics (document frequency per word, chunk count, average length)
    after an ingest, so keyword search ranks against what is stored now (ADR 0027)."""
    conn.execute("select public.refresh_keyword_stats()")


COPY_REPORT_FACTS = (
    "copy public.report_facts (rcept_no, corp_code, fiscal_year, period, item, row_no, derived, row_label,"
    " key, value_num, value_text, unit, printed, base_date, filing_date) from stdin"
)


def report_fact_rows(row: Any) -> list[tuple]:
    """A `report_facts.FactRow` as table rows, one per fact, in COPY_REPORT_FACTS order."""
    out = []
    for fact in row.fact_dicts():
        number = fact["unit"] is not None
        out.append(
            (
                row.rcept_no,
                row.corp_code,
                row.fiscal_year,
                row.period,
                row.item,
                row.row_no,
                row.derived,
                row.label,
                fact["key"],
                fact["value"] if number else None,
                None if number else fact["value"],
                fact["unit"],
                fact["printed"],
                row.base_date,
                row.filing_date,
            )
        )
    return out


def replace_report_facts(conn: psycopg.Connection, receipts: Sequence[str], rows: Sequence[Any]) -> None:
    """Replace the report facts of these stored filings with `rows` (`report_facts.FactRow`s), all or
    nothing (task 6b.10d, ADR 0072). A row of a filing outside `receipts` is refused."""
    wanted = set(receipts)
    stray = {r.rcept_no for r in rows} - wanted
    if stray:
        raise ValueError(f"report facts for filings outside this load: {sorted(stray)}")
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("delete from public.report_facts where rcept_no = any(%s)", (list(wanted),))
        with cur.copy(COPY_REPORT_FACTS) as copy:
            for r in rows:
                for values in report_fact_rows(r):
                    copy.write_row(values)
