"""Vector search: input checks (unit) and ranking against the database (integration).

The integration tests load a small test company and give its chunks hand-made vectors, so the
nearest chunk is known; they need the local stack (`uv run pytest -m integration`).
"""

from __future__ import annotations

import inspect
from dataclasses import replace

import pytest
from psycopg import sql

from backend.ingest import store
from backend.ingest.chunker import chunk_report
from backend.ingest.dart_xml import parse_report
from backend.search import embed, vector
from backend.search.embed import ACTIVE, BadVector, halfvec_literal
from backend.search.keyword import Hit, SearchFilters, build_filters
from backend.search.vector import MAX_K, SCANS, _query, search_vector
from tests.test_keyword_search import EVENT, FIXTURES, OLDER, REPORT, TEST_CORP


def one_hot(i: int, dims: int = ACTIVE.dims) -> list[float]:
    v = [0.0] * dims
    v[i % dims] = 1.0
    return v


class FixedEmbedder:
    """Returns the same vector for every text, and counts calls."""

    def __init__(self, vector: list[float]):
        self.vector = vector
        self.calls = 0

    def embed(self, texts):
        self.calls += 1
        return [self.vector for _ in texts]


class Unused:
    def embed(self, texts):
        raise AssertionError("the question should not have been embedded")


# --- unit -----------------------------------------------------------------------------------


@pytest.mark.parametrize("k", [0, MAX_K + 1])
def test_k_out_of_range_is_refused_before_embedding(k):
    with pytest.raises(ValueError, match="k must be between"):
        search_vector(None, "매출", k=k, embedder=Unused())


def test_an_unknown_scan_is_refused():
    with pytest.raises(ValueError, match="Unknown scan"):
        search_vector(None, "매출", scan="ivfflat", embedder=Unused())


def test_scans_are_exact_and_hnsw():
    assert SCANS == ("exact", "hnsw")


def test_search_defaults_to_the_hnsw_scan():
    assert inspect.signature(search_vector).parameters["scan"].default == "hnsw"


class FakeRows:
    """Stands in for the database: each scan returns its own number of rows, and the scans run are
    recorded."""

    def __init__(self, rows_by_scan):
        self.rows_by_scan = rows_by_scan
        self.scans = []

    def __call__(self, conn, scan, statement, params):
        self.scans.append(scan)
        return [_row(i) for i in range(self.rows_by_scan[scan])]


def _row(i):
    return (
        i,
        1.0,
        "r",
        i,
        "c",
        "co",
        "rn",
        "rt",
        None,
        2025,
        "FY",
        None,
        [],
        "text",
        "none",
        None,
        None,
        None,
        None,
        None,
        None,
        "x",
    )


def test_a_short_hnsw_result_is_redone_with_the_exact_scan(monkeypatch):
    fake = FakeRows({"hnsw": 3, "exact": 8})
    monkeypatch.setattr(vector, "_fetch", fake)

    hits = search_vector(None, "매출", k=10, embedder=FixedEmbedder(one_hot(0)))

    assert fake.scans == ["hnsw", "exact"]
    assert len(hits) == 8


def test_a_full_hnsw_result_needs_no_exact_scan(monkeypatch):
    fake = FakeRows({"hnsw": 10, "exact": 10})
    monkeypatch.setattr(vector, "_fetch", fake)

    hits = search_vector(None, "매출", k=10, embedder=FixedEmbedder(one_hot(0)))

    assert fake.scans == ["hnsw"]
    assert len(hits) == 10


def test_an_exact_scan_is_never_redone(monkeypatch):
    fake = FakeRows({"hnsw": 10, "exact": 2})
    monkeypatch.setattr(vector, "_fetch", fake)

    search_vector(None, "매출", k=10, embedder=FixedEmbedder(one_hot(0)), scan="exact")

    assert fake.scans == ["exact"]


def test_a_blank_query_returns_nothing_without_embedding():
    assert search_vector(None, "   ", embedder=Unused()) == []


def test_a_bad_question_vector_is_refused_before_any_query():
    with pytest.raises(BadVector):
        search_vector(None, "매출", embedder=FixedEmbedder([0.0] * ACTIVE.dims))


