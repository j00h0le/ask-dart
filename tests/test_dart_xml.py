"""Offline tests for the DART XML → markdown parser."""

from pathlib import Path

import pytest

from backend.ingest.dart_xml import Block, parse_report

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
    # Unit tables ("(단위 : 사)") are captions, not tables of their own.
    assert report.table_count == 2
    assert report.sections[1].tables == 1
    assert report.sections[3].tables == 1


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


# --- Blocks: units, section paths and pages (task 2.2) ---


def _doc(body: str) -> bytes:
    return f"<DOCUMENT><BODY><SECTION-1><TITLE>I. 개요</TITLE>{body}</SECTION-1></BODY></DOCUMENT>".encode()


UNIT_TABLE = '<TABLE BORDER="0"><TR><TD>(단위 : 억원)</TD></TR></TABLE>'
DATA_TABLE = '<TABLE BORDER="1"><TR><TH>구분</TH><TH>금액</TH></TR><TR><TD>매출</TD><TD>100</TD></TR></TABLE>'


def test_unit_table_is_not_emitted_on_its_own(report):
    table_blocks = [b for b in report.blocks if b.kind == "table"]
    assert len(table_blocks) == 2
    assert not any(b.text.strip() == "(단위 : 사)" for b in report.blocks)


def test_unit_table_is_attached_to_the_table_that_follows(report):
    first = next(b for b in report.blocks if b.kind == "table")
    assert first.unit == "사"
    assert first.text.startswith("(단위 : 사)\n\n| 구분 | 연결대상회사수 |")
    # The markdown keeps the unit right above its table, in one block.
    assert "(단위 : 사)\n\n| 구분 | 연결대상회사수 | 연결대상회사수 |" in report.markdown


def test_samsung_fy2025_sanity_value_is_found_with_its_unit_and_section(report):
    sales = next(b for b in report.blocks if "3,336,059" in b.text)
    assert sales.kind == "table"
    assert sales.unit == "억원"
    assert sales.section_path == ("II. 사업의 내용", "4. 매출 및 수주상황")
    assert "| 합계 | 3,336,059 |" in sales.text


def test_blocks_carry_section_path_and_page(report):
    intro = next(b for b in report.blocks if b.text.startswith("당사는 반도체"))
    assert intro == Block(
        kind="text",
        text="당사는 반도체와 R&D 중심의 전자 회사입니다.",
        section_path=("I. 회사의 개요", "1. 회사의 개요"),
        page=2,  # the cover page ends with a page break
    )
    sales_text = next(b for b in report.blocks if b.text == "매출액은 100조원입니다.")
    assert sales_text.page == 3
    assert sales_text.section_path == ("II. 사업의 내용", "4. 매출 및 수주상황")


def test_text_before_any_section_has_an_empty_path(report):
    cover = report.blocks[0]
    assert cover.text == "사 업 보 고 서"
    assert cover.section_path == ()
    assert cover.page == 1


def test_section_path_drops_deeper_levels_when_a_sibling_starts():
    xml = (
        "<DOCUMENT><BODY>"
        "<SECTION-1><TITLE>I. 가</TITLE><SECTION-2><TITLE>1. 나</TITLE><P>a</P></SECTION-2>"
        "<P>b</P></SECTION-1>"
        "<SECTION-1><TITLE>II. 다</TITLE><P>c</P></SECTION-1>"
        "</BODY></DOCUMENT>"
    ).encode()
    paths = {b.text: b.section_path for b in parse_report(xml).blocks}
    assert paths == {"a": ("I. 가", "1. 나"), "b": ("I. 가",), "c": ("II. 다",)}


def test_caption_table_with_date_and_title_keeps_all_its_text():
    caption = (
        '<TABLE BORDER="0"><TR><TD>연결 재무상태표</TD></TR><TR><TD>제 57 기 2025.12.31 현재</TD></TR>'
        "<TR><TD>(단위 : 백만원)</TD></TR></TABLE>"
    )
    report = parse_report(_doc(caption + DATA_TABLE))
    [table] = report.blocks
    assert table.unit == "백만원"
    assert table.text.startswith(
        "연결 재무상태표 제 57 기 2025.12.31 현재 (단위 : 백만원)\n\n| 구분 | 금액 |"
    )


