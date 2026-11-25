"""Offline tests for the section- and table-aware chunker."""

from dataclasses import replace
from pathlib import Path

import pytest

from backend.ingest.chunker import (
    TABLE_MAX_CHARS,
    TEXT_MAX_CHARS,
    TITLE_MAX_CHARS,
    chunk_report,
    statement_basis,
)
from backend.ingest.dart_client import Filing
from backend.ingest.dart_xml import Block, ParsedReport, parse_report

FIXTURES = Path(__file__).parent / "fixtures"

FILING = Filing(
    rcept_no="20261116000001",
    report_name="분기보고서 (2026.09)",
    filing_date="2026-11-16",
    fiscal_year=2026,
    corp_code="00126380",
    corp_name="테스트전자",
    report_type="분기보고서",
    period="Q3",
)
SEC_A = ("II. 사업의 내용", "1. 사업의 개요")
SEC_B = ("II. 사업의 내용", "2. 주요 제품")


def _report(*blocks: Block) -> ParsedReport:
    return ParsedReport(
        document_name="분기보고서", company_name="테스트전자", markdown="", blocks=list(blocks)
    )


def _text(text: str, path=SEC_A, page: int = 1) -> Block:
    return Block("text", text, path, page)


def _table(
    rows: int, caption: str = "(단위 : 백만원)", unit: str | None = "백만원", cell: str = "1,000"
) -> Block:
    lines = ["| 구분 | 당기 | 전기 |", "| --- | --- | --- |"]
    lines += [f"| 항목 {i} | {cell} | {cell} |" for i in range(rows)]
    md = "\n".join(lines)
    return Block("table", f"{caption}\n\n{md}" if caption else md, SEC_A, 1, unit)


# --- Text ---


def test_short_paragraphs_in_one_section_become_one_chunk():
    chunks = chunk_report(_report(_text("첫째 문단입니다."), _text("둘째 문단입니다.")), FILING)
    assert [c.text for c in chunks] == ["첫째 문단입니다.\n\n둘째 문단입니다."]
    assert chunks[0].kind == "text"


def test_long_text_is_split_under_the_limit_without_losing_anything():
    paragraphs = [f"{i}번째 문단은 " + "매출이 늘었습니다. " * 30 for i in range(10)]
    chunks = chunk_report(_report(*(_text(p.strip()) for p in paragraphs)), FILING)
    assert len(chunks) > 1
    assert all(len(c.text) <= TEXT_MAX_CHARS for c in chunks)
    assert "\n\n".join(c.text for c in chunks) == "\n\n".join(p.strip() for p in paragraphs)


def test_one_paragraph_over_the_limit_splits_at_sentence_ends():
    sentences = [f"{i}번 사업부의 매출은 전년 대비 증가하였습니다." for i in range(100)]
    chunks = chunk_report(_report(_text(" ".join(sentences))), FILING)
    assert len(chunks) > 1
    assert all(len(c.text) <= TEXT_MAX_CHARS for c in chunks)
    assert all(c.text.endswith("습니다.") for c in chunks)  # never cut mid-sentence
    assert " ".join(c.text for c in chunks) == " ".join(sentences)


def test_a_sentence_over_the_limit_is_cut_hard():
    chunks = chunk_report(_report(_text("가" * (TEXT_MAX_CHARS * 2 + 10))), FILING)
    assert [len(c.text) for c in chunks] == [TEXT_MAX_CHARS, TEXT_MAX_CHARS, 10]


def test_text_chunk_records_the_pages_it_spans():
    chunks = chunk_report(_report(_text("앞 문단", page=3), _text("뒤 문단", page=4)), FILING)
    [chunk] = chunks
    assert (chunk.page_start, chunk.page_end) == (3, 4)


def test_block_end_page_counts_toward_the_chunk_end_page():
    block = Block("text", "긴 문단", SEC_A, 3, None, 5)
    [chunk] = chunk_report(_report(block), FILING)
    assert (chunk.page_start, chunk.page_end) == (3, 5)


# --- Sections ---


def test_chunks_never_cross_a_section_boundary():
    chunks = chunk_report(_report(_text("A 문단"), _text("B 문단", path=SEC_B)), FILING)
    assert [(c.section_path, c.text) for c in chunks] == [(SEC_A, "A 문단"), (SEC_B, "B 문단")]


