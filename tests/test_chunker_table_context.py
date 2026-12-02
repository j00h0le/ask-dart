"""A table keeps its notes and its bracketed title (proposal, research/findings/chunker-table-context.md).

The two cases come from the AI judge check (task 6a.12): SK하이닉스 FY2025 사업보고서 laid out its
staff-table notes as a notes-only table of three rows, which stayed its own chunk (eval answer
cmp-007); 휴젤 FY2024 사업보고서 put a "1) 개인별 보수지급금액" title line between the caption
"<보수지급금액 5억원 이상 중 상위 5명의 개인별 보수현황>" and its table, so the caption stayed
alone and the table read like the directors' one (eval answer num-010). The blocks below copy the
parser's output for those filings, cut down. The last tests guard against joining too much.
"""

from backend.ingest.chunker import chunk_report
from backend.ingest.dart_client import Filing
from backend.ingest.dart_xml import Block, ParsedReport

FILING = Filing(
    rcept_no="20260317000635",
    report_name="사업보고서 (2025.12)",
    filing_date="2026-03-17",
    fiscal_year=2025,
    corp_code="00164779",
    corp_name="SK하이닉스",
    report_type="사업보고서",
    period="FY",
)
STAFF = ("VIII. 임원 및 직원 등에 관한 사항", "1. 임원 및 직원 등의 현황")
PAY = ("VIII. 임원 및 직원 등에 관한 사항", "2. 임원의 보수 등")

STAFF_TABLE = (
    "(기준일 : 2025년 12월 31일 ) (단위 : 백만원)\n\n"
    "| 사업부문 | 성별 | 합 계 | 연간급여총 액 | 1인평균급여액 |\n"
    "| --- | --- | --- | --- | --- |\n"
    "| 반도체 | 남 | 23,037 | 4,350,000 | 190 |\n"
    "| 합 계 | 합 계 | 34,549 | 6,148,031 | 185 |"
)
NOTE_1 = "※ 직원수는 기준일 현재 본사 재직자 기준이며, 회장, 부회장 및 등기임원 제외"
NOTE_2 = "※ 상기 급여총액은 소득세법 제20조에 따른 근로소득지급명세서의 근로소득기준입니다."
NOTE_3 = "※ 소속 외 근로자는 고용형태공시를 위해 연 1회 파악하고 있습니다.(2025.03.31 기준)"

DIRECTORS_TABLE = (
    "(단위 : 백만원)\n\n"
    "| 이름 | 직위 | 보수총액 |\n| --- | --- | --- |\n"
    "| 차석용 | 회장 | 2,760 |\n| 손지훈 (사임) | 사내이사 | 1,814 |"
)
TOP5_TABLE = (
    "(단위 : 백만원)\n\n"
    "| 이름 | 직위 | 보수총액 |\n| --- | --- | --- |\n"
    "| 차석용 | 회장 | 2,760 |\n| 손지훈 (사임) | 사내이사 | 1,814 |\n| 이창진 (사임) | 부사장 | 1,024 |"
)


def _report(*blocks: Block) -> ParsedReport:
    return ParsedReport(
        document_name="사업보고서", company_name="SK하이닉스", markdown="", blocks=list(blocks)
    )


def _text(text: str, path=STAFF) -> Block:
    return Block("text", text, path, 15)


def _table(text: str, path=STAFF) -> Block:
    return Block("table", text, path, 15)


def _one_column(*rows: str, path=STAFF) -> Block:
    """A one-column <TABLE>; the parser makes its first row the header row."""
    md = [f"| {rows[0]} |", "| --- |", *(f"| {r} |" for r in rows[1:])]
    return _table("\n".join(md), path)


# --- Case 1: a notes-only table of several rows (SK하이닉스, cmp-007) ---


def test_notes_only_table_of_several_rows_goes_under_the_table_before_it():
    notes = _one_column(NOTE_1, NOTE_2, NOTE_3)
    blocks = [_text("마. 직원 등 현황"), _table(STAFF_TABLE), notes, _text("(나) 육아지원제도")]
    chunks = chunk_report(_report(*blocks), FILING)
    assert [c.kind for c in chunks] == ["table", "text"]
    last_row = "| 합 계 | 합 계 | 34,549 | 6,148,031 | 185 |"
    assert chunks[0].text.endswith(f"{last_row}\n\n{NOTE_1}\n{NOTE_2}\n{NOTE_3}")


