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
from backend.search.morphemes import morphemes, token_text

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

EVENT = Filing(
    rcept_no="20260821999993",
    report_name="주요사항보고서(자기주식취득결정)",
    filing_date="2026-08-21",
    fiscal_year=None,
    corp_code=TEST_CORP,
    corp_name="테스트전자",
    report_type="주요사항보고서",
    period=None,
    event_type="자기주식취득결정",
)
EVENT_CHUNKS = chunk_report(parse_report((FIXTURE.parent / "report_event_small.xml").read_bytes()), EVENT)


def test_chunk_row_follows_the_column_order():
    table = next(c for c in CHUNKS if c.kind == "table")

    row = dict(zip(store.CHUNK_COLUMNS, store.chunk_row(table, ["삼성전자", "매출액"]), strict=True))

    assert row["rcept_no"] == FILING.rcept_no
    assert row["chunk_index"] == table.index
    assert row["content"] == table.text
    assert row["header"] == table.header
    assert row["section_path"] == list(table.section_path)
    assert row["unit"] == table.unit
    assert (row["table_no"], row["row_no"]) == (table.table_no, table.row_no)


def test_chunk_row_stores_the_words_and_their_count():
    table = next(c for c in CHUNKS if c.kind == "table")

    row = dict(zip(store.CHUNK_COLUMNS, store.chunk_row(table, ["매출액", "매출액", "증가"]), strict=True))

    assert (row["tokens"], row["token_count"]) == ("매출액 매출액 증가", 3)


def test_search_text_is_the_header_then_the_content():
    table = next(c for c in CHUNKS if c.kind == "table")

    assert store.search_text(table) == f"{table.header}\n{table.text}"


def test_chunk_row_carries_an_event_type_and_no_period():
    row = dict(zip(store.CHUNK_COLUMNS, store.chunk_row(EVENT_CHUNKS[0], []), strict=True))

    assert (row["fiscal_year"], row["period"], row["event_type"]) == (None, None, "자기주식취득결정")


def test_financial_row_follows_the_column_order():
    revenue = next(x for x in LINES if x.account_name == "매출액")

    row = dict(zip(store.FINANCIAL_COLUMNS, store.financial_row(revenue), strict=True))

    assert row["rcept_no"] == FILING.rcept_no
    assert row["statement"] == "IS"
    assert row["ytd_amount"] == revenue.ytd_amount
    assert row["three_month_amount"] is None


def test_on_vercel_the_database_is_neons_direct_connection(monkeypatch):
    """The name Neon's integration gives it (ADR 0081); a local URL comes first."""
    monkeypatch.setattr(store, "load_dotenv", lambda *_: None)
    monkeypatch.delenv("SUPABASE_DB_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL_UNPOOLED", "postgresql://neon")
    assert store.get_db_url() == "postgresql://neon"
    monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://local")
    assert store.get_db_url() == "postgresql://local"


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
    table_no = conn.execute(
        "select table_no from public.chunks where rcept_no = %s and chunk_index = %s",
        (FILING.rcept_no, table.index),
    ).fetchone()
    assert table_no == (table.table_no,)


@pytest.mark.integration
def test_replace_filing_stores_each_chunks_morphemes_for_keyword_search(conn):
    store.replace_filing(conn, FILING, CHUNKS, LINES)

    first = CHUNKS[0]
    tokens, count, found = conn.execute(
        "select tokens, token_count, tsv @@ to_tsquery('simple', %s) from public.chunks"
        " where rcept_no = %s and chunk_index = %s",
        (morphemes(first.header)[0], FILING.rcept_no, first.index),
    ).fetchone()
    assert tokens == token_text(morphemes(store.search_text(first)))
    assert count == len(morphemes(store.search_text(first)))
    assert found


@pytest.mark.integration
def test_refresh_keyword_stats_counts_the_stored_chunks(conn):
    store.replace_filing(conn, FILING, CHUNKS, LINES)

    store.refresh_keyword_stats(conn)

    stored = conn.execute("select count(*) from public.chunks").fetchone()[0]
    assert conn.execute("select n from public.keyword_corpus").fetchone()[0] == stored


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


