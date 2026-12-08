"""Lean figure tools (task L.2): `get_financials` takes everyday account words and returns cited figures
(id, period, kind, basis); `calculate_metric` runs a named metric from the formula library, or a
restricted expression, on inputs fetched for one period, kind and basis, in Decimal math, and returns
the result, its formula and each input with its id. Real `financials.get_financials` and `calculate`
underneath; only the rows and the cell map are fakes."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from backend.agent.calculate import Operand
from backend.agent.figure_map import FigureCitation
from backend.agent.financials import FinancialRow
from backend.agent.sections import Filing
from backend.lean.check import check
from backend.lean.figures import METRICS, ExpressionError, evaluate, flow_kind, parse, resolve_metric
from backend.lean.tools import Source, Toolbox
from backend.search.keyword import SearchFilters

SAMSUNG = "00126380"
KB = "00688996"
T = 10**12  # 조원


def row(
    label,
    statement,
    account_id,
    name,
    *,
    ytd=None,
    three=None,
    balance=None,
    line=1,
    basis="연결",
    corp=SAMSUNG,
):
    return FinancialRow(
        f"r{corp}{label}",
        corp,
        int(label[:4]),
        label[4:],
        basis,
        statement,
        line,
        account_id,
        name,
        three,
        ytd,
        balance,
    )


ROWS = [
    row("2024FY", "IS", "ifrs-full_Revenue", "매출액", ytd=250 * T, line=1),
    row("2024FY", "IS", "dart_OperatingIncomeLoss", "영업이익", ytd=-5 * T, line=2),
    row("2025FY", "IS", "ifrs-full_Revenue", "매출액", ytd=300 * T, line=1),
    row("2025FY", "IS", "dart_OperatingIncomeLoss", "영업이익", ytd=33 * T, line=2),
    row("2025FY", "IS", "ifrs-full_GrossProfit", "매출총이익", ytd=120 * T, line=3),
    row("2025FY", "BS", "ifrs-full_Liabilities", "부채총계", balance=100 * T, line=30),
    row("2025FY", "BS", "ifrs-full_Equity", "자본총계", balance=400 * T, line=31),
    row("2025FY", "BS", "ifrs-full_Assets", "자산총계", balance=500 * T, line=32),
    row("2025FY", "BS", "ifrs-full_Liabilities", "부채총계", balance=90 * T, line=40, basis="별도"),
    row("2025FY", "BS", "ifrs-full_Equity", "자본총계", balance=300 * T, line=41, basis="별도"),
    row("2025Q3", "IS", "ifrs-full_Revenue", "매출액", three=80 * T, ytd=230 * T, line=1),
    row("2025Q3", "IS", "dart_OperatingIncomeLoss", "영업이익", three=9 * T, ytd=24 * T, line=2),
    row("2024Q3", "IS", "ifrs-full_Revenue", "매출액", three=64 * T, ytd=190 * T, line=1),
    row("2024FY", "BS", "ifrs-full_Equity", "자본총계", balance=360 * T, line=31),
    row("2025FY", "BS", "ifrs-full_Equity", "자본총계", balance=-1 * T, line=31, corp=KB),
    row("2025FY", "BS", "ifrs-full_Liabilities", "부채총계", balance=50 * T, line=30, corp=KB),
    row("2025FY", "CIS", "ifrs-full_InterestRevenueExpense", "순이자손익", ytd=12 * T, line=1, corp=KB),
    row(
        "2025FY", "CIS", "ifrs-full_ProfitLossFromOperatingActivities", "영업이익", ytd=7 * T, line=2, corp=KB
    ),
]


def load(conn, corp_codes, years):
    return [r for r in ROWS if r.corp_code in corp_codes and r.fiscal_year in years]


def cite(conn, figures):
    """Every figure mapped to a made-up cell with its own id: `rcept#7:rLINEc0`, c1 for a quarter alone."""
    return [
        FigureCitation(
            f.rcept_no,
            ("III. 재무에 관한 사항",),
            f.line_no,
            f.kind,
            7,
            row_index=f.line_no,
            column_index=int(f.kind == "three_month"),
        )
        for f in figures
    ]


class Db:
    @contextmanager
    def connection(self):
        yield object()


class Browse:
    """Regular reports, with a correction of an old one and an event filing filed after the latest."""

    def filings(self, conn, corp_code, rcept_nos=()):
        on_file = [
            Filing("e1", corp_code, "증자", "주요사항보고서", date(2026, 12, 2), None, None, "증자"),
            Filing("c24", corp_code, "정정", "사업보고서", date(2026, 12, 1), 2024, "FY", None),
            Filing("q3", corp_code, "분기보고서", "분기보고서", date(2026, 11, 14), 2026, "Q3", None),
            Filing("fy", corp_code, "사업보고서", "사업보고서", date(2026, 3, 10), 2025, "FY", None),
        ]
        return [f for f in on_file if not rcept_nos or f.rcept_no in rcept_nos]


def toolbox(**kw) -> Toolbox:
    return Toolbox(db=Db(), search=None, reranker=None, browse=Browse(), load_rows=load, cite=cite, **kw)


FY25_REV = f"r{SAMSUNG}2025FY#7:r1c0"
FY25_OP = f"r{SAMSUNG}2025FY#7:r2c0"


# ---- get_financials ------------------------------------------------------------


def test_get_financials_maps_everyday_words_and_returns_id_period_kind_basis():
    tb = toolbox()
    out = tb.get_financials("삼성전자", ["매출", "영업이익"], ["2025FY"])
    assert f"[{FY25_REV}] 2025FY · 매출액 (연결) · 누적 · 300조원" in out
    assert f"[{FY25_OP}] 2025FY · 영업이익 (연결) · 누적 · 33조원" in out
    assert "'매출' → 매출액" in out  # the mapping is shown
    src = tb.registry.get(FY25_REV)
    assert (src.kind, src.period, src.basis, src.company) == ("figure", "2025FY", "연결", "삼성전자")


def test_get_financials_english_and_slang_terms_map_through_the_catalog():
    out = toolbox().get_financials("삼성전자", ["sales", "판관비", "operating profit"], "2025FY")
    assert "'sales' → 매출액" in out and "'operating profit' → 영업이익" in out
    assert "missing: 2025FY 판매비와관리비" in out  # in the catalog, not in this filing: said, not filled


def test_get_financials_quarter_gives_quarter_alone_and_year_to_date():
    out = toolbox().get_financials("삼성전자", "매출액", "2025Q3")
    assert "2025Q3 · 매출액 (연결) · 3개월 · 80조원" in out
    assert "2025Q3 · 매출액 (연결) · 누적 · 230조원" in out


def test_get_financials_names_the_latest_regular_report_on_file():
    assert "latest report on file: 2026Q3" in toolbox().get_financials("삼성전자", "매출액", "2025FY")
    snapshot = toolbox(base=SearchFilters(rcept_nos=("fy", "c24", "e1")))
    assert "latest report on file: 2025FY" in snapshot.get_financials("삼성전자", "매출액", "2025FY")


def test_get_financials_says_outside_the_data_when_every_period_asked_is_older_than_the_latest_report():
    older = toolbox().get_financials("삼성전자", "매출액", ["2025Q3", "2025FY"])
    assert "latest report is 2026Q3" in older.split("</figures>")[1]
    for periods in (["2025FY", "2026Q3"], ["2026Q4"]):
        assert toolbox().get_financials("삼성전자", "매출액", periods).endswith("</figures>")


def test_a_basis_not_stored_points_to_the_reports_own_statement():
    out = toolbox().get_financials("삼성전자", ["매출액", "영업이익"], "2025Q3", basis="별도")
    data, _, note = out.partition("</figures>")
    assert "missing: 2025Q3" in data
    assert (
        'search_filings(query="별도 재무제표 매출액 영업이익", company="삼성전자", year=2025, '
        'report_type="분기보고서")' in note
    )
    assert "search_filings" not in toolbox().get_financials("삼성전자", "매출액", "2025FY")


def test_the_default_basis_is_named_when_it_is_not_stored():
    separate_only = Toolbox(
        db=Db(),
        search=None,
        reranker=None,
        browse=Browse(),
        load_rows=lambda *args: [replace(r, basis="별도") for r in load(*args)],
        cite=cite,
    )
    out = separate_only.get_financials("삼성전자", "매출액", "2025FY")
    assert 'search_filings(query="연결 재무제표 매출액"' in out and "None" not in out


@pytest.mark.parametrize("period", ["2025Q4", "2025H2"])
def test_a_quarter_no_report_covers_alone_points_to_the_report_that_ends_with_it(period):
    out = toolbox().get_financials("KB금융", "영업이익", period, basis="별도")
    assert 'company="KB금융", year=2025, report_type="사업보고서"' in out


def test_get_financials_separate_basis():
    out = toolbox().get_financials("삼성전자", "부채총계", "2025FY", basis="별도")
    assert "부채총계 (별도) · 기말 잔액 · 90조원" in out


def test_get_financials_metric_word_points_to_calculate_metric():
    out = toolbox().get_financials("삼성전자", "영업이익률", "2025FY")
    assert "calculate_metric" in out


def test_get_financials_word_outside_the_catalog_is_matched_by_its_own_name():
    out = toolbox().get_financials("삼성전자", "연구개발비", "2025FY")
    assert "'연구개발비' is not a standard account" in out
    assert "missing: 2025FY 연구개발비" in out


def test_get_financials_bad_input_is_a_message_not_an_exception():
    tb = toolbox()
    assert "not a period label" in tb.get_financials("삼성전자", "매출액", "작년")
    assert "not one of the 30" in tb.get_financials("애플", "매출액", "2025FY")
    assert "basis" in tb.get_financials("삼성전자", "매출액", "2025FY", basis="IFRS")


def test_get_financials_respects_the_snapshot():
    tb = toolbox(base=SearchFilters(rcept_nos=(f"r{SAMSUNG}2024FY",)))
    out = tb.get_financials("삼성전자", "매출액", ["2024FY", "2025FY"])
    assert "2024FY · 매출액" in out and "2025FY · 매출액 (연결)" not in out
    assert "missing: 2025FY" in out


def test_get_financials_derived_quarter_cites_its_inputs_through_a_calc_id():
    rows = [
        row("2025FY", "IS", "ifrs-full_Revenue", "매출액", ytd=300 * T, line=1),
        row("2025Q3", "IS", "ifrs-full_Revenue", "매출액", three=80 * T, ytd=230 * T, line=1),
    ]
    tb = toolbox()
    tb.load_rows = lambda c, cs, ys: rows
    out = tb.get_financials("삼성전자", "매출액", "2025Q4")
    assert "[calc:1] 2025Q4 · 매출액 (연결) · 3개월 · 70조원" in out
    calc = tb.registry.get("calc:1")
    assert calc.kind == "calc" and f"[r{SAMSUNG}2025FY#7:r1c0] − [r{SAMSUNG}2025Q3#7:r1c0]" in calc.text


# ---- calculate_metric: the formula library ------------------------------------------


def test_operating_margin_is_operating_income_over_revenue_same_period_kind_basis():
    tb = toolbox()
    out = tb.calculate_metric("영업이익률", company="삼성전자", period="2025FY")
    assert "[calc:1] 삼성전자 2025FY 영업이익률 (연결) = 11%\n" in out
    assert "× 100" in out  # the formula
    assert f"[{FY25_OP}]" in out and f"[{FY25_REV}]" in out  # each input with its id
    assert tb.registry.get("calc:1").kind == "calc"


def test_quarter_metric_uses_the_quarter_alone_unless_ytd():
    tb = toolbox()
    assert "= 11.25%" in tb.calculate_metric("operating margin", company="삼성전자", period="2025Q3")
    out = tb.calculate_metric("operating margin", company="삼성전자", period="2025Q3", ytd=True)
    assert "= 10.43%" in out  # 24 / 230


def test_debt_ratio_uses_balances_and_basis():
    tb = toolbox()
    assert "= 25%\n" in tb.calculate_metric("부채비율", company="삼성전자", period="2025FY")
    assert "= 30%\n" in tb.calculate_metric("debt_ratio", company="삼성전자", period="2025FY", basis="별도")


def test_debt_ratio_over_negative_equity_is_refused_with_the_word_to_use():
    out = toolbox().calculate_metric("부채비율", company="KB금융", period="2025FY")
    assert "자본잠식" in out and "calc:" not in out


def test_growth_compares_the_same_period_a_year_earlier():
    tb = toolbox()
    out = tb.calculate_metric("매출 증가율", company="삼성전자", period="2025FY", account="매출액")
    assert "= 20%\n" in out  # 300 / 250
    out = tb.calculate_metric("growth", company="삼성전자", period="2025Q3", account="매출액")
    assert "= 25%\n" in out  # quarter alone: 80 / 64


def test_growth_from_a_loss_is_refused_with_the_word_to_use():
    out = toolbox().calculate_metric("growth", company="삼성전자", period="2025FY", account="영업이익")
    assert "흑자전환" in out


def test_growth_needs_an_account():
    assert "account" in toolbox().calculate_metric("growth", company="삼성전자", period="2025FY")


def test_missing_input_is_said_not_filled():
    out = toolbox().calculate_metric("영업이익률", company="KB금융", period="2025FY")
    assert "Can't calculate" in out and "순이자이익" in out  # the bank hint


def test_unknown_metric_lists_the_library_and_the_expression_route():
    out = toolbox().calculate_metric("EBITDA margin", company="삼성전자", period="2025FY")
    assert "expression" in out and "operating_margin" in out


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("영업이익률", "operating_margin"),
        ("Debt Ratio", "debt_ratio"),
        ("유동비율", "current_ratio"),
        ("YoY", "growth"),
        ("성장률", "growth"),
        ("자기자본비율", "equity_ratio"),
    ],
)
def test_metric_names_resolve(name, key):
    assert resolve_metric(name).key == key


def test_every_ratio_metric_names_catalog_accounts():
    from backend.agent.financials import ACCOUNTS

    for m in METRICS:
        assert all(a in ACCOUNTS for a in m.accounts), m.key


# ---- calculate_metric: expressions ---------------------------------------------------


def test_expression_over_account_words_fetches_them_for_one_period_and_basis():
    tb = toolbox()
    out = tb.calculate_metric(
        expression="(매출총이익 - 영업이익) / 매출액", company="삼성전자", period="2025FY"
    )
    assert "= 29%\n" in out  # (120 - 33) / 300, a ratio given in %
    assert "[expr:1]" in out and f"[{FY25_REV}]" in out


def test_expression_over_ids_averages_balances_across_period_ends():
    tb = toolbox()
    tb.get_financials("삼성전자", ["자본총계", "영업이익"], ["2024FY", "2025FY"])
    eq24, eq25 = f"r{SAMSUNG}2024FY#7:r31c0", f"r{SAMSUNG}2025FY#7:r31c0"
    out = tb.calculate_metric(expression=f"[{FY25_OP}] / (([{eq24}] + [{eq25}]) / 2)")
    assert "= 8.68%" in out  # 33 / 380


def test_expression_result_in_money_stays_in_won():
    tb = toolbox()
    out = tb.calculate_metric(expression="(매출액 - 매출총이익) / 2", company="삼성전자", period="2025FY")
    assert "= 90조원" in out


def test_expression_refuses_times_100_on_a_ratio():
    out = toolbox().calculate_metric(
        expression="영업이익 / 매출액 * 100", company="삼성전자", period="2025FY"
    )
    assert "already" in out and "expr:" not in out


def test_expression_refuses_unknown_ids_and_code():
    tb = toolbox()
    assert "unknown id" in tb.calculate_metric(expression="[r1#2] / 2")
    assert "not allowed" in tb.calculate_metric(expression="__import__('os')")
    assert "not allowed" in tb.calculate_metric(expression="매출액 ** 2", company="삼성전자", period="2025FY")


def change(a, b, accounts, periods):
    tb = toolbox()
    tb.get_financials("삼성전자", accounts, periods)
    return tb.calculate_metric(expression=f"[{a}] - [{b}]")


FY24_REV = f"r{SAMSUNG}2024FY#7:r1c0"


def test_a_figure_minus_the_same_figure_of_another_year_is_the_change():
    years = ("매출액", ["2024FY", "2025FY"])
    assert "= 50조원" in change(FY25_REV, FY24_REV, *years)
    assert "= -50조원" in change(FY24_REV, FY25_REV, *years)
    quarters = change(f"r{SAMSUNG}2025Q3#7:r1c1", f"r{SAMSUNG}2024Q3#7:r1c1", "매출액", ["2024Q3", "2025Q3"])
    assert "= 16조원" in quarters


def test_the_change_holds_when_the_report_renamed_the_account(monkeypatch):
    renamed = [replace(r, account_name="영업수익") if r.rcept_no.endswith("2024FY") else r for r in ROWS]
    monkeypatch.setattr(f"{__name__}.ROWS", renamed)
    assert "= 50조원" in change(FY25_REV, FY24_REV, "매출액", ["2024FY", "2025FY"])


def test_a_margin_minus_another_years_margin_is_in_percentage_points():
    tb = toolbox()
    for period in ("2025FY", "2024FY"):
        tb.calculate_metric("영업이익률", company="삼성전자", period=period)
    assert "= 13%p" in tb.calculate_metric(expression="[calc:1] - [calc:2]")  # 11% - (-2%)


def test_expression_refuses_any_other_mix_of_flows_of_different_periods():
    both = (["매출액", "영업이익"], ["2024FY", "2025FY"])
    for out in (
        change(FY25_OP, FY24_REV, *both),  # two accounts
        change(FY25_REV, f"r{SAMSUNG}2025Q3#7:r1c0", "매출액", ["2025FY", "2025Q3"]),  # 12 and 9 months
    ):
        assert "Can't calculate" in out and "expr:" not in out
    tb = toolbox()
    tb.get_financials("삼성전자", *both)
    for expression in (f"[{FY25_REV}] + [{FY24_REV}]", f"[{FY25_OP}] / [{FY24_REV}]"):
        assert "growth" in tb.calculate_metric(expression=expression)  # points to the metric for a change


def test_expression_refuses_one_companys_figure_minus_anothers_of_another_year():
    tb = toolbox()
    tb.get_financials("KB금융", "영업이익", "2025FY")
    tb.get_financials("삼성전자", "영업이익", "2024FY")
    out = tb.calculate_metric(expression=f"[r{KB}2025FY#7:r2c0] - [r{SAMSUNG}2024FY#7:r2c0]")
    assert "Can't calculate" in out


def test_expression_refuses_mixed_bases():
    tb = toolbox()
    tb.get_financials("삼성전자", "부채총계", "2025FY", basis="별도")
    tb.get_financials("삼성전자", "자본총계", "2025FY")
    out = tb.calculate_metric(expression=f"[r{SAMSUNG}2025FY#7:r40c0] / [r{SAMSUNG}2025FY#7:r31c0]")
    assert "basis" in out


def test_metric_or_expression_not_both():
    tb = toolbox()
    assert "one of" in tb.calculate_metric()
    assert "one of" in tb.calculate_metric("부채비율", expression="1/2")


# ---- calculate_metric: numbers copied with their id (task L.6a) ----------------------

IS_TABLE = """연결 포괄손익계산서 (단위 : 원)

