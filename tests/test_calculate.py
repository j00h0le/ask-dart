"""calculate (task 6a.7, ADR 0042): fixed operations on cited figures, exact decimals, explicit units."""

from __future__ import annotations

from decimal import Decimal

import pytest

from backend.agent.calculate import (
    MAX_ABS_WON,
    MAX_INPUTS,
    MAX_OPS,
    CalculationError,
    Ledger,
    Operand,
    calculate,
    derive_period,
    figure,
)


def won(id_: str, value: int | str, label: str = "", period: str | None = None, unit: str = "원"):
    return figure(id_, value, unit, label or id_, period, kind="ytd")


# ---------- operations ----------


def test_sum_adds_figures_and_lists_their_ids():
    c = calculate("sum", [won("a", 100), won("b", 250), won("c", -50)])
    assert (c.value, c.unit) == (Decimal(300), "원")
    assert c.input_ids == ("a", "b", "c") and c.source_ids == ("a", "b", "c")
    assert c.expression == "a + b + c"


def test_difference_is_first_less_second():
    c = calculate("difference", [won("a", 100), won("b", 250)])
    assert (c.value, c.unit, c.expression) == (Decimal(-150), "원", "a − b")


def test_ratio_is_a_percentage():
    c = calculate("ratio", [won("oi", 40_000, "영업이익"), won("rev", 300_000, "매출액")])
    assert c.unit == "%"
    assert c.value.quantize(Decimal("0.0001")) == Decimal("13.3333")
    assert c.expression == "영업이익 / 매출액 × 100"


def test_ratio_is_exact_where_the_decimal_ends():
    assert calculate("ratio", [won("a", 1), won("b", 8)]).value == Decimal("12.5")


def test_percent_change_from_base_to_new():
    c = calculate("percent_change", [won("y1", 200, period="2024FY"), won("y2", 250, period="2025FY")])
    assert (c.value, c.unit) == (Decimal(25), "%")
    assert c.expression == "(y2 − y1) / y1 × 100"


def test_percent_change_into_a_loss_is_refused_as_a_turn_to_loss():
    with pytest.raises(CalculationError, match="적자전환"):
        calculate("percent_change", [won("y1", 200), won("y2", -100)])


@pytest.mark.parametrize("base", [0, -100])
def test_percent_change_from_zero_or_a_loss_is_refused(base):
    with pytest.raises(CalculationError, match="base"):
        calculate("percent_change", [won("y1", base), won("y2", 100)])


def test_percent_change_refuses_a_base_period_after_the_new_one():
    with pytest.raises(CalculationError, match="before"):
        calculate("percent_change", [won("y2", 250, period="2025FY"), won("y1", 200, period="2024FY")])


def test_cagr_takes_its_years_from_fiscal_year_periods():
    c = calculate("cagr", [won("s", 100, period="2023FY"), won("e", 121, period="2025FY")])
    assert c.unit == "%"
    assert c.value.quantize(Decimal("0.000001")) == Decimal("10.000000")
    assert "2 years" in c.formula


def test_cagr_with_explicit_years():
    c = calculate("cagr", [won("s", 100), won("e", 133_100)], years=3)
    assert c.value.quantize(Decimal("0.0001")) == Decimal("1000.0000")


def test_cagr_refuses_years_that_disagree_with_the_periods():
    with pytest.raises(CalculationError, match="years"):
        calculate("cagr", [won("s", 100, period="2023FY"), won("e", 121, period="2025FY")], years=3)


@pytest.mark.parametrize("years", [None, 0, -1, True])
def test_cagr_without_a_positive_whole_number_of_years_is_refused(years):
    with pytest.raises(CalculationError, match="years"):
        calculate("cagr", [won("s", 100), won("e", 121)], years=years)


def test_cagr_refuses_a_non_positive_end():
    with pytest.raises(CalculationError, match="positive"):
        calculate("cagr", [won("s", 100), won("e", -5)], years=2)


def test_years_belong_to_cagr_only():
    with pytest.raises(CalculationError, match="years"):
        calculate("sum", [won("a", 1), won("b", 2)], years=2)


