"""Figure map (task 6a.5, ADR 0049): a statement figure → the statement table chunk that shows it."""

from __future__ import annotations

import pytest

from backend.agent.figure_map import (
    StatementFigure,
    TableChunk,
    labels_agree,
    map_figure,
    parse_table,
    shown_values,
)

BS_HEADER = (
    "2-1. 연결 재무상태표\n\n"
    "연결 재무상태표 제 65 기 2025.12.31 현재 제 64 기 2024.12.31 현재 (단위 : 원)\n\n"
    "|  | 제 65 기 | 제 64 기 |\n| --- | --- | --- |\n"
)
BS = BS_HEADER + (
    "| 자산 |  |  |\n"
    "| 유동자산 | 872,933,619,483 | 676,663,603,748 |\n"
    "| 현금및현금성자산 (주3,26) | 332,840,576,772 | 334,820,783,660 |\n"
)
BS_TOTALS = BS_HEADER + (
    "| 자산총계 | 2,196,495,586,892 | 1,594,782,196,967 |\n"
    "| 자본과부채총계 | 2,196,495,586,892 | 1,594,782,196,967 |\n"
)
IS_HALF = (
    "2-2. 연결 포괄손익계산서\n\n"
    "연결 포괄손익계산서 제 51 기 반기 2026.01.01 부터 2026.06.30 까지 (단위 : 백만원)\n\n"
    "|  | 제 51 기 반기 | 제 51 기 반기 | 제 50 기 반기 | 제 50 기 반기 |\n"
    "| --- | --- | --- | --- | --- |\n"
    "|  | 3개월 | 누적 | 3개월 | 누적 |\n"
    "| 매출액 | 2,353,743 | 4,533,071 | 2,178,558 | 4,240,349 |\n"
    "| 매출원가 | (2,194,948) | (4,236,893) | (2,037,040) | (3,974,281) |\n"
    "| 영업이익 | 950 | 101,952 | 56,331 | 104,879 |\n"
)
STMT = ("III. 재무에 관한 사항", "2. 연결재무제표")
SEPARATE = ("III. 재무에 관한 사항", "4. 재무제표")
NOTES = ("III. 재무에 관한 사항", "3. 연결재무제표 주석")


def chunk(index, content, section=STMT, unit="원", basis="연결"):
    return TableChunk(chunk_index=index, section_path=section, unit=unit, basis=basis, content=content)


def fig(account, amount, statement="BS", kind="balance", basis="연결", line_no=0, rcept_no="r1"):
    return StatementFigure(
        rcept_no=rcept_no,
        basis=basis,
        statement=statement,
        account_name=account,
        amount=amount,
        kind=kind,
        line_no=line_no,
    )


# ---------- parsing ----------


def test_parse_table_reads_columns_sub_labels_and_rows():
    t = parse_table(IS_HALF)
    assert t.title == "2-2. 연결 포괄손익계산서"
    assert [c.period for c in t.columns] == ["제 51 기 반기"] * 2 + ["제 50 기 반기"] * 2
    assert [c.sub for c in t.columns] == ["3개월", "누적", "3개월", "누적"]
    assert t.rows[1].label == "매출원가"
    assert t.rows[1].values[0] == -2194948


def test_parse_table_current_columns_are_those_sharing_the_first_period_label():
    assert parse_table(IS_HALF).current == [0, 1]
    assert parse_table(BS).current == [0]


def test_shown_values_round_half_up_and_truncate_at_the_table_unit():
    assert shown_values(4_533_071_400_000, "백만원") == {4_533_071}
    assert shown_values(4_533_071_500_000, "백만원") == {4_533_072, 4_533_071}
    assert shown_values(-1_500_000, "백만원") == {2, 1}  # sign ignored
    assert shown_values(123, "원") == {123}


def test_shown_values_without_a_unit_tries_the_won():
    assert shown_values(123, None) == {123}


# ---------- labels ----------


