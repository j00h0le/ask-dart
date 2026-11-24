"""Writing filings and chunks to Postgres.

The `integration` tests need the local stack (`supabase start`) and SUPABASE_DB_URL in .env.
They are deselected by default; run them with `uv run pytest -m integration`.
"""

import dataclasses
from pathlib import Path

import psycopg
import pytest

from backend.ingest import store
from backend.ingest.chunker import chunk_report
from backend.ingest.dart_client import Filing
from backend.ingest.dart_xml import parse_report

FIXTURE = Path(__file__).parent / "fixtures" / "report_small.xml"
TEST_CORP = "TEST0000"  # not a real corp_code, so tests never touch ingested filings

FILING = Filing(
    rcept_no="20260310999991",
    report_name="사업보고서 (2025.12)",
    filing_date="2026-03-10",
    fiscal_year=2025,
    corp_code=TEST_CORP,
    corp_name="테스트전자",
    report_type="사업보고서",
    period="FY",
)
CHUNKS = chunk_report(parse_report(FIXTURE.read_bytes()), FILING)


def test_chunk_row_follows_the_column_order():
    table = next(c for c in CHUNKS if c.kind == "table")

    row = dict(zip(store.CHUNK_COLUMNS, store.chunk_row(table), strict=True))

    assert row["rcept_no"] == FILING.rcept_no
    assert row["chunk_index"] == table.index
    assert row["content"] == table.text
    assert row["header"] == table.header
    assert row["section_path"] == list(table.section_path)
    assert row["unit"] == table.unit


def test_missing_db_url_explains_what_to_do(monkeypatch):
    monkeypatch.setattr(store, "load_dotenv", lambda *_: None)
    monkeypatch.delenv("SUPABASE_DB_URL", raising=False)

    with pytest.raises(SystemExit, match="supabase status"):
        store.get_db_url()


# ---- against the local stack ---------------------------------------------


@pytest.fixture
def conn():
    with store.connect() as c:
        c.execute("delete from public.filings where corp_code = %s", (TEST_CORP,))
        yield c
        c.execute("delete from public.filings where corp_code = %s", (TEST_CORP,))


def _counts(conn, rcept_no: str) -> tuple[int, int]:
    filings = conn.execute("select count(*) from public.filings where rcept_no = %s", (rcept_no,))
    n_filings = filings.fetchone()[0]
    chunks = conn.execute("select count(*) from public.chunks where rcept_no = %s", (rcept_no,))
    return n_filings, chunks.fetchone()[0]


@pytest.mark.integration
def test_replace_filing_writes_the_filing_and_every_chunk(conn):
    store.replace_filing(conn, FILING, CHUNKS)

    assert _counts(conn, FILING.rcept_no) == (1, len(CHUNKS))
    table = next(c for c in CHUNKS if c.kind == "table")
    row = conn.execute(
        "select section_path, unit, header, content, basis from public.chunks"
        " where rcept_no = %s and chunk_index = %s",
        (FILING.rcept_no, table.index),
    ).fetchone()
    assert row == (list(table.section_path), table.unit, table.header, table.text, table.basis)


@pytest.mark.integration
def test_rerunning_replaces_rows_instead_of_duplicating(conn):
    store.replace_filing(conn, FILING, CHUNKS)
    store.replace_filing(conn, FILING, CHUNKS)

    assert _counts(conn, FILING.rcept_no) == (1, len(CHUNKS))


@pytest.mark.integration
def test_a_newer_correction_replaces_the_filing_for_the_same_period(conn):
    store.replace_filing(conn, FILING, CHUNKS)
    corrected = dataclasses.replace(
        FILING, rcept_no="20260610999992", report_name="[기재정정]사업보고서 (2025.12)"
    )

    store.replace_filing(conn, corrected, chunk_report(parse_report(FIXTURE.read_bytes()), corrected))

    assert _counts(conn, FILING.rcept_no) == (0, 0)
    assert _counts(conn, corrected.rcept_no) == (1, len(CHUNKS))


@pytest.mark.integration
def test_a_failed_write_leaves_the_previous_version_in_place(conn):
    store.replace_filing(conn, FILING, CHUNKS)
    broken = [*CHUNKS[:-1], dataclasses.replace(CHUNKS[-1], kind="not-a-kind")]

    with pytest.raises(psycopg.errors.CheckViolation):
        store.replace_filing(conn, FILING, broken)

    assert _counts(conn, FILING.rcept_no) == (1, len(CHUNKS))