def test_multi_cell_unit_line_gives_the_unit():
    caption = (
        '<TABLE BORDER="0"><TR><TD>(기준일 :</TD><TD>2025년 12월 31일</TD><TD>)</TD>'
        "<TD>(단위 : 주, %)</TD></TR></TABLE>"
    )
    [table] = parse_report(_doc(caption + DATA_TABLE)).blocks
    assert table.unit == "주, %"
    assert table.text.startswith("(기준일 : 2025년 12월 31일 ) (단위 : 주, %)\n\n|")


def test_unit_table_survives_a_page_break_before_its_table():
    report = parse_report(_doc(UNIT_TABLE + "<PGBRK/>" + DATA_TABLE))
    [table] = report.blocks
    assert table.unit == "억원"
    assert table.page == 1  # cited where the block starts


def test_unit_table_without_a_following_table_stays_as_text():
    report = parse_report(_doc(UNIT_TABLE + "<P>본문</P>"))
    assert [(b.kind, b.text, b.unit) for b in report.blocks] == [
        ("text", "(단위 : 억원)", None),
        ("text", "본문", None),
    ]
    assert report.table_count == 0


def test_unit_table_does_not_carry_into_the_next_section():
    xml = (
        "<DOCUMENT><BODY>"
        f"<SECTION-1><TITLE>I. 가</TITLE>{UNIT_TABLE}</SECTION-1>"
        f"<SECTION-1><TITLE>II. 나</TITLE>{DATA_TABLE}</SECTION-1>"
        "</BODY></DOCUMENT>"
    ).encode()
    blocks = parse_report(xml).blocks
    assert [(b.kind, b.section_path, b.unit) for b in blocks] == [
        ("text", ("I. 가",), None),
        ("table", ("II. 나",), None),
    ]


def test_bordered_table_mentioning_a_unit_is_a_real_table():
    table = '<TABLE BORDER="1"><TR><TD>보유주식수(단위: 주)</TD><TD>134,027,281</TD></TR></TABLE>'
    [block] = parse_report(_doc(table)).blocks
    assert block.kind == "table"
    assert block.unit is None


def test_large_borderless_layout_table_is_not_a_unit_caption():
    rows = "".join(f"<TR><TD>행 {i} (단위 : 백만원)</TD></TR>" for i in range(8))
    [block] = parse_report(_doc(f'<TABLE BORDER="0">{rows}</TABLE>')).blocks
    assert block.kind == "table"
    assert block.unit is None


def test_layout_table_holding_paragraphs_and_tables_is_walked_into():
    # The notes to the financial statements sit inside one borderless table
    # whose cell holds paragraphs and real tables: each comes out on its own.
    wrapper = (
        '<TABLE BORDER="0"><TBODY><TR><TD>'
        "<P>가. 연결회사의 개요</P><P>나. 종속기업 현황</P>"
        f"{UNIT_TABLE}{DATA_TABLE}"
        "</TD></TR></TBODY></TABLE>"
    )
    report = parse_report(_doc(wrapper))
    assert [(b.kind, b.unit) for b in report.blocks] == [("text", None), ("text", None), ("table", "억원")]
    assert report.blocks[2].text.startswith("(단위 : 억원)\n\n| 구분 | 금액 |")
    assert report.table_count == 1


def test_unit_paragraph_is_a_caption_too():
    report = parse_report(_doc("<P>(단위 : 백만원)</P>" + DATA_TABLE))
    [table] = report.blocks
    assert table.unit == "백만원"
    assert table.text.startswith("(단위 : 백만원)\n\n|")


def test_sentence_mentioning_a_unit_is_not_a_caption():
    report = parse_report(_doc("<P>다음과 같습니다. (단위 : 백만원)</P>" + DATA_TABLE))
    assert [(b.kind, b.unit) for b in report.blocks] == [("text", None), ("table", None)]


def test_block_spanning_a_page_break_records_its_end_page():
    report = parse_report(_doc(UNIT_TABLE + "<PGBRK/>" + DATA_TABLE + "<P>다음</P>"))
    table, text = report.blocks
    assert (table.page, table.page_end) == (1, 2)
    assert (text.page, text.page_end) == (2, None)  # None: ends where it starts