# --- integration ----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def conn():
    """The test company's three filings; every chunk gets the one-hot vector of its own id, except
    the event filing's first chunk, which gets only a 'labels' vector (not the active variant)."""
    with store.connect() as c:
        c.execute("delete from public.filings where corp_code = %s", (TEST_CORP,))
        report = parse_report((FIXTURES / "report_small.xml").read_bytes())
        for filing in (REPORT, OLDER):
            store.replace_filing(c, filing, chunk_report(report, filing), [])
        event = parse_report((FIXTURES / "report_event_small.xml").read_bytes())
        store.replace_filing(c, EVENT, chunk_report(event, EVENT), [])
        rows = c.execute(
            "select c.id, c.rcept_no, c.chunk_index from public.chunks c where c.corp_code = %s",
            (TEST_CORP,),
        ).fetchall()
        for chunk_id, rcept_no, chunk_index in rows:
            variant = "labels" if (rcept_no, chunk_index) == (EVENT.rcept_no, 0) else "full"
            c.execute(
                "insert into public.chunk_embeddings (chunk_id, model_id, variant, text_sha256, embedding)"
                " values (%s, %s, %s, %s, %s::extensions.halfvec)",
                (chunk_id, ACTIVE.model_id, variant, b"\0" * 32, halfvec_literal(one_hot(chunk_id))),
            )
        yield c
        c.execute("delete from public.filings where corp_code = %s", (TEST_CORP,))


def _chunk_id(conn, rcept_no: str, chunk_index: int) -> int:
    return conn.execute(
        "select id from public.chunks where rcept_no = %s and chunk_index = %s", (rcept_no, chunk_index)
    ).fetchone()[0]


def _test_corp(**kwargs) -> SearchFilters:
    return SearchFilters(corp_codes=(TEST_CORP,), **kwargs)


@pytest.mark.integration
@pytest.mark.parametrize("scan", SCANS)
def test_the_nearest_chunk_comes_first_with_cosine_similarity_as_score(conn, scan):
    target = _chunk_id(conn, REPORT.rcept_no, 3)

    hits = search_vector(
        conn, "아무 질문", _test_corp(), k=5, embedder=FixedEmbedder(one_hot(target)), scan=scan
    )

    assert isinstance(hits[0], Hit)
    assert hits[0].chunk_id == target
    assert hits[0].score == pytest.approx(1.0)
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)


@pytest.mark.integration
def test_results_stay_inside_the_filters(conn):
    target = _chunk_id(conn, REPORT.rcept_no, 3)  # in the 2025 report: must not leak into 2024

    hits = search_vector(
        conn, "질문", _test_corp(fiscal_years=(2024,)), k=MAX_K, embedder=FixedEmbedder(one_hot(target))
    )

    assert hits
    assert {(h.corp_code, h.fiscal_year, h.rcept_no) for h in hits} == {(TEST_CORP, 2024, OLDER.rcept_no)}


@pytest.mark.integration
@pytest.mark.parametrize("scan", SCANS)
def test_a_small_filtered_slice_returns_every_chunk_up_to_k(conn, scan):
    stored = conn.execute(
        "select count(*) from public.chunks where rcept_no = %s", (OLDER.rcept_no,)
    ).fetchone()[0]

    hits = search_vector(
        conn,
        "질문",
        replace(_test_corp(), rcept_nos=(OLDER.rcept_no,)),
        k=MAX_K,
        embedder=FixedEmbedder(one_hot(0)),
        scan=scan,
    )

    assert len(hits) == stored


@pytest.mark.integration
def test_the_hnsw_scan_uses_the_models_hnsw_index_and_the_exact_scan_does_not(conn):
    """The plan, not just the rows: with no filter the HNSW scan must read the model's partial index
    (`ORDER BY` repeats the index's cast), and the exact scan must not (ADR 0035). With a narrow
    filter the planner skips the index and compares the whole slice, by design (ADR 0039; plans on
    the full corpus in `research/spikes/filtered_scan_results.json`)."""
    where, params = build_filters(SearchFilters())
    params |= {"q": halfvec_literal(one_hot(0)), "k": 10}

    def plan(scan: str) -> str:
        with conn.transaction():
            conn.execute("select set_config('hnsw.iterative_scan', 'relaxed_order', true)")
            rows = conn.execute(sql.SQL("explain ") + _query(scan, where, ACTIVE), params).fetchall()
        return "\n".join(r[0] for r in rows)

    assert "chunk_embeddings_m1_full_hnsw" in plan("hnsw")
    assert "chunk_embeddings_m1_full_hnsw" not in plan("exact")