def test_q4_is_the_year_less_its_first_three_quarters():
    fy = figure("fy", 500_000, "원", "2026FY ytd", "2026FY", kind="ytd")
    q3 = figure("q3", 395_400, "원", "2026Q3 ytd", "2026Q3", kind="ytd")
    c = calculate("q4", [fy, q3])
    assert (c.value, c.unit, c.expression) == (Decimal(104_600), "원", "2026FY ytd − 2026Q3 ytd")


@pytest.mark.parametrize(
    "periods",
    [(None, None), ("2026FY", "2025Q3"), ("2026Q3", "2026FY"), ("2026FY", "2026H1")],
)
def test_q4_needs_the_same_years_annual_and_q3_figures(periods):
    fy, q3 = periods
    with pytest.raises(CalculationError, match="q4"):
        calculate("q4", [won("fy", 500, period=fy), won("q3", 400, period=q3)])


# ---------- units ----------


def test_mixed_units_are_converted_to_won_by_named_steps():
    c = calculate(
        "sum",
        [
            won("a", 1_234, "A", unit="억원"),
            won("b", 5_000, "B", unit="백만원"),
            won("c", 7, "C", unit="천원"),
            won("d", 1, "D"),
        ],
    )
    assert (c.value, c.unit) == (Decimal(123_400_000_000 + 5_000_000_000 + 7_000 + 1), "원")
    converts = [s for s in c.steps if s.startswith("convert")]
    assert converts == [
        "convert A [a]: 1,234 억원 × 100,000,000 = 123,400,000,000 원",
        "convert B [b]: 5,000 백만원 × 1,000,000 = 5,000,000,000 원",
        "convert C [c]: 7 천원 × 1,000 = 7,000 원",
    ]
    assert c.formula.startswith("convert A [a]")


SHORT_UNITS = [("억", "억원"), ("백만", "백만원"), ("천", "천원"), ("조", "조원")]


@pytest.mark.parametrize(("short", "unit"), SHORT_UNITS)
def test_short_unit_names_are_the_won_units(short, unit):
    assert figure("a", 1, short, "A").unit == unit


def test_a_ratio_of_mixed_units_converts_before_dividing():
    c = calculate("ratio", [won("oi", 400, unit="억원"), won("rev", 300_000, unit="백만원")])
    assert c.value.quantize(Decimal("0.0001")) == Decimal("13.3333")


def test_difference_of_percentages_is_in_percentage_points():
    c = calculate("difference", [figure("m2", "13.5", "%", "m2"), figure("m1", 12, "%", "m1")])
    assert (c.value, c.unit) == (Decimal("1.5"), "%p")


def test_per_share_figures_stay_per_share():
    c = calculate("difference", [figure("e2", 5_000, "원/주", "e2"), figure("e1", 4_000, "원/주", "e1")])
    assert c.unit == "원/주"


@pytest.mark.parametrize(
    ("op", "units"),
    [
        ("sum", ("원", "%")),
        ("sum", ("%", "%")),
        ("difference", ("원", "원/주")),
        ("ratio", ("%", "%")),
        ("ratio", ("원", "주")),
        ("percent_change", ("%", "%")),
        ("q4", ("원/주", "원/주")),
        ("sum", ("명", "주")),
        ("difference", ("명", "원")),
    ],
)
def test_units_an_operation_cannot_combine_are_refused(op, units):
    a, b = units
    with pytest.raises(CalculationError, match="unit"):
        calculate(op, [figure("a", 1, a, "a"), figure("b", 2, b, "b")])


def test_people_are_a_dimension_of_their_own_that_adds_and_grows():
    """ADR 0063 decision 9: 명 is a dimension (people), so headcounts sum, change and grow like shares."""
    a = figure("a", 1_000, "명", "2024 직원 수", "2024FY", kind="balance")
    b = figure("b", 1_100, "명", "2025 직원 수", "2025FY", kind="balance")
    assert calculate("sum", [a, b]).unit == "명"
    assert calculate("difference", [b, a]).value == 100
    assert calculate("percent_change", [a, b]).value == 10


def test_an_unknown_unit_is_refused():
    with pytest.raises(CalculationError, match="unit"):
        figure("a", 1, "달러", "a")


# ---------- inputs ----------


@pytest.mark.parametrize("value", [1.5, True, "1,234", "abc", "NaN", "Infinity", None])
def test_inputs_must_be_exact_finite_numbers(value):
    with pytest.raises(CalculationError, match="value"):
        figure("a", value, "원", "a")