def test_notes_table_with_an_empty_first_row_goes_under_the_table_before_it():
    """Samsung's layout: an empty header row, then one note per row."""
    chunks = chunk_report(_report(_table(STAFF_TABLE), _one_column("", NOTE_1, NOTE_2)), FILING)
    assert len(chunks) == 1
    assert chunks[0].text.endswith(f"\n\n{NOTE_1}\n{NOTE_2}")


def test_table_with_a_row_that_is_not_a_note_is_data():
    data = _one_column("※ 기준일 현재", "반도체 23,037명")
    chunks = chunk_report(_report(_table(STAFF_TABLE), data), FILING)
    assert len(chunks) == 2


# --- Case 2: a bracketed title, then a title line, then its table (휴젤, num-010) ---


def test_bracketed_title_caption_reaches_its_table_past_a_title_line():
    blocks = [
        _table(DIRECTORS_TABLE, PAY),
        _text("다. 임직원의 개인별 보수현황", PAY),
        _one_column("<보수지급금액 5억원 이상 중 상위 5명의 개인별 보수현황>", path=PAY),
        _text("1) 개인별 보수지급금액", PAY),
        _table(TOP5_TABLE, PAY),
    ]
    chunks = chunk_report(_report(*blocks), FILING)
    assert [c.kind for c in chunks] == ["table", "table"]
    assert chunks[1].text.startswith(
        "다. 임직원의 개인별 보수현황\n\n<보수지급금액 5억원 이상 중 상위 5명의 개인별 보수현황>\n\n"
        "1) 개인별 보수지급금액\n\n(단위 : 백만원)\n\n| 이름 |"
    )


# --- Guards: what must not join ---


def test_title_caption_under_a_table_does_not_cross_a_heading_to_the_next_table():
    """JB금융지주: a note-like caption under a table stays with it, not with the table after "라. …"."""
    note = "주1)주2) 최근 5사업연도 기준"
    heading = _text("라. 그 밖에 경영활동과 관련된 중요한 사항")
    blocks = [_table(STAFF_TABLE), _one_column(note), heading, _table(TOP5_TABLE)]
    chunks = chunk_report(_report(*blocks), FILING)
    assert chunks[0].text.endswith(f"\n\n{note}")
    assert note not in chunks[1].text


def test_prose_caption_does_not_cross_a_numbered_heading_to_the_next_table():
    prose = "경영진이 내린 중요한 판단은 연차재무제표와 동일합니다."
    blocks = [_text("3. 중요한 판단과 추정"), _one_column(prose), _text("4. 영업부문"), _table(TOP5_TABLE)]
    chunks = chunk_report(_report(*blocks), FILING)
    assert prose not in chunks[-1].text


def test_notes_table_over_the_size_cap_stays_a_table():
    long_note = "※ " + "가" * 800
    notes = _one_column(long_note, long_note)
    chunks = chunk_report(_report(_table(STAFF_TABLE), notes), FILING)
    assert len(chunks) == 2


def test_notes_table_with_a_caption_line_stays_a_table():
    notes = _table("(단위 : 명)\n\n| ※ 기준일 현재 |\n| --- |\n| ※ 본사 기준 |")
    chunks = chunk_report(_report(_table(STAFF_TABLE), notes), FILING)
    assert len(chunks) == 2


def test_notes_table_with_two_texts_in_a_row_stays_a_table():
    notes = _table("| ※ 기준일 현재 | ※ 본사 기준 |\n| --- | --- |\n| ※ 연결 기준 | ※ 별도 기준 |")
    chunks = chunk_report(_report(_table(STAFF_TABLE), notes), FILING)
    assert len(chunks) == 2


def test_notes_table_merged_cells_count_once():
    notes = _table("| ※ 기준일 현재 | ※ 기준일 현재 |\n| --- | --- |\n| ※ 본사 기준 | ※ 본사 기준 |")
    chunks = chunk_report(_report(_table(STAFF_TABLE), notes), FILING)
    assert len(chunks) == 1
    assert chunks[0].text.endswith("\n\n※ 기준일 현재\n※ 본사 기준")


def test_bracketed_title_with_a_table_right_before_it_reaches_its_own_table():
    """Cycle 2 of the review: before, it became a note on the table before it (85 such pay captions)."""
    caption = _one_column("<상위 5명의 개인별 보수현황>", path=PAY)
    blocks = [
        _table(DIRECTORS_TABLE, PAY),
        caption,
        _text("1) 개인별 보수지급금액", PAY),
        _table(TOP5_TABLE, PAY),
    ]
    chunks = chunk_report(_report(*blocks), FILING)
    assert "<상위 5명의 개인별 보수현황>" not in chunks[0].text
    assert chunks[1].text.startswith(
        "<상위 5명의 개인별 보수현황>\n\n1) 개인별 보수지급금액\n\n(단위 : 백만원)"
    )