|  | 2026 누적 | 2025 누적 |
| --- | --- | --- |
| 매출 (주5) | 1,739,988,814,451 | 2,034,565,352,256 |
| 법인세비용차감전순이익(손실) | (9,815,892,755) | 51,956,937,421 |
| 기타 | 300 | (300) |"""
MIXED = "연구개발비 (단위 : 천원, %)\n\n| 계 | 217,097,516 | 153.37 |"
PROSE = "매출은 1조 7,399억원이고 직원은 1,200명, 비용은 500억원이다. 공장은 37개다."


def with_passages(basis="연결") -> Toolbox:
    tb = toolbox()
    for sid, text in (("r9#95", IS_TABLE), ("r9#73", MIXED), ("r9#5", PROSE)):
        tb.registry.add(
            Source(sid, "passage", "에코프로비엠", "r9", "분기보고서", "s", text, "2026Q3", basis)
        )
    return tb


NOW, BEFORE = "1,739,988,814,451[r9#95]", "2,034,565,352,256[r9#95]"


def test_a_copied_number_is_calculated_with_at_its_sources_unit():
    out = with_passages().calculate_metric(expression=f"({NOW} - {BEFORE}) / {BEFORE}")
    assert "[expr:1]" in out and "-14.48%" in out.replace("−", "-")
    assert "2,034,565,352,256원 [r9#95]" in out


def test_a_copied_number_mixes_with_a_fetched_figure_of_its_basis():
    tb = with_passages()
    tb.get_financials("삼성전자", "매출액", "2025FY")
    out = tb.calculate_metric(expression=f"{BEFORE} / [{FY25_REV}]")
    assert "= 0.68%" in out  # 2.03조 / 300조
    assert "basis" in with_mixed_basis()


def with_mixed_basis() -> str:
    tb = with_passages(basis="별도")
    tb.get_financials("삼성전자", "매출액", "2025FY")
    return tb.calculate_metric(expression=f"{BEFORE} / [{FY25_REV}]")


@pytest.mark.parametrize("number", ["2,034,565,352,257", "34,565,352,256", "2,034,565", "7,399억원"])
def test_a_copied_number_its_source_lacks_is_refused_by_name(number):
    sid = "r9#5" if "억" in number else "r9#95"  # 7,399억원 is only the tail of 1조 7,399억원
    out = with_passages().calculate_metric(expression=f"{number}[{sid}] / 2")
    assert "Can't calculate" in out and number in out and "expr:" not in out


def test_a_copied_number_needs_a_source_a_tool_returned():
    assert "unknown id" in with_passages().calculate_metric(expression="5[r1#1] / 2")


def test_a_copied_number_takes_its_sources_sign():
    tb = with_passages()
    for written in ("9,815,892,755[r9#95]", "(9,815,892,755)[r9#95]"):
        assert "division by a negative" in tb.calculate_metric(expression=f"{NOW} / {written}")
    assert "both signs" in tb.calculate_metric(expression="300[r9#95] / 2")


def test_a_copied_numbers_unit_is_read_from_the_source_or_asked_for():
    tb = with_passages()
    assert "write its unit" in tb.calculate_metric(expression="217,097,516[r9#73] / 2")
    assert "= 1,085.5억원" in tb.calculate_metric(expression="217,097,516천원[r9#73] / 2")
    assert "Can't calculate" in tb.calculate_metric(expression="217,097,516백만원[r9#73] / 2")
    assert "= 250억원" in tb.calculate_metric(expression="500[r9#5] / 2")
    assert "no unit" in tb.calculate_metric(expression="37[r9#5] / 2")


def test_a_figure_already_held_exactly_is_used_by_its_id_alone():
    tb = toolbox()
    tb.get_financials("삼성전자", "매출액", "2025FY")
    assert f"write [{FY25_REV}] alone" in tb.calculate_metric(expression=f"300조원[{FY25_REV}] / 2")


def test_a_copied_numbers_passage_does_not_become_calculation_evidence():
    tb = with_passages()
    tb.calculate_metric(expression=f"{NOW} / {BEFORE}")
    (p,) = check("법인세차감전이익은 51,956,937,421원이다.", tb.registry)  # in the passage, uncited
    assert p.unsupported == ("51,956,937,421원",)


# ---- the pure parts --------------------------------------------------------------


def op(id, value, unit="원", kind="ytd", period="2025FY", basis="연결"):
    return Operand(id, Decimal(value), unit, id, period, (id,), (), 0, kind, basis)


def test_evaluate_is_exact_decimal_math():
    p = parse("[a] / [b]")
    calc = evaluate(p, {"[a]": op("a", 1), "[b]": op("b", 3)})
    assert calc.unit == "%" and str(calc.value).startswith("33.33333333333333333333333333")


def test_evaluate_refuses_division_by_zero():
    with pytest.raises(ExpressionError, match="zero"):
        evaluate(parse("[a] / [b]"), {"[a]": op("a", 1), "[b]": op("b", 0)})


def test_evaluate_refuses_adding_won_to_shares():
    with pytest.raises(ExpressionError, match="units"):
        evaluate(parse("[a] + [b]"), {"[a]": op("a", 1), "[b]": op("b", 2, unit="주")})


def test_parse_separates_account_words_from_ids():
    p = parse("(영업이익 + [x#1]) / 매출액")
    assert p.accounts == ("영업이익", "매출액") and p.ids == ("x#1",)


@pytest.mark.parametrize(
    ("period", "ytd", "kind"),
    [
        ("2025Q3", False, "three_month"),
        ("2025Q3", True, "ytd"),
        ("2025Q4", False, "three_month"),
        ("2025H1", False, "ytd"),
        ("2025H2", False, "six_month"),
        ("2025FY", False, "ytd"),
    ],
)
def test_flow_kind(period, ytd, kind):
    assert flow_kind(period, ytd) == kind


def test_flow_kind_refuses_ytd_for_a_derived_quarter():
    with pytest.raises(ExpressionError, match="FY"):
        flow_kind("2025Q4", True)


# ---- doubt review (task L.2): each confirmed hole, pinned -------------------------------


def ev(expression, **ops):
    return evaluate(parse(expression), {f"[{k}]": v for k, v in ops.items()})


def test_dividing_two_different_units_is_refused():
    with pytest.raises(ExpressionError, match="different units"):
        ev("[ni] / [sh]", ni=op("ni", 2 * T), sh=op("sh", 100, unit="주", kind="balance"))


@pytest.mark.parametrize("number", ["0x10", "1e30", "1e999999999", "1_000", "13", "1000", "1.5"])
def test_typed_numbers_are_whole_and_at_most_12(number):
    with pytest.raises(ExpressionError, match="not allowed"):
        ev(f"[a] * {number}", a=op("a", 1))


def headcount(id="staff", value=500, period="2025FY"):
    return op(id, value, unit="명", kind="balance", period=period, basis=None)  # as report facts enter


def test_a_separate_amount_divides_by_headcount_into_won():
    calc = ev("[a] / [staff]", a=op("a", 1_000_000, basis="별도"), staff=headcount())
    assert (calc.value, calc.unit, calc.basis) == (Decimal(2000), "원", "별도")


def test_a_consolidated_amount_by_headcount_is_refused_and_says_which_basis_fits():
    with pytest.raises(ExpressionError, match="headcount covers the company alone: use 별도"):
        ev("[a] / [staff]", a=op("a", 1_000_000), staff=headcount())


def test_total_pay_by_headcount_is_still_refused():
    """L.6f: it isn't the average pay the report prints. Pay is a report fact, which has no basis."""
    with pytest.raises(ExpressionError, match="basis"):
        ev("[pay] / [staff]", pay=op("pay", 1_000_000, basis=None), staff=headcount())