def test_strings_and_decimals_are_read_exactly():
    a, b = figure("a", "0.1", "원", "a"), figure("b", Decimal("0.2"), "원", "b")
    assert a.value + b.value == Decimal("0.3")


@pytest.mark.parametrize(("id_", "label"), [("", "a"), ("  ", "a"), ("a", ""), ("a", " ")])
def test_inputs_need_an_id_and_a_label(id_, label):
    with pytest.raises(CalculationError):
        figure(id_, 1, "원", label)


def test_an_unknown_operation_is_refused():
    with pytest.raises(CalculationError, match="operation"):
        calculate("multiply", [won("a", 1), won("b", 2)])


@pytest.mark.parametrize(("op", "n"), [("sum", 1), ("difference", 3), ("ratio", 1), ("q4", 3)])
def test_the_wrong_number_of_inputs_is_refused(op, n):
    with pytest.raises(CalculationError, match="input"):
        calculate(op, [won(f"x{i}", i + 1) for i in range(n)])


def test_sum_takes_at_most_max_inputs():
    with pytest.raises(CalculationError, match="input"):
        calculate("sum", [won(f"x{i}", 1) for i in range(MAX_INPUTS + 1)])


def test_ratio_by_zero_is_refused():
    with pytest.raises(CalculationError, match="zero"):
        calculate("ratio", [won("a", 1), won("b", 0)])


def test_one_figure_twice_is_refused():
    with pytest.raises(CalculationError, match="twice"):
        calculate("difference", [won("a", 1), won("a", 1)])


# ---------- the ledger: ids and chains ----------


def test_the_ledger_rejects_an_unknown_id():
    ledger = Ledger()
    ledger.add(won("rcept#1:r0c0", 100))
    with pytest.raises(CalculationError, match="unknown"):
        ledger.calculate("sum", ["rcept#1:r0c0", "rcept#9:r0c0"])


def test_the_ledger_refuses_one_id_with_two_values():
    ledger = Ledger()
    ledger.add(won("a", 100))
    ledger.add(won("a", 100))  # the same figure again is fine
    with pytest.raises(CalculationError, match="already"):
        ledger.add(won("a", 200))


def test_the_ledger_refuses_a_figure_named_like_a_calculation():
    with pytest.raises(CalculationError, match="calc:"):
        Ledger().add(won("calc:1", 100))


def test_a_three_step_chain_margin_change_between_two_years_from_four_mixed_unit_figures():
    ledger = Ledger()
    ledger.add(won("oi24", 3_000, "영업이익 2024FY", "2024FY", unit="억원"))
    ledger.add(won("rev24", 50_000, "매출액 2024FY", "2024FY", unit="억원"))
    ledger.add(won("oi25", 450_000, "영업이익 2025FY", "2025FY", unit="백만원"))
    ledger.add(won("rev25", 6_000_000, "매출액 2025FY", "2025FY", unit="백만원"))
    m24 = ledger.calculate("ratio", ["oi24", "rev24"])
    m25 = ledger.calculate("ratio", ["oi25", "rev25"])
    change = ledger.calculate("difference", [m25.id, m24.id])

    assert (m24.value, m25.value) == (Decimal(6), Decimal("7.5"))
    assert (change.value, change.unit) == (Decimal("1.5"), "%p")
    assert change.input_ids == (m25.id, m24.id)
    assert change.source_ids == ("oi25", "rev25", "oi24", "rev24")
    assert change.ops == 3
    m25_text, m24_text = "영업이익 2025FY / 매출액 2025FY × 100", "영업이익 2024FY / 매출액 2024FY × 100"
    assert change.expression == f"({m25_text}) − ({m24_text})"
    # every step is in the formula: four conversions, then the three operations in order
    assert [s.split(" ")[0] for s in change.steps] == [
        "convert",
        "convert",
        "ratio:",
        "convert",
        "convert",
        "ratio:",
        "difference:",
    ]


def test_a_chain_keeps_a_shared_inputs_steps_once():
    ledger = Ledger()
    ledger.add(won("a", 100, unit="억원"))
    ledger.add(won("b", 50))
    s = ledger.calculate("sum", ["a", "b"])
    r = ledger.calculate("ratio", ["a", s.id])
    assert sum(1 for step in r.steps if step.startswith("convert a")) == 1
    assert r.source_ids == ("a", "b")