@pytest.mark.parametrize(
    "label",
    [
        "<정정 전>",
        "<기후변화>",
        "<신 설>",
        "<표1>",
        "< 스마트폰 시장 >",
        "<JB금융지주>",
        "<Ataturk>",
        "<Olumlu dunya>",
        "<ESG>",
        "<A사>",
    ],
)
def test_angle_bracket_label_in_text_is_kept_as_text(label):
    # Found in real filings (POSCO홀딩스, KB금융, 현대자동차 ...): a Korean word is a valid tag name,
    # so "<기후변화>" read as an unclosed element swallowed every later section and table.
    # ASCII labels do the same (JB금융지주 "<JB금융지주>", CJ CGV "<Ataturk>", task 2.8).
    body = f"<P>{label} 본문입니다.</P><SECTION-2><TITLE>1. 매출</TITLE>{DATA_TABLE}</SECTION-2>"
    report = parse_report(_doc(body))
    assert [s.title for s in report.sections] == ["I. 개요", "1. 매출"]
    assert report.table_count == 1
    assert f"{label} 본문입니다." in [b.text for b in report.blocks]


@pytest.mark.parametrize(
    "attr", ['ENG=""Snow Corporation"', 'ENG="Provisions for credit losses ""', 'ENG="plain"']
)
def test_broken_quotes_in_an_english_name_attribute_do_not_cut_the_document(attr):
    # Found in real filings (LG화학, NAVER, KB금융): a stray quote in ENG="..." made lxml give up
    # after enough errors, dropping every later section and table.
    cell = f'<TE {attr} WIDTH="111">스노우 주식회사</TE>'
    broken = f'<TABLE BORDER="1"><TR>{cell}<TD>1</TD></TR></TABLE>' * 30
    body = f"{broken}<SECTION-2><TITLE>9. 마지막</TITLE>{DATA_TABLE}</SECTION-2>"
    report = parse_report(_doc(body))
    assert [s.title for s in report.sections] == ["I. 개요", "9. 마지막"]
    assert report.table_count == 31
    assert "스노우 주식회사" in report.markdown


# ---- coverage check: every raw section and body table must reach the walk (task 2.8 follow-up) ----
# Twice a new layout silently dropped whole sections (tasks 2.6, 2.8); the parser now reports it.


def test_a_complete_report_has_no_coverage_gaps(report):
    assert report.coverage_gaps == []


def test_unit_layout_and_data_tables_all_count_as_reached():
    layout = f'<TABLE BORDER="0"><TR><TD><P>주석</P>{UNIT_TABLE}{DATA_TABLE}</TD></TR></TABLE>'
    assert parse_report(_doc(f"{UNIT_TABLE}{DATA_TABLE}{layout}")).coverage_gaps == []


def test_cover_page_tables_outside_the_body_are_not_counted():
    xml = _doc("").replace(b"<DOCUMENT>", f"<DOCUMENT><COVER>{DATA_TABLE}</COVER>".encode())
    assert parse_report(xml).coverage_gaps == []


def test_a_section_trapped_in_a_paragraph_is_reported():
    # What an unclosed element does after lxml's recovery: the rest of the report nests inside it.
    trapped = f"<P>본문<SECTION-2><TITLE>2. 사업</TITLE>{DATA_TABLE}</SECTION-2></P>"
    assert parse_report(_doc(trapped)).coverage_gaps == ["sections: 1 of 2 reached", "tables: 0 of 1 reached"]


def test_a_table_trapped_in_a_paragraph_is_reported():
    assert parse_report(_doc(f"<P>본문{DATA_TABLE}</P>")).coverage_gaps == ["tables: 0 of 1 reached"]


# --- Table headers, merged cells and in-table units (task 3.0) ---


def _table_block(xml: str) -> Block:
    [block] = [b for b in parse_report(_doc(xml)).blocks if b.kind == "table"]
    return block


def test_every_thead_row_counts_as_the_header():
    table = (
        '<TABLE BORDER="1"><THEAD>'
        '<TR><TH ROWSPAN="2">회사명</TH><TH COLSPAN="3">당기말</TH></TR>'
        "<TR><TH>지분율</TH><TH>취득원가</TH><TH>장부금액</TH></TR>"
        "</THEAD><TBODY><TR><TD>가회사</TD><TD>50%</TD><TD>100</TD><TD>90</TD></TR></TBODY></TABLE>"
    )
    block = _table_block(table)
    assert block.header_rows == 2
    assert block.text.split("\n")[:3] == [
        "| 회사명 | 당기말 | 당기말 | 당기말 |",
        "| --- | --- | --- | --- |",
        "| 회사명 | 지분율 | 취득원가 | 장부금액 |",
    ]


