"""Keyword search: filter building (unit) and ranking against the database (integration).

The `integration` tests need the local stack with the corpus ingested (`uv run python -m
backend.ingest`); run them with `uv run pytest -m integration`.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from backend.ingest import store
from backend.ingest.chunker import chunk_report
from backend.ingest.dart_client import Filing
from backend.ingest.dart_xml import parse_report
from backend.search.keyword import MAX_K, SearchFilters, build_filters, search_keyword

SAMSUNG = "00126380"


def _where(filters: SearchFilters) -> str:
    composed, _ = build_filters(filters)
    return composed.as_string(None)


def test_no_filters_means_no_condition():
    assert build_filters(SearchFilters()) == (build_filters(SearchFilters())[0], {})
    assert _where(SearchFilters()) == "true"


def test_each_set_filter_adds_its_condition_and_parameter():
    filters = SearchFilters(corp_codes=(SAMSUNG,), fiscal_years=(2024, 2025), periods=("FY",))

    where, params = build_filters(filters)

    assert params == {"corp_codes": [SAMSUNG], "fiscal_years": [2024, 2025], "periods": ["FY"]}
    text = where.as_string(None)
    assert "c.corp_code = any(%(corp_codes)s)" in text
    assert "c.fiscal_year = any(%(fiscal_years)s)" in text
    assert text.count(" and ") == 2


def test_a_basis_filter_keeps_chunks_with_no_basis():
    where, params = build_filters(SearchFilters(basis="연결"))

    assert where.as_string(None) == "c.basis in (%(basis)s, 'none')"
    assert params == {"basis": "연결"}


def test_filing_level_filters_use_the_filing():
    filters = SearchFilters(
        report_types=("주요사항보고서",), filed_from=date(2026, 1, 1), filed_to=date(2026, 6, 30)
    )

    where, params = build_filters(filters)

    assert "f.report_type = any(%(report_types)s)" in where.as_string(None)
    assert params["filed_from"] == date(2026, 1, 1)
    assert params["filed_to"] == date(2026, 6, 30)


def test_a_filing_list_limits_search_to_those_filings():
    where, params = build_filters(SearchFilters(rcept_nos=("20260310000123", "20250311000456")))

    assert where.as_string(None) == "c.rcept_no = any(%(rcept_nos)s)"
    assert params == {"rcept_nos": ["20260310000123", "20250311000456"]}


def test_section_prefix_is_passed_as_a_list():
    _, params = build_filters(SearchFilters(section_prefix=("II. 사업의 내용",)))

    assert params == {"section_prefix": ["II. 사업의 내용"]}


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"periods": ("Q4",)}, "Unknown period"),
        ({"basis": "consolidated"}, "Unknown basis"),
        ({"report_types": ("감사보고서",)}, "Unknown report type"),
        ({"filed_from": date(2026, 2, 1), "filed_to": date(2026, 1, 1)}, "is after"),
    ],
)
def test_invalid_filters_are_refused_with_a_plain_message(kwargs, message):
    with pytest.raises(ValueError, match=message):
        SearchFilters(**kwargs)


def test_a_bare_string_where_a_tuple_belongs_is_refused():
    with pytest.raises(TypeError, match="corp_codes must be a tuple"):
        SearchFilters(corp_codes=SAMSUNG)


@pytest.mark.parametrize("k", [0, MAX_K + 1])
def test_k_out_of_range_is_refused_before_any_query(k):
    with pytest.raises(ValueError, match="k must be between"):
        search_keyword(conn=None, query="매출액", k=k)


def test_a_query_with_no_searchable_words_returns_nothing_without_a_query():
    assert search_keyword(conn=None, query="?! ... (—)") == []


# --- integration: a small test company, plus the real corpus -------------------------------

FIXTURES = Path(__file__).parent / "fixtures"
TEST_CORP = "TEST0001"  # not a real corp_code
REPORT = Filing(
    rcept_no="20260310999981",
    report_name="사업보고서 (2025.12)",
    filing_date="2026-03-10",
    fiscal_year=2025,
    corp_code=TEST_CORP,
    corp_name="테스트전자",
    report_type="사업보고서",
    period="FY",
)
OLDER = replace(
    REPORT,
    rcept_no="20250310999982",
    report_name="사업보고서 (2024.12)",
    filing_date="2025-03-10",
    fiscal_year=2024,
)
EVENT = Filing(
    rcept_no="20260821999983",
    report_name="주요사항보고서(자기주식취득결정)",
    filing_date="2026-08-21",
    fiscal_year=None,
    corp_code=TEST_CORP,
    corp_name="테스트전자",
    report_type="주요사항보고서",
    period=None,
    event_type="자기주식취득결정",
)


@pytest.fixture(scope="module")
def conn():
    with store.connect() as c:
        c.execute("delete from public.filings where corp_code = %s", (TEST_CORP,))
        report = parse_report((FIXTURES / "report_small.xml").read_bytes())
        for filing in (REPORT, OLDER):
            store.replace_filing(c, filing, chunk_report(report, filing), [])
        event = parse_report((FIXTURES / "report_event_small.xml").read_bytes())
        store.replace_filing(c, EVENT, chunk_report(event, EVENT), [])
        store.refresh_keyword_stats(c)
        yield c
        c.execute("delete from public.filings where corp_code = %s", (TEST_CORP,))
        store.refresh_keyword_stats(c)


def _test_corp(**kwargs) -> SearchFilters:
    return SearchFilters(corp_codes=(TEST_CORP,), **kwargs)


@pytest.mark.integration
def test_results_stay_inside_the_filters(conn):
    hits = search_keyword(conn, "매출 사업", _test_corp(fiscal_years=(2025,)), k=MAX_K)

    assert hits
    assert {(h.corp_code, h.fiscal_year) for h in hits} == {(TEST_CORP, 2025)}


@pytest.mark.integration
def test_results_are_ranked_best_first(conn):
    hits = search_keyword(conn, "매출 사업", _test_corp(), k=MAX_K)

    scores = [h.score for h in hits]
    assert scores == sorted(scores, reverse=True)
    assert all(s > 0 for s in scores)


@pytest.mark.integration
def test_equal_scores_go_to_the_newer_filing(conn):
    hits = search_keyword(conn, "매출", _test_corp(periods=("FY",)), k=MAX_K)

    first_pair = [h for h in hits if h.chunk_index == hits[0].chunk_index]
    assert [h.fiscal_year for h in first_pair] == [2025, 2024]


@pytest.mark.integration
def test_a_year_filter_leaves_event_filings_out_and_a_report_type_finds_them(conn):
    by_year = search_keyword(conn, "자기주식 취득", _test_corp(fiscal_years=(2025,)), k=MAX_K)
    events = search_keyword(conn, "자기주식 취득", _test_corp(report_types=("주요사항보고서",)))

    assert all(h.event_type is None for h in by_year)
    assert events
    assert {h.event_type for h in events} == {"자기주식취득결정"}


@pytest.mark.integration
def test_a_filing_date_range_selects_filings_by_date(conn):
    hits = search_keyword(conn, "매출", _test_corp(filed_to=date(2025, 12, 31)), k=MAX_K)

    assert hits
    assert {h.rcept_no for h in hits} == {OLDER.rcept_no}


@pytest.mark.integration
def test_a_basis_filter_keeps_basis_neutral_chunks(conn):
    hits = search_keyword(conn, "매출 사업 재무", _test_corp(basis="별도"), k=MAX_K)

    assert hits
    assert {h.basis for h in hits} <= {"별도", "none"}
    assert "none" in {h.basis for h in hits}


@pytest.mark.integration
def test_a_section_prefix_keeps_that_section_and_below(conn):
    everything = search_keyword(conn, "매출 사업 재무", _test_corp(), k=MAX_K)
    top_section = everything[0].section_path[0]

    hits = search_keyword(conn, "매출 사업 재무", _test_corp(section_prefix=(top_section,)), k=MAX_K)

    assert hits
    assert all(h.section_path[0] == top_section for h in hits)


@pytest.mark.integration
def test_words_that_occur_nowhere_find_nothing(conn):
    assert search_keyword(conn, "양자얽힘초전도체", _test_corp()) == []


@pytest.mark.integration
def test_samsung_2025_revenue_finds_the_revenue_section(conn):
    hits = search_keyword(
        conn, "삼성전자 2025년 매출액", SearchFilters(corp_codes=(SAMSUNG,), fiscal_years=(2025,)), k=5
    )

    assert any("매출" in " ".join(h.section_path) for h in hits), [h.section_path for h in hits]
