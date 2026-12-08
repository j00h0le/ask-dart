"""The browsing reads (task 6b.12): a company's filings on file, one filing's contents from its stored
section paths, one section's chunks in order. Pure helpers here; the queries on the local stack
(`-m integration`)."""

from __future__ import annotations

from datetime import date

import pytest

from backend.agent.sections import Filing, Section, contents_lines, filing_line

REGULAR = Filing(
    "20260310000001", "00126380", "사업보고서 (2025.12)", "사업보고서", date(2026, 3, 10), 2025, "FY", None
)
EVENT = Filing(
    "20251114000002",
    "00126380",
    "주요사항보고서(자기주식취득결정)",
    "주요사항보고서",
    date(2025, 11, 14),
    None,
    None,
    "자기주식취득결정",
)


def test_a_regular_filing_is_named_by_its_period_and_an_event_by_its_type():
    assert REGULAR.period_key == "2025FY" and EVENT.period_key is None
    assert filing_line(REGULAR) == "20260310000001 | 2026-03-10 | 사업보고서 (2025.12) | 2025FY"
    assert filing_line(EVENT) == (
        "20251114000002 | 2025-11-14 | 주요사항보고서(자기주식취득결정) | event: 자기주식취득결정"
    )


def test_contents_indent_each_level_and_count_chunks():
    rows = [
        Section(("I. 회사의 개요",), 3),
        Section(("I. 회사의 개요", "1. 회사의 개요"), 5),
        Section(("III. 재무에 관한 사항", "7. 자금조달", "7-1. 실적"), 2),
    ]

    assert contents_lines(rows) == [
        "I. 회사의 개요 (3 chunks)",
        "  1. 회사의 개요 (5)",
        "III. 재무에 관한 사항",
        "  7. 자금조달",
        "    7-1. 실적 (2)",
    ]


def test_contents_skip_a_cover_page_with_no_section():
    assert contents_lines([Section((), 4), Section(("I. 회사의 개요",), 1)]) == ["I. 회사의 개요 (1 chunk)"]


# ---- the queries, on the local stack ----------------------------------------------------------------


@pytest.fixture(scope="module")
def conn():
    from backend.ingest import store

    with store.connect() as c:
        yield c


@pytest.fixture(scope="module")
def samsung_fy(conn) -> Filing:
    from backend.agent import sections

    return next(f for f in sections.filings(conn, "00126380") if f.period_key == "2025FY")


@pytest.mark.integration
def test_filings_list_regular_reports_and_events_newest_first_within_the_snapshot(conn):
    from backend.agent import sections

    every = sections.filings(conn, "00126380")
    assert every == sorted(every, key=lambda f: (f.filing_date, f.rcept_no), reverse=True)
    assert {f.report_type for f in every} >= {"사업보고서", "주요사항보고서"}
    one = every[0].rcept_no
    assert [f.rcept_no for f in sections.filings(conn, "00126380", rcept_nos=(one,))] == [one]
    assert sections.filings(conn, "no-such-corp") == []


@pytest.mark.integration
def test_one_filing_is_read_by_its_receipt_number(conn, samsung_fy):
    from backend.agent import sections

    assert sections.filing(conn, samsung_fy.rcept_no) == samsung_fy
    assert sections.filing(conn, "00000000000000") is None


@pytest.mark.integration
def test_sections_come_in_document_order_with_their_chunk_counts(conn, samsung_fy):
    from backend.agent import sections

    rows = sections.sections(conn, samsung_fy.rcept_no)
    tops = list(dict.fromkeys(r.path[0] for r in rows if r.path))
    assert tops.index("I. 회사의 개요") < tops.index("II. 사업의 내용") < tops.index("XII. 상세표")
    assert all(r.chunks >= 1 for r in rows)


@pytest.mark.integration
def test_a_section_is_read_whole_in_order_with_its_subsections_and_capped(conn, samsung_fy):
    from backend.agent import sections

    whole = sections.read(conn, samsung_fy.rcept_no, ("II. 사업의 내용",), limit=500)
    assert whole.total == len(whole.hits) > 10
    assert [h.chunk_index for h in whole.hits] == sorted(h.chunk_index for h in whole.hits)
    assert {h.section_path[0] for h in whole.hits} == {"II. 사업의 내용"}
    assert len({tuple(h.section_path) for h in whole.hits}) > 1  # its subsections too
    assert whole.hits[0].company == "삼성전자" and whole.hits[0].report_name == samsung_fy.report_name

    capped = sections.read(conn, samsung_fy.rcept_no, ("II. 사업의 내용",), limit=3)
    assert capped.hits == whole.hits[:3] and capped.total == whole.total

    assert sections.read(conn, samsung_fy.rcept_no, ("없는 섹션",), limit=3).total == 0