def test_calculation_ids_count_up():
    ledger = Ledger()
    ledger.add(won("a", 1))
    ledger.add(won("b", 2))
    assert [ledger.calculate("sum", ["a", "b"]).id for _ in range(2)] == ["calc:1", "calc:2"]


def test_a_chain_longer_than_max_ops_is_refused():
    ledger = Ledger()
    ledger.add(won("a", 1))
    ledger.add(won("b", 2))
    last = ledger.calculate("sum", ["a", "b"])
    for _ in range(MAX_OPS - 1):
        last = ledger.calculate("sum", [last.id, "b"])
    assert last.ops == MAX_OPS
    with pytest.raises(CalculationError, match="steps"):
        ledger.calculate("sum", [last.id, "b"])


def test_a_refused_calculation_registers_nothing():
    ledger = Ledger()
    ledger.add(won("a", 1))
    ledger.add(won("z", 0))
    with pytest.raises(CalculationError):
        ledger.calculate("ratio", ["a", "z"])
    assert ledger.calculate("sum", ["a", "z"]).id == "calc:1"


# ---------- like for like (doubt review) ----------


def flow(id_, value, period, kind="ytd", basis=None, unit="원"):
    return figure(id_, value, unit, f"{id_} {period}", period, kind=kind, basis=basis)


@pytest.mark.parametrize("kind", ["three_month", "balance", None])
def test_q4_takes_year_to_date_figures_only(kind):
    with pytest.raises(CalculationError, match="year to date"):
        calculate("q4", [flow("fy", 500, "2026FY"), flow("q3", 400, "2026Q3", kind=kind)])


def test_growth_refuses_a_nine_month_figure_against_a_full_year():
    with pytest.raises(CalculationError, match="like"):
        calculate("percent_change", [flow("q3", 100, "2025Q3"), flow("fy", 130, "2025FY")])


def test_growth_refuses_a_quarter_against_a_year_to_date():
    a, b = flow("q", 100, "2024Q3", kind="three_month"), flow("y", 130, "2025Q3")
    with pytest.raises(CalculationError, match="like"):
        calculate("percent_change", [a, b])


def test_balances_grow_between_any_two_period_ends():
    a, b = flow("a", 100, "2025Q3", kind="balance"), flow("b", 110, "2025FY", kind="balance")
    assert calculate("percent_change", [a, b]).value == Decimal(10)


def test_cagr_over_like_quarters_takes_its_years_from_the_periods():
    c = calculate("cagr", [flow("s", 100, "2023Q3"), flow("e", 121, "2025Q3")])
    assert c.value.quantize(Decimal("0.000001")) == Decimal("10.000000")
    with pytest.raises(CalculationError, match="years"):
        calculate("cagr", [flow("s", 100, "2023Q3"), flow("e", 121, "2025Q3")], years=5)


def test_consolidated_and_separate_figures_do_not_mix():
    a, b = flow("a", 100, "2024FY", basis="연결"), flow("b", 130, "2025FY", basis="별도")
    with pytest.raises(CalculationError, match="basis"):
        calculate("percent_change", [a, b])


def test_an_unknown_kind_is_refused():
    with pytest.raises(CalculationError, match="kind"):
        figure("a", 1, "원", "a", "2025FY", kind="quarterly")


def test_a_bad_period_label_is_refused():
    with pytest.raises(CalculationError, match="period"):
        figure("a", 1, "원", "a", "FY2025")


def test_a_result_keeps_the_period_kind_and_basis_its_inputs_share():
    ledger = Ledger()
    for id_, v, p in [("oi23", 10, "2023FY"), ("rev23", 100, "2023FY"), ("oi25", 12, "2025FY")]:
        ledger.add(flow(id_, v, p, basis="연결"))
    ledger.add(flow("rev25", 100, "2025FY", basis="연결"))
    s23 = ledger.calculate("sum", ["oi23", "rev23"])
    s25 = ledger.calculate("sum", ["oi25", "rev25"])
    assert (s23.period, s23.kind, s23.basis) == ("2023FY", "ytd", "연결")
    growth = ledger.calculate("cagr", [s23.id, s25.id])  # years from the kept periods
    assert growth.value.quantize(Decimal("0.0001")) == Decimal("0.9050")
    mixed = ledger.calculate("difference", ["oi25", "oi23"])
    assert (mixed.period, mixed.kind) == (None, None)  # a span of years is no period