@pytest.mark.parametrize(
    ("row", "account"),
    [
        ("현금및현금성자산 (주3,26)", "현금및현금성자산"),
        ("Ⅰ. 매출액", "매출액"),
        ("매 출 액", "매출액"),
        ("영업이익(손실)", "영업이익"),
        ("당기순이익(손실)", "당기순이익"),
        ("분기순이익(손실)", "연결당기순이익(손실)"),
        ("당기순손익", "당기순이익(손실)"),
    ],
)
def test_labels_agree_on_the_same_account_written_differently(row, account):
    assert labels_agree(row, account)


@pytest.mark.parametrize(
    ("row", "account"),
    [
        ("자본과부채총계", "자산총계"),
        ("매출원가", "매출액"),
        ("기타유동자산", "유동자산"),
        ("기타비유동금융자산", "기타유동금융자산"),
        ("유형자산의 처분", "무형자산의 처분"),
        ("단기대여금의 감소", "장기대여금의 감소"),
        ("기타투자활동으로 인한 현금유출액", "기타투자활동으로 인한 현금유입액"),
        ("신용손실충당금전입액", "신용손실충당금 (전)환입액"),
    ],
)
def test_labels_disagree_on_different_accounts(row, account):
    assert not labels_agree(row, account)


# ---------- mapping ----------


def test_maps_a_balance_to_its_row_in_the_current_column():
    cite = map_figure(fig("현금및현금성자산", 332_840_576_772), [chunk(105, BS)])
    assert cite.mapped
    assert (cite.rcept_no, cite.chunk_index, cite.row_label) == ("r1", 105, "현금및현금성자산 (주3,26)")
    assert cite.section_path == STMT


def test_a_value_only_in_the_prior_year_column_does_not_map():
    cite = map_figure(fig("현금및현금성자산", 334_820_783_660), [chunk(105, BS)])
    assert not cite.mapped


def test_labels_pick_one_row_when_two_rows_show_the_value():
    cite = map_figure(fig("자산총계", 2_196_495_586_892), [chunk(106, BS_TOTALS)])
    assert (cite.chunk_index, cite.row_label) == (106, "자산총계")


def test_two_rows_with_the_value_and_no_label_agreement_fall_back():
    cite = map_figure(fig("자산", 2_196_495_586_892), [chunk(106, BS_TOTALS)])
    assert not cite.mapped


def test_three_month_and_year_to_date_take_their_own_columns():
    chunks = [chunk(97, IS_HALF, unit="백만원")]
    q = map_figure(fig("매출액", 2_353_743_000_000, "IS", "three_month"), chunks)
    ytd = map_figure(fig("매출액", 4_533_071_000_000, "IS", "ytd"), chunks)
    wrong = map_figure(fig("매출액", 4_533_071_000_000, "IS", "three_month"), chunks)
    assert q.mapped and ytd.mapped
    assert not wrong.mapped


def test_a_cost_shown_in_parentheses_maps_by_its_size():
    cite = map_figure(fig("매출원가", 4_236_893_000_000, "IS", "ytd"), [chunk(97, IS_HALF, unit="백만원")])
    assert cite.row_label == "매출원가"


def test_a_lone_large_value_with_another_rows_label_falls_back():
    cite = map_figure(fig("매출총이익", 4_533_071_000_000, "CIS", "ytd"), [chunk(97, IS_HALF, unit="백만원")])
    assert not cite.mapped


def test_a_small_value_needs_label_agreement_even_when_unique():
    chunks = [chunk(97, IS_HALF, unit="백만원")]
    agree = map_figure(fig("영업이익", 950_000_000, "IS", "three_month"), chunks)
    other = map_figure(fig("기타수익", 950_000_000, "IS", "three_month"), chunks)
    assert agree.mapped
    assert not other.mapped


def test_only_the_figures_own_statement_section_and_basis_count():
    notes = chunk(300, BS, section=NOTES)
    separate = chunk(400, BS, section=SEPARATE, basis="별도")
    assert not map_figure(fig("유동자산", 872_933_619_483), [notes, separate]).mapped
    assert map_figure(fig("유동자산", 872_933_619_483, basis="별도"), [separate]).chunk_index == 400


def test_the_table_title_must_fit_the_statement():
    cite = map_figure(fig("유동자산", 872_933_619_483, "CF", "ytd"), [chunk(105, BS)])
    assert not cite.mapped