def test_sign_convention_caption_stays_a_note_on_the_table_before():
    blocks = [
        _table(DIRECTORS_TABLE, PAY),
        _one_column("[( )는 음(-)의 수치임]", path=PAY),
        _text("라. 그룹 자금조달 현황", PAY),
        _table(TOP5_TABLE, PAY),
    ]
    chunks = chunk_report(_report(*blocks), FILING)
    assert chunks[0].text.endswith("\n\n[( )는 음(-)의 수치임]")


def test_several_notes_ending_in_an_intro_still_go_to_the_table_before():
    intro = "※ 산정 내역은 다음과 같습니다."
    blocks = [_table(STAFF_TABLE), _one_column(NOTE_1, intro), _table(TOP5_TABLE)]
    chunks = chunk_report(_report(*blocks), FILING)
    assert chunks[0].text.endswith(f"\n\n{NOTE_1}\n{intro}")


def test_a_spaced_none_line_or_a_numbered_note_does_not_ride_above_a_caption():
    for line in ["(3) 채무인수 약정 현황 - 해당 사항 없음", "주1) K-IFRS 개별기준 실적임"]:
        table = chunk_report(_report(*_pay_blocks("나. 기타", line)), FILING)[-1]
        assert table.text.startswith(CAPTION), line


def test_a_line_ending_a_sentence_in_im_inside_is_not_a_heading():
    blocks = _pay_blocks("다. 임직원의 개인별 보수현황", between="개별기준 실적임.주2) 개인별 보수지급금액")
    assert CAPTION not in chunk_report(_report(*blocks), FILING)[-1].text


def test_bracketed_title_reaches_its_table_past_a_viewer_link():
    blocks = _pay_blocks("다. 임직원의 개인별 보수현황")
    blocks.insert(3, _one_column("☞ 본문 위치로 이동", path=PAY))
    assert chunk_report(_report(*blocks), FILING)[-1].text.startswith(
        "다. 임직원의 개인별 보수현황\n\n" + CAPTION
    )


def test_lines_above_a_caption_right_before_its_table_follow_the_old_title_rule():
    """Cycle 3: the heading-only rule covers moved titles only; amended filings keep "주1) 정정전"."""
    blocks = [
        _text("주1) 정정전", PAY),
        _one_column("【자기주식 취득금액 한도】", path=PAY),
        _table(TOP5_TABLE, PAY),
    ]
    table = chunk_report(_report(*blocks), FILING)[-1]
    assert table.text.startswith("주1) 정정전\n\n【자기주식 취득금액 한도】")


def test_short_marked_headings_ride_above_a_moved_title():
    for line in ["- 평가보상위원회", "(*) 2023년 12월 31일 기준", "주2) 정정후"]:
        table = chunk_report(_report(*_pay_blocks(line)), FILING)[-1]
        assert table.text.startswith(f"{line}\n\n{CAPTION}"), line


def test_bracketed_title_does_not_jump_a_finished_sentence():
    blocks = [
        _text("다. 임직원의 개인별 보수현황", PAY),
        _one_column("<상위 5명의 개인별 보수현황>", path=PAY),
        _text("해당사항 없습니다.", PAY),
        _table(TOP5_TABLE, PAY),
    ]
    chunks = chunk_report(_report(*blocks), FILING)
    assert "<상위 5명의 개인별 보수현황>" not in chunks[-1].text


def test_bracketed_note_does_not_jump_to_the_next_table():
    blocks = [
        _text("가. 손익", PAY),
        _one_column("[△는 부(-)의 값임]", path=PAY),
        _text("1) 당기", PAY),
        _table(TOP5_TABLE, PAY),
    ]
    chunks = chunk_report(_report(*blocks), FILING)
    assert "[△는 부(-)의 값임]" not in chunks[-1].text


def test_bracketed_title_does_not_cross_into_another_section():
    blocks = [
        _one_column("<상위 5명의 개인별 보수현황>", path=PAY),
        _text("1) 개인별 보수지급금액", PAY),
        _table(TOP5_TABLE, STAFF),
    ]
    chunks = chunk_report(_report(*blocks), FILING)
    assert "<상위 5명의 개인별 보수현황>" not in chunks[-1].text


# --- Review findings (task 6b.0 doubt review) ---

CAPTION = "<보수지급금액 5억원 이상 중 상위 5명의 개인별 보수현황>"


def _pay_blocks(*above: str, between: str = "1) 개인별 보수지급금액") -> list[Block]:
    return [
        *(_text(t, PAY) for t in above),
        _one_column(CAPTION, path=PAY),
        _text(between, PAY),
        _table(TOP5_TABLE, PAY),
    ]