# ---------- signs ----------


def test_a_ratio_over_a_negative_denominator_is_refused():
    with pytest.raises(CalculationError, match="negative"):
        calculate("ratio", [won("loss", -50), won("equity", -200)])


def test_a_negative_numerator_is_a_negative_ratio():
    assert calculate("ratio", [won("loss", -50), won("rev", 200)]).value == Decimal(-25)


# ---------- display and size ----------


def test_rounded_is_half_up_and_shared():
    c = calculate("ratio", [won("a", 1), won("b", 8)])  # 12.5
    assert c.rounded(0) == Decimal(13)
    assert calculate("ratio", [won("a", 1), won("b", 3)]).rounded(2) == Decimal("33.33")


def test_the_formula_shows_half_up_values():
    c = calculate("sum", [won("a", "0.00005"), won("b", 0)])
    assert c.steps[-1].endswith("= 0.0001 원")


def test_a_tiny_negative_never_shows_as_minus_zero():
    c = calculate("difference", [won("a", "0.00001"), won("b", "0.00002")])
    assert "-0 " not in c.formula


@pytest.mark.parametrize(("value", "unit"), [("1e21", "원"), (10**9, "조원"), ("-1e21", "원")])
def test_amounts_past_max_abs_won_are_refused(value, unit):
    with pytest.raises(CalculationError, match="large"):
        figure("a", value, unit, "a")


def test_amounts_up_to_max_abs_won_are_shown_without_error():
    c = calculate("sum", [won("a", MAX_ABS_WON), won("b", "0.5")])
    assert c.value == MAX_ABS_WON + Decimal("0.5")
    assert c.formula


# ---------- the ledger takes figures, not hand-made operands ----------


def test_the_ledger_refuses_an_operand_that_claims_steps():
    fake = Operand("x", Decimal(1), "원", "x", ops=0, sources=("y", "z"), steps=("made up",))
    with pytest.raises(CalculationError, match="figure"):
        Ledger().add(fake)


# ---------- doubt review, cycle 2 ----------


def test_a_q4_result_is_that_quarter_alone_so_growth_against_the_year_is_refused():
    ledger = Ledger()
    ledger.add(flow("fy25", 300, "2025FY", unit="조원"))
    ledger.add(flow("q325", 200, "2025Q3", unit="조원"))
    q4 = ledger.calculate("q4", ["fy25", "q325"])
    assert (q4.period, q4.kind) == ("2025Q4", "three_month")
    with pytest.raises(CalculationError, match="like"):
        ledger.calculate("percent_change", [q4.id, "fy25"])


def test_a_difference_across_periods_has_no_period_or_kind():
    c = calculate("difference", [flow("b", 5, "2025FY"), flow("a", 3, "2024FY")])
    assert (c.period, c.kind) == (None, None)


def test_growth_needs_both_kinds():
    a = figure("a", 400, "억원", "a", "2024Q3")
    with pytest.raises(CalculationError, match="kind"):
        calculate("percent_change", [a, flow("b", 100, "2025Q3", kind="three_month", unit="억원")])


def test_a_basis_on_one_input_only_is_refused():
    with pytest.raises(CalculationError, match="basis"):
        calculate("percent_change", [flow("a", 100, "2024FY", basis="별도"), flow("b", 150, "2025FY")])


def test_a_basis_is_연결_or_별도():
    with pytest.raises(CalculationError, match="basis"):
        figure("a", 1, "원", "a", basis="consolidated")


def test_growth_across_companies_in_one_period_is_allowed():
    a, b = flow("a", 100, "2025FY"), flow("b", 150, "2025FY")
    assert calculate("percent_change", [a, b]).value == Decimal(50)


def test_cagr_between_unlike_period_ends_is_refused_whatever_the_years():
    a, b = flow("a", 100, "2023Q3", kind="balance"), flow("b", 150, "2025FY", kind="balance")
    with pytest.raises(CalculationError, match="like"):
        calculate("cagr", [a, b], years=1)