@pytest.mark.parametrize(
    "expression", ["[a] / [staff] + [a]", "[staff] / [a]", "[a] * [staff]", "[a] + [staff]"]
)
def test_headcount_only_divides_a_whole_amount(expression):
    with pytest.raises(ExpressionError, match="can't"):
        ev(expression, a=op("a", 1_000_000, basis="별도"), staff=headcount())


def test_headcount_of_another_year_is_refused():
    with pytest.raises(ExpressionError, match="not at 2025FY's end"):
        ev("[a] / [staff]", a=op("a", 1_000_000, basis="별도"), staff=headcount(period="2023FY"))


def test_a_headcount_typed_in_thousands_cannot_pass_as_a_divisor():
    """pr-d2-t: 1,563 people typed as 1.563 gave sales per employee 1,000 times too high."""
    tb = toolbox()
    tb.get_financials("삼성전자", "매출액", "2025FY")
    out = tb.calculate_metric(expression=f"[{FY25_REV}] / 1.563")
    assert "Can't calculate" in out and "number[id]" in out
    assert not [i for i in tb.registry.ids() if i.startswith(("calc:", "expr:"))]


def test_huge_results_are_refused_not_crashed():
    tb = toolbox()
    tb.get_financials("삼성전자", "매출액", "2025FY")
    out = tb.calculate_metric(expression=f"[{FY25_REV}]" + " * 12" * 12)
    assert "Can't calculate" in out