def test_table_without_thead_uses_its_first_row_as_the_header():
    assert _table_block(DATA_TABLE).header_rows == 1
    assert _table_block(DATA_TABLE).text.startswith("| 구분 | 금액 |\n| --- | --- |\n| 매출 | 100 |")


def test_long_first_row_without_thead_is_a_row_not_the_header():
    long = "정관 제9조 신주인수권 내용입니다. " * 20  # well over HEADER_MAX_CHARS
    table = (
        f'<TABLE BORDER="1"><TR><TD>정관</TD><TD>{long.strip()}</TD></TR>'
        "<TR><TD>결산일</TD><TD>12월 31일</TD></TR></TABLE>"
    )
    block = _table_block(table)
    lines = block.text.split("\n")
    assert block.header_rows == 1
    assert lines[0] == "|  |  |"  # an empty header row: nothing to repeat
    assert lines[2].startswith("| 정관 | 정관 제9조")


def test_long_merged_cell_is_written_once():
    long = "분할회사는 상장법인으로 존속합니다. " * 10
    table = (
        '<TABLE BORDER="1"><TR><TD>구분</TD><TD>내용</TD><TD>비고</TD></TR>'
        f'<TR><TD>1. 분할방법</TD><TD COLSPAN="2">{long.strip()}</TD></TR></TABLE>'
    )
    block = _table_block(table)
    row = block.text.split("\n")[2]
    assert row.count("분할회사는") == 10  # once, not twice
    assert row.endswith(" |  |")


def test_long_cell_spanning_rows_is_written_once():
    long = "이 계약은 이사회 결의로 정합니다. " * 10
    table = (
        f'<TABLE BORDER="1"><TR><TD>구분</TD><TD>내용</TD></TR>'
        f'<TR><TD>가</TD><TD ROWSPAN="2">{long.strip()}</TD></TR><TR><TD>나</TD></TR></TABLE>'
    )
    lines = _table_block(table).text.split("\n")
    assert lines[2].count("이 계약은") == 10
    assert lines[3] == "| 나 |  |"


def test_unit_row_inside_the_table_fills_the_unit_and_is_not_the_header():
    table = (
        '<TABLE BORDER="1"><TR><TD COLSPAN="3">(단위:천원)</TD></TR>'
        "<TR><TD>구분</TD><TD>당기</TD><TD>전기</TD></TR><TR><TD>매출</TD><TD>1</TD><TD>2</TD></TR></TABLE>"
    )
    block = _table_block(table)
    assert block.unit == "천원"
    assert block.text.startswith("(단위:천원)\n\n| 구분 | 당기 | 전기 |\n| --- | --- | --- |\n| 매출 |")


def test_unit_row_at_the_top_of_a_thead_is_not_counted_as_a_header_row():
    table = (
        '<TABLE BORDER="1"><THEAD><TR><TD COLSPAN="2">(단위 : 백만원)</TD></TR>'
        "<TR><TH>구분</TH><TH>금액</TH></TR></THEAD><TBODY><TR><TD>매출</TD><TD>1</TD></TR></TBODY></TABLE>"
    )
    block = _table_block(table)
    assert (block.unit, block.header_rows) == ("백만원", 1)
    assert block.text.startswith("(단위 : 백만원)\n\n| 구분 | 금액 |")


def test_caption_unit_wins_over_a_unit_row_inside_the_table():
    table = (
        '<TABLE BORDER="1"><TR><TD COLSPAN="2">(단위:천원)</TD></TR>'
        "<TR><TD>구분</TD><TD>금액</TD></TR></TABLE>"
    )
    block = _table_block(UNIT_TABLE + table)
    assert block.unit == "억원"
    assert block.text.startswith("(단위 : 억원) (단위:천원)\n\n| 구분 | 금액 |")


def test_unit_with_a_prefix_is_a_caption():
    block = _table_block("<P>(원화 단위: 백만원)</P>" + DATA_TABLE)
    assert block.unit == "백만원"
    assert block.text.startswith("(원화 단위: 백만원)\n\n| 구분 |")