@pytest.mark.parametrize("places", [-1, 11, True])
def test_rounded_takes_0_to_10_places(places):
    with pytest.raises(CalculationError, match="places"):
        calculate("ratio", [won("a", 1), won("b", 3)]).rounded(places)


# ---------- periods inside a report (review 6a-C) ----------


@pytest.mark.parametrize(
    ("period", "end", "prev", "op", "kind"),
    [
        ("2025Q4", "2025FY", "2025Q3", "q4", "three_month"),
        ("2025Q2", "2025H1", "2025Q1", "difference", "three_month"),
        ("2025H2", "2025FY", "2025H1", "difference", "six_month"),
    ],
)
def test_derive_period_is_that_period_alone(period, end, prev, op, kind):
    c = derive_period(period, flow("e", 500, end), flow("p", 300, prev))
    assert (c.op, c.value, c.period, c.kind) == (op, Decimal(200), period, kind)


def test_a_per_share_q4_is_a_difference_with_its_period_kept():
    e, p = flow("e", 1_000, "2025FY", unit="원/주"), flow("p", 700, "2025Q3", unit="원/주")
    c = derive_period("2025Q4", e, p)
    assert (c.op, c.unit, c.period, c.kind) == ("difference", "원/주", "2025Q4", "three_month")


@pytest.mark.parametrize(
    ("period", "end", "prev"),
    [("2025FY", "2025FY", "2025Q3"), ("2025Q4", "2025FY", "2025H1"), ("2025Q4", "2025FY", "2024Q3")],
)
def test_derive_period_refuses_inputs_that_are_not_its_two_reports(period, end, prev):
    with pytest.raises(CalculationError, match="derive"):
        derive_period(period, flow("e", 500, end), flow("p", 300, prev))


def test_growth_between_two_derived_halves_is_allowed():
    ledger = Ledger()
    for id_, v, p in [
        ("fy24", 100, "2024FY"),
        ("h124", 40, "2024H1"),
        ("fy25", 131, "2025FY"),
        ("h125", 50, "2025H1"),
    ]:
        ledger.add(flow(id_, v, p))
    h2_24 = ledger.derive("2024H2", "fy24", "h124")
    h2_25 = ledger.derive("2025H2", "fy25", "h125")
    assert h2_24.id == "calc:1" and h2_24.kind == "six_month"
    assert ledger.calculate("percent_change", [h2_24.id, h2_25.id]).value == Decimal(35)


def test_derive_period_takes_year_to_date_figures_only():
    with pytest.raises(CalculationError, match="year to date"):
        derive_period("2025H2", flow("e", 500, "2025FY"), flow("p", 300, "2025H1", kind="three_month"))


# ---------- like with like means the same length of time (checkpoint 6a-C) ----------


@pytest.mark.parametrize(
    ("a", "b"),
    [
        (("2025Q3", "three_month"), ("2025Q4", "three_month")),  # quarter on quarter
        (("2024Q4", "three_month"), ("2025Q1", "three_month")),  # across a year end
        (("2025Q1", "ytd"), ("2025Q2", "three_month")),  # Q1 to date is Q1 alone
        (("2025H1", "ytd"), ("2025H2", "six_month")),  # H1 to date is the first half alone
    ],
)
def test_growth_between_periods_of_one_length_is_allowed(a, b):
    c = calculate("percent_change", [flow("a", 100, a[0], kind=a[1]), flow("b", 110, b[0], kind=b[1])])
    assert c.value == Decimal(10)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        (("2025Q2", "three_month"), ("2025H2", "six_month")),  # 3 months vs 6
        (("2025H1", "ytd"), ("2025Q3", "ytd")),  # 6 months vs 9
        (("2025Q3", "three_month"), ("2025Q3", "balance")),  # a flow vs a balance
        (("2025Q3", "balance"), ("2025Q3", "three_month")),  # a balance vs a flow
    ],
)
def test_growth_between_periods_of_different_lengths_is_refused(a, b):
    with pytest.raises(CalculationError, match="like"):
        calculate("percent_change", [flow("a", 100, a[0], kind=a[1]), flow("b", 110, b[0], kind=b[1])])


def test_cagr_needs_like_periods_ending_in_the_same_quarter():
    with pytest.raises(CalculationError, match="like"):
        calculate(
            "cagr",
            [flow("s", 100, "2023Q3", kind="three_month"), flow("e", 121, "2025Q4", kind="three_month")],
            years=2,
        )