def test_income_lines_map_to_either_income_statement_table():
    title = IS_HALF.replace("연결 포괄손익계산서", "연결 손익계산서")
    assert map_figure(fig("매출액", 4_533_071_000_000, "CIS", "ytd"), [chunk(9, title, unit="백만원")]).mapped


def test_each_income_figure_prefers_its_own_statement_table():
    separate = chunk(90, IS_HALF.replace("연결 포괄손익계산서", "연결 손익계산서"), unit="백만원")
    comprehensive = chunk(91, IS_HALF, unit="백만원")
    both = [separate, comprehensive]
    assert map_figure(fig("매출액", 4_533_071_000_000, "CIS", "ytd"), both).chunk_index == 91
    assert map_figure(fig("매출액", 4_533_071_000_000, "IS", "ytd"), both).chunk_index == 90


def test_two_agreeing_rows_in_the_same_statement_fall_back():
    cite = map_figure(fig("유동자산", 872_933_619_483), [chunk(110, BS), chunk(105, BS)])
    assert not cite.mapped


def test_twin_rows_with_the_same_label_are_told_apart_by_the_value():
    twins = BS.replace("| 현금및현금성자산 (주3,26)", "| 유동자산 | 5 | 6 |\n| 현금및현금성자산 (주3,26)")
    cite = map_figure(fig("유동자산", 872_933_619_483), [chunk(105, twins)])
    assert (cite.chunk_index, cite.row_index) == (105, 1)


def test_a_title_naming_no_statement_is_not_a_candidate():
    untitled = chunk(105, BS.replace("2-1. 연결 재무상태표", "(단위 : 원)"))
    assert not map_figure(fig("유동자산", 872_933_619_483), [untitled]).mapped


def test_a_spaced_out_title_still_names_its_statement():
    spaced = chunk(105, BS.replace("2-1. 연결 재무상태표", "연 결 재 무 상 태 표"))
    assert map_figure(fig("유동자산", 872_933_619_483), [spaced]).mapped


def test_the_retained_earnings_statement_is_never_a_candidate():
    retained = chunk(349, IS_HALF.replace("2-2. 연결 포괄손익계산서", "이 익 잉 여 금 처 분 계 산 서"))
    assert not map_figure(fig("매출액", 4_533_071_000_000, "CIS", "ytd"), [retained]).mapped


def test_the_citation_names_the_cell_row_and_column():
    chunks = [chunk(97, IS_HALF, unit="백만원")]
    q = map_figure(fig("매출액", 2_353_743_000_000, "IS", "three_month"), chunks)
    ytd = map_figure(fig("매출액", 4_533_071_000_000, "IS", "ytd"), chunks)
    assert (q.row_index, q.column_index, q.column_label) == (0, 0, "제 51 기 반기 3개월")
    assert (ytd.row_index, ytd.column_index, ytd.column_label) == (0, 1, "제 51 기 반기 누적")


def test_a_statement_of_changes_in_equity_figure_falls_back():
    sce = chunk(98, BS.replace("재무상태표", "자본변동표"))
    cite = map_figure(fig("유동자산", 872_933_619_483, "SCE", "ytd"), [sce])
    assert not cite.mapped


def test_the_fallback_names_the_statement_section_and_is_marked_as_dart_data():
    cite = map_figure(fig("유동자산", 1), [chunk(105, BS)])
    assert not cite.mapped
    assert cite.chunk_index is None and cite.row_label is None
    assert cite.section_path == STMT
    assert cite.source == "dart_structured_data"


def test_the_fallback_section_without_any_chunk_uses_the_standard_title():
    assert map_figure(fig("유동자산", 1, basis="별도"), []).section_path == (
        "III. 재무에 관한 사항",
        "4. 재무제표",
    )


def test_a_mapped_figure_carries_its_own_cell_id_and_its_chunks_id():
    cite = map_figure(fig("유동자산", 872_933_619_483), [chunk(105, BS)])
    assert cite.source == "chunk"
    assert cite.source_id == "r1#105:r1c0"
    assert cite.chunk_source_id == "r1#105"