@pytest.mark.integration
def test_hnsw_settings_apply_inside_the_search_and_do_not_outlast_it(conn):
    """SET LOCAL inside the search's own transaction: the query sees all three settings, and the
    connection (autocommit) is back to its defaults afterwards."""
    show = sql.SQL(
        "select current_setting('hnsw.iterative_scan', true), current_setting('hnsw.ef_search', true),"
        " current_setting('hnsw.max_scan_tuples', true)"
    )
    before = conn.execute(show).fetchone()

    [inside] = vector._fetch(conn, "hnsw", show, {})

    assert inside == ("relaxed_order", str(vector.EF_SEARCH), str(vector.MAX_SCAN_TUPLES))
    assert conn.execute(show).fetchone() == before
    assert before[1] != str(vector.EF_SEARCH)


@pytest.mark.integration
def test_a_chunk_without_a_vector_for_the_active_model_and_variant_is_not_returned(conn):
    labels_only = _chunk_id(conn, EVENT.rcept_no, 0)

    hits = search_vector(
        conn,
        "질문",
        _test_corp(report_types=("주요사항보고서",)),
        k=MAX_K,
        embedder=FixedEmbedder(one_hot(labels_only)),
    )

    assert hits
    assert labels_only not in {h.chunk_id for h in hits}
    assert {h.rcept_no for h in hits} == {EVENT.rcept_no}


@pytest.mark.integration
def test_equal_distances_go_to_the_newer_filing(conn):
    # A vector orthogonal to every chunk: all distances tie at 1.
    hits = search_vector(conn, "질문", _test_corp(), k=MAX_K, embedder=FixedEmbedder(one_hot(1023)))

    tied = [h for h in hits if h.score == pytest.approx(hits[0].score)]
    dates = [h.filing_date for h in tied]
    assert dates == sorted(dates, reverse=True)


@pytest.mark.integration
def test_the_question_is_embedded_once(conn):
    embedder = FixedEmbedder(one_hot(0))

    search_vector(conn, "질문", _test_corp(), k=3, embedder=embedder)

    assert embedder.calls == 1


@pytest.mark.integration
def test_samsung_revenue_question_finds_samsung_chunks_with_the_real_model(conn):
    """The slice is embedded with BGE-M3 (task 4.3): a real question finds the revenue section."""
    pytest.importorskip("sentence_transformers")
    hits = search_vector(
        conn,
        "삼성전자 2025년 매출액은 얼마인가요?",
        SearchFilters(corp_codes=("00126380",), fiscal_years=(2025,), periods=("FY",)),
        k=10,
        embedder=embed.load_embedder(ACTIVE),
    )

    assert len(hits) == 10
    assert any("매출" in h.content for h in hits[:5])


@pytest.mark.integration
def test_skipping_notes_tables_leaves_out_tables_under_a_notes_section_only(conn):
    """Task 4.8's third option: notes tables have no vector to find (keyword search still finds
    them). Tested by moving one table chunk under a notes section for the test's length."""
    table, text = (
        conn.execute(
            "select id from public.chunks where rcept_no = %s and kind = %s order by chunk_index limit 1",
            (REPORT.rcept_no, kind),
        ).fetchone()[0]
        for kind in ("table", "text")
    )
    notes = ["III. 재무에 관한 사항", "3. 연결재무제표 주석"]
    saved = conn.execute(
        "select id, section_path from public.chunks where id = any(%s)", ([table, text],)
    ).fetchall()
    conn.execute("update public.chunks set section_path = %s where id = any(%s)", (notes, [table, text]))
    try:
        skip = replace(ACTIVE, skip_notes_tables=True)
        found = {
            spec: {
                h.chunk_id
                for h in search_vector(
                    conn,
                    "질문",
                    _test_corp(),
                    k=MAX_K,
                    spec=spec,
                    embedder=FixedEmbedder(one_hot(table)),
                    scan="exact",
                )
            }
            for spec in (ACTIVE, skip)
        }
    finally:
        for chunk_id, path in saved:
            conn.execute("update public.chunks set section_path = %s where id = %s", (path, chunk_id))

    assert table in found[ACTIVE]
    assert table not in found[skip]
    assert text in found[skip]  # prose in the notes stays
    assert found[ACTIVE] - found[skip] == {table}