@pytest.mark.integration
def test_event_filings_are_stored_with_their_event_type_beside_each_other(conn):
    second = dataclasses.replace(EVENT, rcept_no="20260822999994", filing_date="2026-08-22")
    store.replace_filing(conn, FILING, CHUNKS, LINES)
    store.replace_filing(conn, EVENT, EVENT_CHUNKS, [])
    store.replace_filing(conn, second, chunk_report(parse_report(FIXTURE.read_bytes()), second), [])

    # Two events and the annual report all stay: the period rule never touches events.
    assert _counts(conn, FILING.rcept_no)[0] == 1
    assert _counts(conn, EVENT.rcept_no) == (1, len(EVENT_CHUNKS), 0)
    assert _counts(conn, second.rcept_no)[0] == 1
    row = conn.execute(
        "select report_type, event_type, fiscal_year, period from public.filings where rcept_no = %s",
        (EVENT.rcept_no,),
    ).fetchone()
    assert row == ("주요사항보고서", "자기주식취득결정", None, None)
    assert conn.execute(
        "select distinct event_type, basis from public.chunks where rcept_no = %s", (EVENT.rcept_no,)
    ).fetchall() == [("자기주식취득결정", "none")]


@pytest.mark.integration
def test_prune_removes_only_that_companys_filings_not_kept(conn):
    older = dataclasses.replace(
        FILING, rcept_no="20230310999990", fiscal_year=2022, report_name="사업보고서 (2022.12)"
    )
    other_company = dataclasses.replace(FILING, rcept_no="20260310999992", corp_code="TEST0001")
    for filing in (FILING, older, EVENT, other_company):
        store.replace_filing(conn, filing, chunk_report(parse_report(FIXTURE.read_bytes()), filing), [])
    try:
        removed = store.prune_filings(conn, TEST_CORP, keep=[FILING.rcept_no, EVENT.rcept_no])

        assert removed == [older.rcept_no]
        assert _counts(conn, older.rcept_no) == (0, 0, 0)  # its chunks went with it
        assert _counts(conn, FILING.rcept_no)[0] == _counts(conn, EVENT.rcept_no)[0] == 1
        assert _counts(conn, other_company.rcept_no)[0] == 1
    finally:
        conn.execute("delete from public.filings where corp_code = %s", ("TEST0001",))


@pytest.mark.integration
def test_prune_refuses_to_keep_nothing(conn):
    store.replace_filing(conn, FILING, CHUNKS, LINES)

    with pytest.raises(ValueError):
        store.prune_filings(conn, TEST_CORP, keep=[])
    assert _counts(conn, FILING.rcept_no)[0] == 1


# ---- vectors survive a re-ingest (task 4.3) ---------------------------------------------------


class _OnesEmbedder:
    def embed(self, texts):
        return [[1.0] * 1024 for _ in texts]


def _embed_test_corp(conn) -> None:
    from backend.ingest import embed as embed_job
    from backend.search.embed import ACTIVE

    embed_job.run(embed_job.PgStore(conn, ACTIVE, [TEST_CORP]), _OnesEmbedder(), ACTIVE)


def _vectors(conn, rcept_no: str) -> dict[int, object]:
    """chunk_index -> embedded_at, for the filing's stored vectors."""
    rows = conn.execute(
        "select c.chunk_index, ce.embedded_at from public.chunk_embeddings ce"
        " join public.chunks c on c.id = ce.chunk_id where c.rcept_no = %s",
        (rcept_no,),
    ).fetchall()
    return dict(rows)


@pytest.mark.integration
def test_rerunning_keeps_the_vectors_of_unchanged_chunks(conn):
    store.replace_filing(conn, FILING, CHUNKS, LINES)
    _embed_test_corp(conn)
    before = _vectors(conn, FILING.rcept_no)
    assert len(before) == len(CHUNKS)

    store.replace_filing(conn, FILING, CHUNKS, LINES)

    assert _vectors(conn, FILING.rcept_no) == before  # same chunks, same vectors, same embedded_at


@pytest.mark.integration
def test_a_changed_chunk_loses_its_vector_and_the_rest_keep_theirs(conn):
    store.replace_filing(conn, FILING, CHUNKS, LINES)
    _embed_test_corp(conn)
    changed = [dataclasses.replace(CHUNKS[0], text=CHUNKS[0].text + " (정정)"), *CHUNKS[1:]]

    store.replace_filing(conn, FILING, changed, LINES)

    assert sorted(_vectors(conn, FILING.rcept_no)) == [c.index for c in CHUNKS[1:]]