def test_a_none_line_above_the_caption_stays_with_its_own_item():
    blocks = _pay_blocks("나. 전환사채 등 발행현황", "- 해당사항 없음")
    table = chunk_report(_report(*blocks), FILING)[-1]
    assert table.text.startswith(f"{CAPTION}\n\n1) 개인별 보수지급금액")


def test_a_note_line_above_the_caption_stays_with_its_own_item():
    blocks = _pay_blocks(
        "다. 임직원의 개인별 보수현황", "*** [(기말주가 - 기초주가) + 주당배당금] / 기초주가 x 100"
    )
    table = chunk_report(_report(*blocks), FILING)[-1]
    assert table.text.startswith(CAPTION)


def test_bracketed_title_does_not_jump_a_note_line():
    blocks = _pay_blocks(
        "다. 임직원의 개인별 보수현황",
        between="※ 연결 기준이며, 개별 기준은 연결 기준과 동일(1) 채무증권 발행실적",
    )
    table = chunk_report(_report(*blocks), FILING)[-1]
    assert CAPTION not in table.text


def test_bracketed_title_does_not_jump_a_line_holding_a_finished_sentence():
    blocks = _pay_blocks("다. 임직원의 개인별 보수현황", between="발행실적이 없습니다.나. 채무증권 현황")
    table = chunk_report(_report(*blocks), FILING)[-1]
    assert CAPTION not in table.text


def test_bracketed_title_does_not_land_on_a_one_column_table():
    """KB금융: "<이사ㆍ감사 전체의 보수현황>" past "가. 임원의 보수 규정" onto the regulation text."""
    rules = _one_column(
        "제2조 (적용대상) 이 규정은 이사에게 적용한다", "제3조 (보수) 보수는 주주총회에서 정한다", path=PAY
    )
    blocks = [
        _one_column("<이사ㆍ감사 전체의 보수현황>", path=PAY),
        _text("가. 임원의 보수 규정", PAY),
        rules,
    ]
    chunks = chunk_report(_report(*blocks), FILING)
    assert not chunks[-1].text.startswith("<이사ㆍ감사 전체의 보수현황>")


def test_text_with_brackets_at_both_ends_but_two_pairs_is_not_bracketed():
    blocks = [
        _one_column("[연결] 보수현황 [별도]", path=PAY),
        _text("1) 개인별 보수지급금액", PAY),
        _table(TOP5_TABLE, PAY),
    ]
    table = chunk_report(_report(*blocks), FILING)[-1]
    assert "[연결] 보수현황 [별도]" not in table.text


def test_a_long_single_note_cell_stays_a_table():
    """A cell over CAPTION_MAX_CHARS is often a note glued to body text."""
    glued = "(*) 자기주식은 소각 예정입니다.(2) 자기주식처분이익 " + "가" * 300
    chunks = chunk_report(_report(_table(STAFF_TABLE), _one_column("", glued)), FILING)
    assert len(chunks) == 2


def test_short_notes_table_with_no_table_before_falls_back_to_the_next_table():
    blocks = [_text("마. 직원 등 현황"), _one_column(NOTE_1, NOTE_2), _table(STAFF_TABLE)]
    chunks = chunk_report(_report(*blocks), FILING)
    assert len(chunks) == 1
    assert f"{NOTE_1}\n\n{NOTE_2}" not in chunks[0].text  # one note per line, carried as one title
    assert f"{NOTE_1}\n{NOTE_2}\n\n" in chunks[0].text


def test_long_notes_table_with_no_table_before_does_not_become_a_title():
    notes = [f"※ {n}번 주석 " + "가" * 250 for n in range(4)]
    blocks = [_text("마. 직원 등 현황"), _one_column(*notes), _table(STAFF_TABLE)]
    chunks = chunk_report(_report(*blocks), FILING)
    assert notes[0] not in chunks[-1].text


def test_old_title_rule_is_unchanged_above_a_caption_joined_directly():
    """The direct path keeps ADR 0032's behaviour, whatever the line above says (narrowed after cycle 3)."""
    line = "- 상기 처분방법은 교부 당일 자기주식 계좌에서 직접 대체되는 방식임"
    blocks = [
        _text(line, PAY),
        _one_column("【자기주식 처분 결정 전 자기주식 보유현황】", path=PAY),
        _table(TOP5_TABLE, PAY),
    ]
    assert chunk_report(_report(*blocks), FILING)[-1].text.startswith(f"{line}\n\n【")