def test_tiny_section_keeps_its_own_chunk():
    chunks = chunk_report(
        _report(
            _text("긴 본문입니다. " * 20), _text("해당사항 없습니다.", path=SEC_B), _text("다음", path=SEC_A)
        ),
        FILING,
    )
    assert [c.text for c in chunks][1] == "해당사항 없습니다."
    assert len(chunks) == 3  # SEC_A's text after SEC_B isn't merged back into the first chunk


def test_text_around_a_table_is_not_merged_across_it():
    chunks = chunk_report(_report(_text("표 앞의 문장입니다."), _table(2), _text("표 뒤")), FILING)
    assert [c.kind for c in chunks] == ["text", "table", "text"]


# --- Tables ---


def test_small_table_is_one_chunk_with_its_unit():
    [chunk] = chunk_report(_report(_table(3)), FILING)
    assert chunk.kind == "table"
    assert chunk.unit == "백만원"
    assert chunk.text.startswith("(단위 : 백만원)\n\n| 구분 | 당기 | 전기 |\n| --- | --- | --- |\n| 항목 0 |")


def test_text_chunks_have_no_unit():
    [chunk] = chunk_report(_report(_text("본문")), FILING)
    assert chunk.unit is None


def test_huge_table_splits_by_rows_with_caption_and_header_repeated():
    table = _table(400)
    chunks = chunk_report(_report(table), FILING)
    assert len(chunks) > 1
    head = "(단위 : 백만원)\n\n| 구분 | 당기 | 전기 |\n| --- | --- | --- |\n"
    for c in chunks:
        assert len(c.text) <= TABLE_MAX_CHARS
        assert c.text.startswith(head)
        assert (c.kind, c.unit) == ("table", "백만원")
    rows = [line for c in chunks for line in c.text[len(head) :].split("\n")]
    assert rows == [f"| 항목 {i} | 1,000 | 1,000 |" for i in range(400)]  # each row once, in order


def test_huge_table_without_a_caption_repeats_its_header():
    chunks = chunk_report(_report(_table(400, caption="", unit=None)), FILING)
    assert len(chunks) > 1
    assert all(c.text.startswith("| 구분 | 당기 | 전기 |\n| --- | --- | --- |\n| 항목") for c in chunks)