@pytest.mark.integration
def test_a_correction_inherits_the_vectors_of_text_it_repeats(conn):
    store.replace_filing(conn, FILING, CHUNKS, LINES)
    _embed_test_corp(conn)
    corrected = dataclasses.replace(
        FILING, rcept_no="20260610999992", report_name="[기재정정]사업보고서 (2025.12)"
    )
    corrected_chunks = chunk_report(parse_report(FIXTURE.read_bytes()), corrected)

    store.replace_filing(conn, corrected, corrected_chunks, financial_lines(corrected, "연결", DART_LINES))

    same_text = sum(
        1
        for old, new in zip(CHUNKS, corrected_chunks, strict=True)
        if (old.header, old.text) == (new.header, new.text)
    )
    assert len(_vectors(conn, corrected.rcept_no)) == same_text


# ---- re-chunking stored filings (task 6b.3) ---------------------------------------------------


@pytest.mark.integration
def test_stored_filings_rebuilds_each_filing_as_it_was_written(conn):
    store.replace_filing(conn, FILING, CHUNKS, LINES)
    store.replace_filing(conn, EVENT, EVENT_CHUNKS, [])

    assert [f for f in store.stored_filings(conn) if f.corp_code == TEST_CORP] == [FILING, EVENT]


@pytest.mark.integration
def test_replace_chunks_leaves_the_filing_and_its_financial_lines_alone(conn):
    store.replace_filing(conn, FILING, CHUNKS, LINES)
    fewer = CHUNKS[:-1]

    store.replace_chunks(conn, FILING, fewer)

    assert _counts(conn, FILING.rcept_no) == (1, len(fewer), len(LINES))


@pytest.mark.integration
def test_replace_chunks_keeps_the_vectors_of_unchanged_text_only(conn):
    store.replace_filing(conn, FILING, CHUNKS, LINES)
    _embed_test_corp(conn)
    before = _vectors(conn, FILING.rcept_no)
    changed = [dataclasses.replace(CHUNKS[0], text=CHUNKS[0].text + " (정정)"), *CHUNKS[1:]]

    store.replace_chunks(conn, FILING, changed)

    after = _vectors(conn, FILING.rcept_no)
    assert sorted(after) == [c.index for c in CHUNKS[1:]]
    assert all(after[i] == before[i] for i in after)  # kept with their original date


@pytest.mark.integration
def test_a_failed_chunk_rewrite_leaves_the_previous_chunks_in_place(conn):
    store.replace_filing(conn, FILING, CHUNKS, LINES)
    bad = [dataclasses.replace(CHUNKS[0], kind="not-a-kind"), *CHUNKS[1:]]

    with pytest.raises(psycopg.Error):
        store.replace_chunks(conn, FILING, bad)

    assert _counts(conn, FILING.rcept_no) == (1, len(CHUNKS), len(LINES))


# ---- connections for parallel branches (task 6b.5 follow-up, ADR 0061 decision 3) -------------


def test_one_connection_serves_the_pool_interface_one_user_at_a_time():
    import threading
    import time

    shared = object()
    db = store.OneConnection(shared)
    active, peak, lock = [0], [0], threading.Lock()

    def use():
        with db.connection() as c:
            assert c is shared
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.02)
            with lock:
                active[0] -= 1

    threads = [threading.Thread(target=use) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)

    assert peak[0] == 1


def test_the_pool_holds_one_connection_per_parallel_branch():
    assert store.POOL_MAX == 6  # LangGraph's max_concurrency for the research loops (ADR 0061)