def test_cagr_takes_its_years_from_periods_ending_in_the_same_quarter():
    c = calculate("cagr", [flow("s", 100, "2023H1"), flow("e", 121, "2025Q2")])  # both 6 months to June
    assert c.value.quantize(Decimal("0.000001")) == Decimal("10.000000")


def test_a_calculation_keeps_the_years_it_was_given_so_it_can_be_rerun():
    ledger = Ledger()
    ledger.add(figure("a", 100, "원", "start", kind="balance"))
    ledger.add(figure("b", 121, "원", "end", kind="balance"))
    calc = ledger.calculate("cagr", ["a", "b"], years=2)
    assert calc.years == 2
    again = calculate(calc.op, [ledger.get(i) for i in calc.input_ids], years=calc.years)
    assert again.value == calc.value


def test_the_ledger_hands_back_what_it_holds_and_refuses_an_unknown_id():
    ledger = Ledger()
    ledger.add(figure("a", 100, "원", "start"))
    assert ledger.get("a").value == 100
    with pytest.raises(CalculationError):
        ledger.get("nope")


# ---------- direction of a change (checkpoint 6a-D, ADR 0053) ----------


@pytest.mark.parametrize(
    ("op", "first", "second", "trend"),
    [
        ("difference", (300, "2025FY"), (258, "2024FY"), 1),
        ("difference", (258, "2024FY"), (300, "2025FY"), 1),  # 2024 − 2025 = −42: it still rose
        ("difference", (342, "2024FY"), (300, "2025FY"), -1),  # 2024 − 2025 = +42: how much it fell
        ("difference", (300, "2025FY"), (300, "2024FY"), 0),
        ("percent_change", (258, "2024FY"), (300, "2025FY"), 1),
        ("percent_change", (342, "2024FY"), (300, "2025FY"), -1),
        ("difference", (300, "2025FY"), (258, "2025FY"), None),  # one period's gap: a level
        ("sum", (300, "2025FY"), (258, "2024FY"), None),
    ],
)
def test_a_change_between_periods_records_which_way_it_went(op, first, second, trend):
    (v1, p1), (v2, p2) = first, second
    c = calculate(op, [won("a", v1, period=p1), won("b", v2, period=p2)])
    assert c.trend == trend and c.change is (trend is not None)


def test_a_derived_quarter_is_a_level_not_a_change():
    ledger = Ledger()
    for id_, v, p in [("fy25", 131, "2025FY"), ("h125", 50, "2025H1")]:
        ledger.add(flow(id_, v, p))
    h2 = ledger.derive("2025H2", "fy25", "h125")
    assert h2.trend is None and ledger.get(h2.id).trend is None


def test_a_chained_change_keeps_its_direction_in_the_ledger():
    ledger = Ledger()
    ledger.add(won("a", 342, period="2024FY"))
    ledger.add(won("b", 300, period="2025FY"))
    c = ledger.calculate("difference", ["a", "b"])
    assert ledger.get(c.id).trend == -1


# ---------- a difference between periods compares like with like (review, checkpoint 6a) ----------


def test_a_difference_between_nine_months_and_a_full_year_is_refused():
    with pytest.raises(CalculationError, match="like with like"):
        calculate("difference", [flow("q3", 200, "2026Q3"), flow("fy", 300, "2025FY")])


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (("2026Q3", "ytd"), ("2025Q3", "ytd")),  # nine months each
        (("2026Q3", "three_month"), ("2026Q1", "three_month")),  # a quarter each
        (("2025FY", "balance"), ("2026Q3", "balance")),  # balances at any two ends
    ],
)
def test_a_difference_between_like_periods_still_runs(first, second):
    (p1, k1), (p2, k2) = first, second
    c = calculate("difference", [flow("a", 300, p1, kind=k1), flow("b", 200, p2, kind=k2)])
    assert c.value == 100


def test_a_difference_of_margins_across_unlike_periods_still_runs():
    a = figure("m26", "12.5", "%", "m26", "2026Q3", kind="ytd")
    b = figure("m25", "10", "%", "m25", "2025FY", kind="ytd")
    assert calculate("difference", [a, b]).unit == "%p"