def test_two_figures_in_one_chunk_get_two_ids():
    chunks = [chunk(97, IS_HALF, unit="백만원")]
    q = map_figure(fig("매출액", 2_353_743_000_000, "IS", "three_month", line_no=3), chunks)
    ytd = map_figure(fig("매출액", 4_533_071_000_000, "IS", "ytd", line_no=3), chunks)
    assert q.source_id != ytd.source_id
    assert q.chunk_source_id == ytd.chunk_source_id == "r1#97"


def test_a_fallback_figure_is_cited_by_its_financials_line():
    cite = map_figure(fig("유동자산", 1, line_no=12), [chunk(105, BS)])
    assert cite.source_id == "r1#fin12:balance"
    assert cite.chunk_source_id is None


def test_the_citation_carries_the_number_as_printed_and_its_unit():
    cite = map_figure(fig("매출액", 4_533_071_400_000, "IS", "ytd"), [chunk(97, IS_HALF, unit="백만원")])
    assert (cite.shown_value, cite.unit) == (4_533_071, "백만원")


def test_a_fallback_says_why():
    two = [chunk(110, BS), chunk(105, BS)]
    assert map_figure(fig("유동자산", 1, "SCE", "ytd"), two).reason == "equity_statement"
    assert map_figure(fig("유동자산", 1), two).reason == "no_match"
    assert map_figure(fig("유동자산", 872_933_619_483), two).reason == "no_clear_winner"
    assert map_figure(fig("유동자산", 872_933_619_483), two[1:]).reason is None


def test_figures_of_several_filings_map_each_against_its_own_filing():
    from backend.agent.figure_map import map_figures

    chunks = {"r1": [chunk(105, BS)], "r2": [chunk(7, BS)]}
    loaded = []

    def load(conn, rcept_no):
        loaded.append(rcept_no)
        return chunks[rcept_no]

    figures = [
        fig("유동자산", 872_933_619_483, rcept_no="r2"),
        fig("유동자산", 872_933_619_483),
        fig("현금및현금성자산", 332_840_576_772, rcept_no="r2"),
    ]
    cites = map_figures(None, figures, load=load)
    assert [c.source_id for c in cites] == ["r2#7:r1c0", "r1#105:r1c0", "r2#7:r2c0"]
    assert sorted(loaded) == ["r1", "r2"]  # each filing read once


def test_mapping_a_figure_against_another_filings_chunks_is_refused():
    from backend.agent.figure_map import map_filing

    with pytest.raises(ValueError, match="r2"):
        map_filing(None, "r1", [fig("유동자산", 1, rcept_no="r2")])


def test_an_annual_income_statement_figure_maps_to_the_current_year_column():
    annual = (
        "2-2. 연결 손익계산서\n\n연결 손익계산서 제 57 기 (단위 : 백만원)\n\n"
        "|  | 제 57 기 | 제 56 기 |\n| --- | --- | --- |\n"
        "| 매출액 | 300,870,903 | 258,935,494 |\n"
    )
    chunks = [chunk(9, annual, unit="백만원")]
    assert map_figure(fig("매출액", 300_870_903_000_000, "IS", "ytd"), chunks).column_label == "제 57 기"
    assert not map_figure(fig("매출액", 258_935_494_000_000, "IS", "ytd"), chunks).mapped


def test_an_ordinal_is_only_a_listed_ordinal_syllable():
    from backend.agent.figure_map import normal_label

    assert normal_label("마. 매출액") == "매출액"
    assert normal_label("매.각예정자산") == "매각예정자산"


def test_a_chunk_with_no_table_is_ignored():
    assert not map_figure(fig("유동자산", 872_933_619_483), [chunk(1, "2-1. 연결 재무상태표\n\n본문")]).mapped


# ---------- against the local database ----------