def test_an_expression_without_a_figure_is_refused():
    for expression in ("12.34 / 100", "1 + 2"):
        with pytest.raises(ExpressionError, match="at least one figure"):
            parse(expression)


@pytest.mark.parametrize("expression", ["([a] / [b]) * 10 * 10", "[a] / [b] / 0.01", "100 * ([a] / [b])"])
def test_a_ratio_scaled_by_any_number_is_refused(expression):
    with pytest.raises(ExpressionError, match="already"):
        ev(expression, a=op("a", 1), b=op("b", 8))


def test_scaling_an_amount_of_100_is_not_mistaken_for_a_percent():
    calc = ev("[a] * 2", a=op("a", 100))
    assert (calc.value, calc.unit) == (Decimal(200), "원")


@pytest.mark.parametrize("expression", ["[li] / (-1 * [eq])", "[li] / ([eq] * -1)", "-[li] / [eq]"])
def test_a_minus_sign_cannot_hide_negative_equity(expression):
    with pytest.raises(ExpressionError, match="minus|bare number"):
        ev(expression, li=op("li", 3, kind="balance"), eq=op("eq", -1, kind="balance"))


def test_a_balance_far_from_the_flow_period_is_refused():
    flow, old = op("op", 33), op("as", 500, kind="balance", period="2019FY")
    with pytest.raises(ExpressionError, match="year-end before"):
        ev("[op] / [as]", op=flow, **{"as": old})
    prior = op("e24", 360, kind="balance", period="2024FY")
    assert ev("[op] / [e24]", op=flow, e24=prior).unit == "%"
