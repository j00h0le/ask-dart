"""Writing filings, their chunks and their financial lines to Postgres.

The `integration` tests need the local stack (`supabase start`) and SUPABASE_DB_URL in .env.
They are deselected by default; run them with `uv run pytest -m integration`.
"""

import dataclasses
import json
from pathlib import Path

import psycopg
import pytest

from backend.ingest import store
from backend.ingest.chunker import chunk_report
from backend.ingest.dart_client import Filing
from backend.ingest.dart_xml import parse_report
from backend.ingest.financials import financial_lines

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
DART_LINES = json.loads(
    (FIXTURE.parent / "financials" / "00126380_2025_11011_CFS.json").read_text(encoding="utf-8")
)["list"]
LINES = financial_lines(FILING, "연결", DART_LINES)


def test_chunk_row_follows_the_column_order():
    table = next(c for c in CHUNKS if c.kind == "table")

    row = dict(zip(store.CHUNK_COLUMNS, store.chunk_row(table), strict=True))

    assert row["rcept_no"] == FILING.rcept_no
    assert row["chunk_index"] == table.index
    assert row["content"] == table.text
    assert row["header"] == table.header
    assert row["section_path"] == list(table.section_path)
    assert row["unit"] == table.unit


def test_financial_row_follows_the_column_order():
    revenue = next(x for x in LINES if x.account_name == "매출액")

    row = dict(zip(store.FINANCIAL_COLUMNS, store.financial_row(revenue), strict=True))

    assert row["rcept_no"] == FILING.rcept_no
    assert row["statement"] == "IS"
    assert row["ytd_amount"] == revenue.ytd_amount
    assert row["three_month_amount"] is None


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


def _counts(conn, rcept_no: str) -> tuple[int, int, int]:
    """(filings, chunks, financial lines) stored for one receipt number."""
    queries = (
        "select count(*) from public.filings where rcept_no = %s",
        "select count(*) from public.chunks where rcept_no = %s",
        "select count(*) from public.financials where rcept_no = %s",
    )
    return tuple(conn.execute(q, (rcept_no,)).fetchone()[0] for q in queries)


@pytest.mark.integration
def test_replace_filing_writes_the_filing_and_every_chunk(conn):
    store.replace_filing(conn, FILING, CHUNKS, LINES)

    assert _counts(conn, FILING.rcept_no) == (1, len(CHUNKS), len(LINES))
    table = next(c for c in CHUNKS if c.kind == "table")
    row = conn.execute(
        "select section_path, unit, header, content, basis from public.chunks"
        " where rcept_no = %s and chunk_index = %s",
        (FILING.rcept_no, table.index),
    ).fetchone()
    assert row == (list(table.section_path), table.unit, table.header, table.text, table.basis)


@pytest.mark.integration
def test_replace_filing_writes_the_financial_lines_with_their_columns(conn):
    store.replace_filing(conn, FILING, CHUNKS, LINES)

    row = conn.execute(
        "select basis, account_id, three_month_amount, ytd_amount, balance from public.financials"
        " where rcept_no = %s and statement = 'IS' and account_name = '매출액'",
        (FILING.rcept_no,),
    ).fetchone()
    assert row == ("연결", "ifrs-full_Revenue", None, 333_605_938_000_000, None)


@pytest.mark.integration
def test_a_failed_financials_write_leaves_the_previous_version_in_place(conn):
    store.replace_filing(conn, FILING, CHUNKS, LINES)
    broken = [*LINES[:-1], dataclasses.replace(LINES[-1], basis="none")]

    with pytest.raises(psycopg.errors.CheckViolation):
        store.replace_filing(conn, FILING, CHUNKS, broken)

    assert _counts(conn, FILING.rcept_no) == (1, len(CHUNKS), len(LINES))


@pytest.mark.integration
def test_rerunning_replaces_rows_instead_of_duplicating(conn):
    store.replace_filing(conn, FILING, CHUNKS, LINES)
    store.replace_filing(conn, FILING, CHUNKS, LINES)

    assert _counts(conn, FILING.rcept_no) == (1, len(CHUNKS), len(LINES))


@pytest.mark.integration
def test_a_newer_correction_replaces_the_filing_for_the_same_period(conn):
    store.replace_filing(conn, FILING, CHUNKS, LINES)
    corrected = dataclasses.replace(
        FILING, rcept_no="20260610999992", report_name="[기재정정]사업보고서 (2025.12)"
    )

    store.replace_filing(
        conn,
        corrected,
        chunk_report(parse_report(FIXTURE.read_bytes()), corrected),
        financial_lines(corrected, "연결", DART_LINES),
    )

    assert _counts(conn, FILING.rcept_no) == (0, 0, 0)
    assert _counts(conn, corrected.rcept_no) == (1, len(CHUNKS), len(LINES))


@pytest.mark.integration
def test_a_failed_write_leaves_the_previous_version_in_place(conn):
    store.replace_filing(conn, FILING, CHUNKS, LINES)
    broken = [*CHUNKS[:-1], dataclasses.replace(CHUNKS[-1], kind="not-a-kind")]

    with pytest.raises(psycopg.errors.CheckViolation):
        store.replace_filing(conn, FILING, broken, LINES)

    assert _counts(conn, FILING.rcept_no) == (1, len(CHUNKS), len(LINES))