@pytest.mark.integration
def test_the_pool_lends_separate_autocommit_connections_to_parallel_branches():
    import threading

    pids: list[int] = []
    both_in = threading.Barrier(2, timeout=5)

    with store.open_pool(max_size=2) as pool:

        def branch():
            with pool.connection() as c:
                assert c.autocommit is True
                pids.append(c.execute("select pg_backend_pid()").fetchone()[0])
                both_in.wait()  # both connections are out at once

        threads = [threading.Thread(target=branch) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(5)

    assert len(set(pids)) == 2


@pytest.mark.integration
def test_a_failed_query_leaves_a_pooled_connection_usable():
    with store.open_pool(max_size=1) as pool:
        with pytest.raises(psycopg.errors.UndefinedTable), pool.connection() as c:
            c.execute("select * from public.no_such_table")
        with pool.connection() as c:
            assert c.execute("select 1").fetchone()[0] == 1


def test_a_report_fact_row_becomes_one_table_row_per_fact():
    from decimal import Decimal

    from backend.ingest.report_facts import FactRow, _fact
    from backend.ingest.store import report_fact_rows

    row = FactRow(
        "20260310000001", "00126380", 2025, "FY", "hyslrSttus", 3, "2025-12-31", None, "삼성생명 · 보통주",
        (_fact("기말 지분율", Decimal("25.10"), "%", "25.10"),
         _fact("비고", "특수관계인", None, "특수관계인")),
    )  # fmt: skip

    assert report_fact_rows(row) == [
        ("20260310000001", "00126380", 2025, "FY", "hyslrSttus", 3, False, "삼성생명 · 보통주", "기말 지분율",
         Decimal("25.10"), None, "%", "25.10", "2025-12-31", None),
        ("20260310000001", "00126380", 2025, "FY", "hyslrSttus", 3, False, "삼성생명 · 보통주", "비고",
         None, "특수관계인", None, "특수관계인", "2025-12-31", None),
    ]  # fmt: skip


def test_replace_report_facts_refuses_a_row_of_another_filing():
    from backend.ingest.report_facts import FactRow, _fact
    from backend.ingest.store import replace_report_facts

    row = FactRow(
        "x1",
        "c",
        None,
        None,
        "piicDecsn",
        0,
        None,
        "2026-01-01",
        "유상증자 결정",
        (_fact("k", "v", None, "v"),),
    )
    with pytest.raises(ValueError, match="outside"):
        replace_report_facts(None, ["x2"], [row])


@pytest.mark.integration
def test_replace_report_facts_writes_every_fact_as_printed_and_a_reload_keeps_the_keys(conn):
    from backend.ingest.report_facts import company_headcount, fact_rows

    store.replace_filing(conn, FILING, [], [])
    emp = [
        {"rcept_no": FILING.rcept_no, "fo_bbm": "DX", "sexdstn": s, "sm": n, "jan_salary_am": "1,000",
         "stlm_dt": "2025-12-31"}
        for s, n in (("남", "10"), ("여", "5"))
    ]  # fmt: skip
    share = [
        {"rcept_no": FILING.rcept_no, "nm": "가", "relate": "최대주주", "stock_knd": "보통주",
         "trmend_posesn_stock_qota_rt": "25.10", "stlm_dt": "2025-12-31"}
    ]  # fmt: skip
    rows = [
        *fact_rows(FILING, "empSttus", emp),
        company_headcount(FILING, emp),
        *fact_rows(FILING, "hyslrSttus", share),
    ]
    query = (
        "select item, derived, row_no, key, value_num::text, unit, printed from public.report_facts"
        " where rcept_no = %s order by item, derived, row_no, key"
    )

    store.replace_report_facts(conn, [FILING.rcept_no], rows)
    first = conn.execute(query, (FILING.rcept_no,)).fetchall()
    store.replace_report_facts(conn, [FILING.rcept_no], rows)

    assert conn.execute(query, (FILING.rcept_no,)).fetchall() == first
    assert ("hyslrSttus", False, 0, "기말 지분율", "25.10", "%", "25.10") in first
    assert ("empSttus", True, 0, "합계", "15", "명", None) in first
    assert len(first) == 2 * 2 + 1 + 1

    store.replace_filing(conn, FILING, [], [])  # a re-ingest deletes the filing's facts
    assert conn.execute(query, (FILING.rcept_no,)).fetchall() == []


@pytest.mark.integration
def test_a_pool_replaces_a_connection_the_database_closed_while_it_slept():
    """A hosted database that sleeps when idle closes every connection; the next question must not fail."""
    with store.open_pool(max_size=1) as pool, store.connect() as other:
        with pool.connection() as conn:
            pid = conn.info.backend_pid
        other.execute("select pg_terminate_backend(%s)", (pid,))
        with pool.connection() as conn:
            assert conn.execute("select 1").fetchone() == (1,)