@pytest.mark.integration
def test_statement_figures_of_one_filing_map_through_the_database():
    from backend.agent.figure_map import figures_for_filing, map_figures
    from backend.ingest import store

    with store.connect() as conn:
        rcept = conn.execute(
            "select rcept_no from public.financials where period = 'FY' order by rcept_no desc limit 1"
        ).fetchone()[0]
        figures = figures_for_filing(conn, rcept)
        cites = map_figures(conn, figures)
    assert figures and len(cites) == len(figures)
    flows = [c for f, c in zip(figures, cites, strict=True) if f.statement != "SCE"]
    mapped = [c for c in flows if c.mapped]
    assert len(mapped) / len(flows) > 0.95
    for c in mapped[:20]:
        assert c.rcept_no == rcept and c.chunk_index is not None and c.section_path[1].endswith("재무제표")
    assert len({c.source_id for c in cites}) == len(cites)  # every figure its own id


def test_a_per_share_figure_prints_in_won_inside_a_million_won_table():
    eps = IS_HALF.replace(
        "| 영업이익 | 950 |",
        "| 기본주당이익 (단위 : 원) | 2,382 | 4,410 | 1,000 | 2,000 |\n| 영업이익 | 950 |",
    )
    cite = map_figure(fig("기본주당이익", 2382, "IS", "three_month"), [chunk(97, eps, unit="백만원")])
    assert cite.row_label == "기본주당이익 (단위 : 원)"


def test_a_mixed_roman_ordinal_is_dropped_from_labels():
    assert labels_agree("XⅢ.기타자산 (주5,6)", "기타자산")


# ---------- the measurement (evals/figure_map.py) ----------


def test_backing_finds_the_financials_amount_a_gold_figure_states():
    from evals.figure_map import backing
    from evals.testset import Figure

    rows = [fig("매출원가", 2_194_948_000_000, "IS", "ytd"), fig("매출액", 4_533_071_400_000, "IS", "ytd")]
    assert backing(Figure("매출액", 4_533_071, "백만원"), rows).account_name == "매출액"
    assert backing(Figure("매출액 비중", 12.5, "%"), rows) is None
    assert backing(Figure("영업이익", 1, "백만원"), rows) is None


def test_backing_allows_darts_thousand_rounding_and_prefers_rows_outside_the_equity_statement():
    from evals.figure_map import backing
    from evals.testset import Figure

    sce = fig("당기순이익", 1_491_764_026_000, "SCE", "ytd")
    cis = fig("수익(매출액)", 1_491_764_026_000, "CIS", "ytd")
    assert backing(Figure("매출액", 1_491_764_026_082, "원"), [sce, cis]).statement == "CIS"


def test_a_small_backed_value_needs_some_label_overlap():
    from evals.figure_map import backing
    from evals.testset import Figure

    rows = [fig("기타수익", 950_000_000, "IS", "ytd")]
    assert backing(Figure("영업이익", 950, "백만원"), rows) is None
    assert backing(Figure("기타수익", 950, "백만원"), rows) is not None


def test_wrong_amounts_pick_another_accounts_amount_the_other_column_and_last_year():
    from evals.figure_map import _wrong_amounts

    sales = fig("매출액", 4_533_071_000_000, "IS", "ytd")
    cost = fig("매출원가", 4_236_893_000_000, "IS", "ytd")
    by_account = {("연결", "IS", "매출액", "three_month"): 2_353_743_000_000}
    prior = {("연결", "IS", "매출액", "ytd"): 4_240_349_000_000}
    out = _wrong_amounts(sales, [chunk(97, IS_HALF, unit="백만원")], [sales, cost], by_account, prior)
    assert out == {
        "nudge": 4_533_074_000_000,
        "rotate": 4_236_893_000_000,
        "swap": 2_353_743_000_000,
        "prior": 4_240_349_000_000,
    }
    for name in ("rotate", "swap", "prior"):
        assert not map_figure(replace_amount(sales, out[name]), [chunk(97, IS_HALF, unit="백만원")]).mapped


def replace_amount(f, amount):
    from dataclasses import replace

    return replace(f, amount=amount)


def test_wilson4_keeps_four_decimals_and_handles_no_data():
    from evals.figure_map import wilson4

    assert wilson4(0, 0) is None
    low, high = wilson4(25115, 25204)
    assert (low, high) == (0.9957, 0.9971)
