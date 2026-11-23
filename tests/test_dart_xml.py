"""Offline tests for the DART XML → markdown parser."""

from pathlib import Path

import pytest

from backend.ingest.dart_xml import parse_report

FIXTURE = Path(__file__).parent / "fixtures" / "report_small.xml"


@pytest.fixture(scope="module")
def report():
    return parse_report(FIXTURE.read_bytes())


def test_document_metadata(report):
    assert report.document_name == "사업보고서"
    assert report.company_name == "테스트전자주식회사"


def test_sections_keep_level_and_title(report):
    assert [(s.level, s.title) for s in report.sections] == [
        (1, "I. 회사의 개요"),
        (2, "1. 회사의 개요"),
        (1, "II. 사업의 내용"),
        (2, "4. 매출 및 수주상황"),
    ]
    assert "## I. 회사의 개요" in report.markdown
    assert "### 4. 매출 및 수주상황" in report.markdown


def test_tables_are_counted_per_section(report):
    assert report.table_count == 2
    assert report.sections[1].tables == 2
    assert report.sections[3].tables == 0


def test_merged_cells_are_repeated_on_the_grid(report):
    # ROWSPAN="2" on 구분 and COLSPAN="2" on 연결대상회사수: every value keeps
    # its row and column labels, and no row is shifted.
    assert "| 구분 | 연결대상회사수 | 연결대상회사수 |" in report.markdown
    assert "| 구분 | 기초 | 기말 |" in report.markdown
    assert "| 비상장 | 2 | 2 |" in report.markdown  # TU and TE cells count as cells


def test_page_breaks_are_counted_and_marked(report):
    assert report.page_breaks == 2
    assert "<!-- page 2 -->" in report.markdown
    assert "<!-- page 3 -->" in report.markdown
    # The second break comes before section II.
    assert report.markdown.index("<!-- page 3 -->") < report.markdown.index("## II. 사업의 내용")


def test_bare_ampersand_is_kept(report):
    assert "R&D" in report.markdown


def test_spans_inside_a_paragraph_are_separated(report):
    assert "가. 연결대상 종속회사 종속기업은 3개사입니다." in report.markdown


def test_existing_entities_are_not_double_escaped():
    xml = b"<DOCUMENT><BODY><P>A &amp; B &#44032; C&D</P></BODY></DOCUMENT>"
    assert "A & B 가 C&D" in parse_report(xml).markdown


def test_broken_xml_is_recovered():
    # Unclosed <P>: recover mode keeps the text instead of failing.
    xml = "<DOCUMENT><BODY><SECTION-1><TITLE>I. 개요</TITLE><P>본문</SECTION-1></BODY></DOCUMENT>".encode()
    report = parse_report(xml)
    assert report.sections[0].title == "I. 개요"
    assert "본문" in report.markdown


def test_pipe_in_a_cell_is_escaped():
    xml = b"<DOCUMENT><BODY><TABLE><TR><TD>a|b</TD></TR></TABLE></BODY></DOCUMENT>"
    assert "| a\\|b |" in parse_report(xml).markdown