def test_a_row_that_fits_on_its_own_is_never_cut():
    # Rows that don't fit together go to separate chunks, but a row that fits is kept whole.
    big = "가" * (TABLE_MAX_CHARS // 3)
    chunks = chunk_report(_report(_table(3, cell=big)), FILING)
    assert len(chunks) == 3
    assert all(c.text.count("| 항목") == 1 for c in chunks)


def test_rows_over_the_limit_are_split_and_every_piece_keeps_its_row_label():
    # Replaces "a row over the limit stays whole": each piece now repeats the row's label
    # cell, so a number never loses it, and no piece goes over the limit.
    big = "가" * TABLE_MAX_CHARS
    chunks = chunk_report(_report(_table(3, cell=big)), FILING)
    assert all(len(c.text) <= TABLE_MAX_CHARS for c in chunks)
    for i in range(3):
        pieces = [c for c in chunks if f"| 항목 {i} |" in c.text]
        assert len(pieces) > 1
        assert {c.row_no for c in pieces} == {i}


def _prose_table(cell: str, header_rows: int = 1) -> Block:
    head = ["| 구분 | 내용 | 비고 |", "| --- | --- | --- |"]
    head += ["| 구분 | 세부 | 비고 |"] * (header_rows - 1)
    md = "\n".join([*head, "| 1. 분할방법 | " + cell + " | - |", "| 2. 분할기일 | 2025년 5월 31일 | - |"])
    return Block("table", "(단위 : 원)\n\n" + md, SEC_A, 1, "원", header_rows=header_rows)


SENTENCES = [
    f"({i}) 분할회사는 분할신설회사의 채무 {i}번에 대하여 연대하여 변제할 책임을 부담하지 아니합니다."
    for i in range(120)
]


def test_long_prose_cell_splits_at_sentence_ends_with_caption_header_and_labels():
    chunks = chunk_report(_report(_prose_table(" ".join(SENTENCES))), FILING)
    pieces = [c for c in chunks if c.row_no == 0]
    assert len(pieces) > 1
    head = "(단위 : 원)\n\n| 구분 | 내용 | 비고 |\n| --- | --- | --- |\n| 1. 분할방법 | "
    for c in pieces:
        assert len(c.text) <= TABLE_MAX_CHARS
        assert c.text.startswith(head)
        assert c.text.endswith(" | - |")
    cells = [c.text[len(head) : -len(" | - |")] for c in pieces]
    assert " ".join(cells) == " ".join(SENTENCES)  # every sentence once, in order, none cut
    assert all(cell.endswith("아니합니다.") for cell in cells)


def test_sentence_end_without_a_space_still_splits():
    text = "".join(f"{s}①" for s in SENTENCES)  # "...아니합니다.①(1) ..." as in 회사분할결정
    pieces = [c for c in chunk_report(_report(_prose_table(text)), FILING) if c.row_no == 0]
    assert len(pieces) > 1
    assert all(len(c.text) <= TABLE_MAX_CHARS for c in pieces)


def test_a_single_sentence_over_the_limit_is_cut_hard():
    sentence = "가" * (TABLE_MAX_CHARS * 2)
    pieces = [c for c in chunk_report(_report(_prose_table(sentence)), FILING) if c.row_no == 0]
    head = "(단위 : 원)\n\n| 구분 | 내용 | 비고 |\n| --- | --- | --- |\n| 1. 분할방법 | "
    assert all(len(c.text) <= TABLE_MAX_CHARS for c in pieces)
    assert "".join(c.text[len(head) : -len(" | - |")] for c in pieces) == sentence


def test_a_row_just_under_the_limit_stays_whole():
    table = _prose_table("")
    room = TABLE_MAX_CHARS - len(table.text.split("\n| 2.")[0])
    table = _prose_table("가" * (room - 1))
    chunks = chunk_report(_report(table), FILING)
    assert all(len(c.text) <= TABLE_MAX_CHARS for c in chunks)
    assert [c.row_no for c in chunks] == [None] * len(chunks)
    assert sum(c.text.count("| 1. 분할방법 |") for c in chunks) == 1


def test_pieces_keep_their_order_and_their_parent_table():
    chunks = chunk_report(
        _report(
            _text("앞 문단입니다."), _prose_table(" ".join(SENTENCES)), _text("사이 문단입니다."), _table(2)
        ),
        FILING,
    )
    assert [c.index for c in chunks] == list(range(len(chunks)))
    assert [c.table_no for c in chunks if c.kind == "text"] == [None, None]
    first = [c for c in chunks if c.table_no == 0]
    assert [c.row_no for c in first] == [0] * (len(first) - 1) + [None]  # the 2. 분할기일 row
    assert "| 2. 분할기일 |" in first[-1].text
    [second] = [c for c in chunks if c.table_no == 1]
    assert second.row_no is None


def test_every_header_row_is_repeated_on_every_piece():
    chunks = chunk_report(_report(_prose_table(" ".join(SENTENCES), header_rows=2)), FILING)
    head = "| 구분 | 내용 | 비고 |\n| --- | --- | --- |\n| 구분 | 세부 | 비고 |\n"
    assert len(chunks) > 2
    assert all(head in c.text for c in chunks)
    assert all(len(c.text) <= TABLE_MAX_CHARS for c in chunks)


def test_multi_row_header_is_repeated_when_a_table_splits_by_rows():
    table = _table(400)
    lines = table.text.split("\n")
    lines.insert(4, "| 구분 | 세부 | 세부 |")
    table = replace(table, text="\n".join(lines), header_rows=2)
    chunks = chunk_report(_report(table), FILING)
    assert len(chunks) > 1
    assert all("| --- | --- | --- |\n| 구분 | 세부 | 세부 |\n| 항목" in c.text for c in chunks)


def _wide_table(cols: int, rows: int, labels: int = 1) -> Block:
    """An XBRL-style notes table: three header rows over `cols` value columns."""
    lab = ["구분", "세부"][:labels]
    head = [
        [*lab, *["측정 전체"] * cols],
        [*lab, *[f"수준 {c % 3 + 1}" for c in range(cols)]],
        [*lab, *[f"열{c}" for c in range(cols)]],
    ]
    body = [
        [
            *[f"항목{r}" if i == 0 else f"세부{r}" for i in range(labels)],
            *[f"{r}{c:03},000" for c in range(cols)],
        ]
        for r in range(rows)
    ]
    md = [_render(head[0]), "|" + " --- |" * (labels + cols), *map(_render, head[1:]), *map(_render, body)]
    return Block(
        "table", "공정가치 서열체계 (단위 : 백만원)\n\n" + "\n".join(md), SEC_A, 1, "백만원", header_rows=3
    )


def _render(cells: list[str]) -> str:
    return "| " + " | ".join(cells) + " |"


def _cells(line: str) -> list[str]:
    return line[2:-2].split(" | ")


def test_wide_table_splits_into_column_groups_that_keep_labels_and_every_header_row():
    chunks = chunk_report(_report(_wide_table(cols=120, rows=4)), FILING)
    assert len(chunks) > 1
    assert all(len(c.text) <= TABLE_MAX_CHARS for c in chunks)
    assert {c.table_no for c in chunks} == {0}
    seen = set()
    for c in chunks:
        assert c.text.startswith("공정가치 서열체계 (단위 : 백만원)\n\n| 구분 | 측정 전체 |")
        lines = c.text.split("\n")[2:]
        top, level, names, rows = _cells(lines[0]), _cells(lines[2]), _cells(lines[3]), lines[4:]
        assert top[0] == level[0] == names[0] == "구분"
        for row in rows:
            cells = _cells(row)
            assert cells[0].startswith("항목")  # the row label travels with every group
            for name, value in zip(names[1:], cells[1:], strict=True):
                col = int(name[1:])
                assert value == f"{cells[0][2:]}{col:03},000"  # each value under its own column labels
                seen.add((cells[0], col))
    assert len(seen) == 4 * 120  # every value exactly where it belongs, none lost


def test_column_groups_keep_every_leading_label_column():
    chunks = chunk_report(_report(_wide_table(cols=120, rows=2, labels=2)), FILING)
    assert len(chunks) > 1
    for c in chunks:
        for row in c.text.split("\n")[6:]:
            assert _cells(row)[:2] in (["항목0", "세부0"], ["항목1", "세부1"])


def test_narrow_table_is_not_split_by_columns():
    chunks = chunk_report(_report(_table(400)), FILING)
    assert all(c.text.split("\n")[2] == "| 구분 | 당기 | 전기 |" for c in chunks)


# --- Table titles ---


def test_short_title_right_before_a_table_goes_into_the_table_chunk():
    chunks = chunk_report(_report(_text("본문입니다."), _text("[자기주식 보유현황]"), _table(2)), FILING)
    assert [(c.kind, c.text.split("\n")[0]) for c in chunks] == [
        ("text", "본문입니다."),
        ("table", "[자기주식 보유현황]"),
    ]
    assert chunks[1].text.startswith("[자기주식 보유현황]\n\n(단위 : 백만원)\n\n| 구분 |")
    assert chunks[1].unit == "백만원"


def test_unit_at_the_end_of_an_attached_title_fills_the_unit():
    table = _table(2, caption="", unit=None)
    [chunk] = chunk_report(_report(_text("나. 연결 손익계산서 (단위 : 백만원)"), table), FILING)
    assert chunk.unit == "백만원"
    assert chunk.text.startswith("나. 연결 손익계산서 (단위 : 백만원)\n\n| 구분 |")


def test_caption_unit_wins_over_a_unit_in_an_attached_title():
    [chunk] = chunk_report(_report(_text("나. 손익계산서 (단위 : 원)"), _table(2)), FILING)
    assert chunk.unit == "백만원"


def test_title_alone_leaves_no_tiny_text_chunk():
    chunks = chunk_report(_report(_text("7. 매출채권 및 미수금"), _table(2)), FILING)
    assert [c.kind for c in chunks] == ["table"]


def test_intro_sentence_ending_in_daeumgwa_gatseumnida_goes_with_the_table():
    intro = "보고기간종료일 현재 환율이 5% 변동할 경우 당기손익에 미치는 영향은 다음과 같습니다."
    [chunk] = chunk_report(_report(_text(intro), _table(2)), FILING)
    assert chunk.text.startswith(intro + "\n\n(단위 : 백만원)")


def test_finished_sentence_before_a_table_stays_text():
    chunks = chunk_report(_report(_text("해당사항 없습니다."), _table(2)), FILING)
    assert [(c.kind, c.text) for c in chunks][0] == ("text", "해당사항 없습니다.")


def test_long_line_before_a_table_stays_text():
    line = "가" * (TITLE_MAX_CHARS + 1)
    chunks = chunk_report(_report(_text(line), _table(2)), FILING)
    assert [c.kind for c in chunks] == ["text", "table"]


def test_title_in_another_section_is_not_attached():
    chunks = chunk_report(_report(_text("[다른 섹션 제목]", path=SEC_B), _table(2)), FILING)
    assert [(c.kind, c.section_path) for c in chunks] == [("text", SEC_B), ("table", SEC_A)]


def test_heading_and_subtitle_lines_attach_together():
    chunks = chunk_report(
        _report(
            _text("본문입니다."), _text("31. 특수관계자와의 거래"), _text("가. 당기 거래내역"), _table(2)
        ),
        FILING,
    )
    assert [c.kind for c in chunks] == ["text", "table"]
    assert chunks[1].text.startswith("31. 특수관계자와의 거래\n\n가. 당기 거래내역\n\n(단위 : 백만원)")


def test_title_lines_attach_only_while_they_fit_the_title_limit():
    first, second = "가" * 120, "나" * 40  # 120 + 2 + 40 > TITLE_MAX_CHARS
    chunks = chunk_report(_report(_text(first), _text(second), _table(2)), FILING)
    assert [(c.kind, c.text.split("\n")[0]) for c in chunks] == [("text", first), ("table", second)]


def test_title_is_repeated_on_every_piece_of_a_split_table():
    chunks = chunk_report(_report(_text("[종속기업 현황]"), _table(400)), FILING)
    assert len(chunks) > 1
    assert all(c.text.startswith("[종속기업 현황]\n\n(단위 : 백만원)\n\n| 구분 |") for c in chunks)
    assert all(len(c.text) <= TABLE_MAX_CHARS for c in chunks)


def test_table_chunk_starts_on_its_titles_page():
    title = Block("text", "[자기주식 소각현황]", SEC_A, 6)
    table = Block("table", "| 구분 |\n| --- |\n| 보통주 |", SEC_A, 7)
    [chunk] = chunk_report(_report(title, table), FILING)
    assert (chunk.page_start, chunk.page_end) == (6, 7)


# --- Caption-only tables (task 3.6) ---


def _caption(*cells: str, path=SEC_A, page: int = 1, prefix: str = "") -> Block:
    """A one-row table, the way DART lays out a title or a note as its own <TABLE>."""
    md = "| " + " | ".join(cells) + " |\n|" + " --- |" * len(cells)
    return Block("table", f"{prefix}\n\n{md}" if prefix else md, path, page)


def test_one_row_title_table_goes_on_top_of_the_next_table():
    chunks = chunk_report(_report(_text("본문입니다."), _caption("[주요 사업장 현황]"), _table(2)), FILING)
    assert [c.kind for c in chunks] == ["text", "table"]
    assert chunks[1].text.startswith("[주요 사업장 현황]\n\n(단위 : 백만원)\n\n| 구분 |")


def test_one_row_note_table_goes_under_the_table_before_it():
    chunks = chunk_report(_report(_table(2), _caption("※ 연결 기준입니다."), _text("본문입니다.")), FILING)
    assert [c.kind for c in chunks] == ["table", "text"]
    assert chunks[0].text.endswith("| 항목 1 | 1,000 | 1,000 |\n\n※ 연결 기준입니다.")


def test_note_with_no_table_before_it_goes_on_top_of_the_next_table():
    chunks = chunk_report(
        _report(_text("본문입니다."), _caption("(*) 지분율 기준입니다."), _table(2)), FILING
    )
    assert [c.kind for c in chunks] == ["text", "table"]
    assert chunks[1].text.startswith("(*) 지분율 기준입니다.\n\n(단위 : 백만원)")


def test_intro_caption_between_two_tables_goes_on_top_of_the_next_one():
    intro = "연금 급여지급액의 만기 분석은 다음과 같습니다."
    chunks = chunk_report(_report(_table(2), _caption(intro), _table(2)), FILING)
    assert [c.kind for c in chunks] == ["table", "table"]
    assert not chunks[0].text.endswith(intro)
    assert chunks[1].text.startswith(intro + "\n\n(단위 : 백만원)")


def test_intro_caption_ending_in_araewa_gatseumnida_goes_on_top_of_the_next_table():
    intro = "연금 급여지급액의 만기 분석은 아래와 같습니다."
    chunks = chunk_report(_report(_table(2), _caption(intro), _table(2)), FILING)
    assert chunks[1].text.startswith(intro + "\n\n(단위 : 백만원)")


def test_note_marked_intro_caption_goes_on_top_of_the_next_table():
    intro = "(*) 가중평균유통보통주식수의 계산내용은 다음과 같습니다."
    chunks = chunk_report(_report(_table(2), _caption(intro), _table(2)), FILING)
    assert chunks[1].text.startswith(intro + "\n\n(단위 : 백만원)")


def test_intro_text_line_ending_in_araewa_gatseumnida_goes_with_the_table():
    intro = "당기말 현재 만기 분석은 아래와 같습니다."
    [chunk] = chunk_report(_report(_text(intro), _table(2)), FILING)
    assert chunk.text.startswith(intro + "\n\n(단위 : 백만원)")


def test_title_with_no_table_after_it_goes_under_the_table_before_it():
    chunks = chunk_report(_report(_table(2), _caption("[△는 부(-)의 값임]"), _text("본문입니다.")), FILING)
    assert [c.kind for c in chunks] == ["table", "text"]
    assert chunks[0].text.endswith("\n\n[△는 부(-)의 값임]")


def test_heading_and_period_captions_attach_together_to_the_next_table():
    chunks = chunk_report(
        _report(_text("본문입니다."), _caption("【자기주식 취득금액 한도】"), _caption("전기"), _table(2)),
        FILING,
    )
    assert [c.kind for c in chunks] == ["text", "table"]
    assert chunks[1].text.startswith("【자기주식 취득금액 한도】\n\n전기\n\n(단위 : 백만원)")


def test_caption_with_its_unit_line_gives_the_next_table_its_unit():
    caption = _caption("", "[△는 부(-)의 값임]", prefix="(단위 : 억원)")
    [chunk] = chunk_report(_report(caption, _table(2, caption="", unit=None)), FILING)
    assert chunk.text.startswith("(단위 : 억원) [△는 부(-)의 값임]\n\n| 구분 |")
    assert chunk.unit == "억원"


def test_viewer_navigation_link_is_dropped():
    chunks = chunk_report(_report(_table(2), _caption("☞ 본문 위치로 이동"), _text("본문입니다.")), FILING)
    assert all("본문 위치로 이동" not in c.text for c in chunks)


def test_caption_between_texts_stays_its_own_chunk():
    chunks = chunk_report(_report(_text("가."), _caption("[참고]"), _text("나.")), FILING)
    assert [c.kind for c in chunks] == ["text", "table", "text"]


def test_caption_in_another_section_is_not_attached():
    chunks = chunk_report(_report(_table(2), _caption("※ 기준입니다.", path=SEC_B)), FILING)
    assert [(c.kind, c.section_path) for c in chunks] == [("table", SEC_A), ("table", SEC_B)]


def test_table_with_two_rows_is_not_a_caption():
    two_rows = Block("table", "| 구분 | 값 |\n| --- | --- |\n| 유형 | 상장 |", SEC_A, 1)
    chunks = chunk_report(_report(_table(2), two_rows), FILING)
    assert len(chunks) == 2


def test_note_under_a_split_table_rides_on_its_last_piece():
    chunks = chunk_report(_report(_table(400), _caption("※ 연결 기준입니다.")), FILING)
    assert len(chunks) > 1
    assert chunks[-1].text.endswith("\n\n※ 연결 기준입니다.")
    assert all("※" not in c.text for c in chunks[:-1])
    assert all(c.text.split("\n")[-1].startswith("|") for c in chunks[:-1])
    assert all(len(c.text) <= TABLE_MAX_CHARS for c in chunks)


def test_note_that_does_not_fit_the_last_piece_becomes_its_own_chunk():
    note = "※ " + "가" * 250 + "."
    for rows in range(40, 400):  # find a table whose last piece is too full for the note
        pieces = chunk_report(_report(_table(rows)), FILING)
        if len(pieces) > 1 and len(pieces[-1].text) + 2 + len(note) > TABLE_MAX_CHARS:
            break
    chunks = chunk_report(_report(_table(rows), _caption(note)), FILING)
    assert [c.text for c in chunks[:-1]] == [c.text for c in pieces]
    assert chunks[-1].text == note


def test_note_extends_the_table_chunk_to_its_page():
    table = Block("table", "| 구분 |\n| --- |\n| 보통주 |", SEC_A, 6)
    [chunk] = chunk_report(_report(table, _caption("※ 기준입니다.", page=7)), FILING)
    assert (chunk.page_start, chunk.page_end) == (6, 7)


# --- Metadata ---


def test_every_chunk_carries_the_filing_metadata_and_an_order():
    chunks = chunk_report(_report(_text("A"), _table(2), _text("B", path=SEC_B)), FILING)
    for i, c in enumerate(chunks):
        assert (c.corp_code, c.company, c.fiscal_year, c.period) == ("00126380", "테스트전자", 2026, "Q3")
        assert (c.filing_date, c.report_type, c.rcept_no) == ("2026-11-16", "분기보고서", "20261116000001")
        assert c.index == i


@pytest.mark.parametrize(
    ("path", "basis"),
    [
        (("III. 재무에 관한 사항", "2. 연결재무제표"), "연결"),
        (("III. 재무에 관한 사항", "3. 연결재무제표 주석"), "연결"),
        (("III. 재무에 관한 사항", "4. 재무제표"), "별도"),
        (("III. 재무에 관한 사항", "5. 재무제표 주석"), "별도"),
        (("III. 재무에 관한 사항", "2. 별도재무제표"), "별도"),
        (("III. 재무에 관한 사항", "1. 요약재무정보"), "none"),
        (("XII. 상세표", "1. 연결대상 종속회사 현황(상세)"), "none"),
        (("II. 사업의 내용", "4. 매출 및 수주상황"), "none"),
        ((), "none"),
    ],
)
def test_statement_basis_comes_from_the_section_path(path, basis):
    assert statement_basis(path) == basis


# --- A real-shaped quarterly report, end to end ---


def test_quarterly_report_fixture_chunks_correctly():
    report = parse_report((FIXTURES / "report_quarterly_small.xml").read_bytes())
    chunks = chunk_report(report, FILING)
    got = [
        (c.kind, c.section_path[-1] if c.section_path else "", c.basis, c.unit, c.page_start) for c in chunks
    ]
    assert got == [
        ("text", "", "none", None, 1),  # cover
        ("text", "1. 회사의 개요", "none", None, 2),
        ("text", "2. 회사의 연혁", "none", None, 2),
        ("text", "1. 요약재무정보", "none", None, 3),
        ("table", "2. 연결재무제표", "연결", "백만원", 3),
        ("text", "3. 연결재무제표 주석", "연결", None, 3),
        ("table", "3. 연결재무제표 주석", "연결", "백만원", 3),
        ("table", "4. 재무제표", "별도", "백만원", 4),
    ]
    # Short "기재하지 않습니다" sections stay as their own small chunks.
    assert chunks[1].text.startswith(
        "회사의 개요는 기업공시서식 작성기준에 따라 분기보고서에 기재하지 않습니다."
    )
    # Three-month and year-to-date columns stay side by side under their headers.
    income = chunks[4].text
    assert income.startswith("연결 손익계산서 제 58 기 3분기 2026.01.01 부터 2026.09.30 까지 (단위 : 백만원)")
    assert "|  | 3개월 | 누적 |" in income
    assert "| 매출액 | 90,000 | 250,000 |" in income
    # The notes' paragraphs come out as text, not as one giant table.
    assert chunks[5].text == "가. 연결회사의 개요\n\n회사의 사업은 DX 부문과 DS 부문으로 구성되어 있습니다."


# --- Contextual header (task 2.4) ---


def test_text_chunk_header_names_company_report_and_section():
    [chunk] = chunk_report(_report(_text("매출이 증가하였습니다.")), FILING)
    assert chunk.header == "[테스트전자 · 2026 3분기보고서 · II. 사업의 내용 › 1. 사업의 개요]"
    assert chunk.text == "매출이 증가하였습니다."  # the raw passage stays as it was, for citations


def test_table_chunk_gets_the_same_header_and_keeps_its_raw_text():
    [chunk] = chunk_report(_report(_table(2)), FILING)
    assert chunk.header == "[테스트전자 · 2026 3분기보고서 · II. 사업의 내용 › 1. 사업의 개요]"
    assert chunk.text.startswith("(단위 : 백만원)\n\n| 구분 |")


def test_every_piece_of_a_split_table_has_the_header():
    chunks = chunk_report(_report(_table(400)), FILING)
    assert len(chunks) > 1
    assert {c.header for c in chunks} == {
        "[테스트전자 · 2026 3분기보고서 · II. 사업의 내용 › 1. 사업의 개요]"
    }


@pytest.mark.parametrize(
    ("report_type", "period", "fiscal_year", "label"),
    [
        ("사업보고서", "FY", 2025, "FY2025 사업보고서"),
        ("반기보고서", "H1", 2026, "2026 반기보고서"),
        ("분기보고서", "Q1", 2026, "2026 1분기보고서"),
        ("분기보고서", "Q3", 2026, "2026 3분기보고서"),
    ],
)
def test_header_labels_each_report_type_and_period(report_type, period, fiscal_year, label):
    filing = Filing("1", "x", "2026-03-10", fiscal_year, "00126380", "삼성전자", report_type, period)
    [chunk] = chunk_report(_report(_text("본문", path=("II. 사업의 내용", "4. 매출 및 수주상황"))), filing)
    assert chunk.header == f"[삼성전자 · {label} · II. 사업의 내용 › 4. 매출 및 수주상황]"


def test_header_without_a_section_leaves_the_path_out():
    [chunk] = chunk_report(_report(_text("분 기 보 고 서", path=())), FILING)
    assert chunk.header == "[테스트전자 · 2026 3분기보고서]"


# ---- 주요사항보고서: event filings (task 2.9, ADR 0019) ----

EVENT = Filing(
    rcept_no="20260821000616",
    report_name="주요사항보고서(자기주식취득결정)",
    filing_date="2026-08-21",
    fiscal_year=None,
    corp_code="00126380",
    corp_name="삼성전자",
    report_type="주요사항보고서",
    period=None,
    event_type="자기주식취득결정",
)


def test_event_chunks_carry_the_filing_date_and_event_in_the_header():
    report = parse_report((FIXTURES / "report_event_small.xml").read_bytes())
    chunks = chunk_report(report, EVENT)
    deal = next(c for c in chunks if c.section_path == ("자기주식 취득 결정",))
    assert deal.header == "[삼성전자 · 2026-08-21 주요사항보고서(자기주식취득결정) · 자기주식 취득 결정]"
    assert {(c.fiscal_year, c.period, c.event_type) for c in chunks} == {(None, None, "자기주식취득결정")}
    assert {c.basis for c in chunks} == {"none"}
    assert any(c.kind == "table" and "53,285,968" in c.text for c in chunks)


def test_event_header_drops_correction_prefixes_but_keeps_an_extension():
    corrected = replace(EVENT, report_name="[기재정정]주요사항보고서(자기주식취득결정)")
    extended = replace(
        EVENT,
        report_name="[연장결정]주요사항보고서(자기주식취득신탁계약체결결정)",
        event_type="자기주식취득신탁계약체결결정",
    )
    [a] = chunk_report(_report(_text("본문", path=())), corrected)
    [b] = chunk_report(_report(_text("본문", path=())), extended)
    assert a.header == "[삼성전자 · 2026-08-21 주요사항보고서(자기주식취득결정)]"
    assert b.header == "[삼성전자 · 2026-08-21 [연장결정]주요사항보고서(자기주식취득신탁계약체결결정)]"


def test_event_chunks_have_basis_none_even_under_a_financial_statement_title():
    # A merger decision can carry the target's statements; events have no statement basis (ADR 0019).
    merger = replace(EVENT, report_name="주요사항보고서(회사합병결정)", event_type="회사합병결정")
    [chunk] = chunk_report(_report(_text("자산총계 100", path=("합병대상회사", "연결재무제표"))), merger)
    assert chunk.basis == "none"
