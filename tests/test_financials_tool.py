"""get_financials (task 6a.6): DART's structured figures by company, period and account, cited."""

from __future__ import annotations

import pytest

from backend.agent.figure_map import FigureCitation, StatementFigure
from backend.agent.financials import (
    ACCOUNTS,
    CATALOG,
    MAX_ACCOUNTS,
    MAX_COMPANIES,
    MAX_PERIODS,
    FinancialRow,
    _key,
    get_financials,
    resolve_account,
)

SAMSUNG, NAVER, KB = "00126380", "00266961", "00688996"


def row(
    corp: str,
    label: str,
    statement: str,
    account_id: str | None,
    name: str,
    *,
    ytd: int | None = None,
    three: int | None = None,
    balance: int | None = None,
    line: int = 1,
    basis: str = "연결",
) -> FinancialRow:
    year, period = int(label[:4]), label[4:]
    return FinancialRow(
        rcept_no=f"r{corp}{label}",
        corp_code=corp,
        fiscal_year=year,
        period=period,
        basis=basis,
        statement=statement,
        line_no=line,
        account_id=account_id,
        account_name=name,
        three_month=three,
        ytd=ytd,
        balance=balance,
    )


ROWS = [
    # Samsung files an IS and a CIS; profit sits in both and in the cash flow statement
    row(SAMSUNG, "2025FY", "IS", "ifrs-full_Revenue", "매출액", ytd=300_000, line=1),
    row(SAMSUNG, "2025FY", "IS", "dart_OperatingIncomeLoss", "영업이익", ytd=40_000, line=2),
    row(SAMSUNG, "2025FY", "IS", "ifrs-full_ProfitLoss", "당기순이익", ytd=35_000, line=3),
    row(SAMSUNG, "2025FY", "CIS", "ifrs-full_ProfitLoss", "당기순이익", ytd=35_000, line=10),
    row(SAMSUNG, "2025FY", "CF", "ifrs-full_ProfitLoss", "당기순이익", ytd=35_000, line=20),
    row(SAMSUNG, "2025FY", "BS", "ifrs-full_Assets", "자산총계", balance=500_000, line=30),
    row(SAMSUNG, "2025FY", "BS", None, "현금및현금성자산", balance=50_000, line=31),
    row(SAMSUNG, "2025FY", "IS", "ifrs-full_BasicEarningsLossPerShare", "기본주당이익", ytd=5_000, line=4),
    row(SAMSUNG, "2026H1", "IS", "ifrs-full_Revenue", "매출액", three=171_500, ytd=305_400, line=1),
    row(SAMSUNG, "2026Q3", "IS", "ifrs-full_Revenue", "매출액", three=90_000, ytd=395_400, line=1),
    row(SAMSUNG, "2026FY", "IS", "ifrs-full_Revenue", "매출액", ytd=500_000, line=1),
    # NAVER has no IS: revenue is in the CIS under another name
    row(NAVER, "2025FY", "CIS", "ifrs-full_Revenue", "영업수익", ytd=10_000, line=1),
    # KB금융, a bank: no revenue line, operating income under the IFRS id, net interest income
    row(KB, "2025FY", "CIS", "ifrs-full_InterestRevenueExpense", "순이자손익", ytd=12_000, line=1),
    row(KB, "2025FY", "CIS", "ifrs-full_ProfitLossFromOperatingActivities", "영업이익", ytd=7_000, line=2),
]


def load(rows=ROWS):
    def _load(conn, corp_codes, years):
        return [r for r in rows if r.corp_code in corp_codes and r.fiscal_year in years]

    return _load


def cite_all(conn, figures: list[StatementFigure]) -> list[FigureCitation]:
    """Every figure mapped to a made-up cell, so the citation passes through."""
    return [
        FigureCitation(
            f.rcept_no,
            ("III. 재무에 관한 사항", "2. 연결재무제표"),
            f.line_no,
            f.kind,
            chunk_index=7,
            row_index=f.line_no,
            column_index=0,
            shown_value=abs(f.amount),
            unit="원",
        )
        for f in figures
    ]


def ask(companies, periods, accounts, basis=None, rows=ROWS):
    return get_financials(None, companies, periods, accounts, basis, load=load(rows), cite=cite_all)


def values(result):
    return [(f.corp_code, f.period, f.account, f.kind, f.value) for f in result.figures]


# ---- accounts -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("revenue", "revenue"),
        ("매출액", "revenue"),
        ("매출", "revenue"),
        ("영업수익", "revenue"),
        ("영업이익", "operating_income"),
        ("당기순이익", "net_income"),
        ("순이자이익", "net_interest_income"),
        ("자산총계", "total_assets"),
        ("Operating income", "operating_income"),
    ],
)
def test_an_account_is_read_by_its_key_or_a_common_name(text, key):
    assert resolve_account(text).key == key


def test_an_unknown_account_name_is_kept_for_matching_by_name():
    account = resolve_account("선급비용")
    assert (account.key, account.ids, account.names) == ("선급비용", (), ("선급비용",))


def test_every_catalog_account_names_an_xbrl_id_and_a_statement():
    assert all(a.ids and a.statements for a in ACCOUNTS.values())


# ---- the rules ----------------------------------------------------------------


def test_an_annual_flow_is_the_full_year_with_its_citation():
    result = ask([SAMSUNG], ["2025FY"], ["매출액"])
    (f,) = result.figures
    assert (f.value, f.kind, f.statement, f.unit, f.account_name) == (300_000, "ytd", "IS", "원", "매출액")
    assert f.source_id == f"r{SAMSUNG}2025FY#7:r1c0" and f.citation.mapped
    assert result.missing == ()


def test_net_income_comes_with_the_parent_owners_share_after_it():
    owners = row(
        SAMSUNG,
        "2025FY",
        "IS",
        "ifrs-full_ProfitLossAttributableToOwnersOfParent",
        "지배기업 소유주지분",
        ytd=34_000,
        line=5,
    )

    result = ask([SAMSUNG], ["2025FY"], ["당기순이익"], rows=[*ROWS, owners])

    assert [(f.account, f.value) for f in result.figures] == [
        ("net_income", 35_000),
        ("net_income_owners", 34_000),
    ]
    assert result.missing == ()


def test_an_absent_companion_is_never_reported_missing():
    result = ask([SAMSUNG], ["2025FY"], ["당기순이익"])

    assert [f.account for f in result.figures] == ["net_income"] and result.missing == ()


def test_a_companion_asked_for_itself_is_reported_missing_as_usual():
    result = ask([SAMSUNG], ["2025FY"], ["당기순이익", "net_income_owners"])

    assert [m.account for m in result.missing] == ["net_income_owners"]


def test_the_account_id_wins_over_the_name():
    rows = [*ROWS, row(SAMSUNG, "2025FY", "IS", "dart_Other", "매출액", ytd=1, line=9)]
    assert values(ask([SAMSUNG], ["2025FY"], ["revenue"], rows=rows)) == [
        (SAMSUNG, "2025FY", "revenue", "ytd", 300_000)
    ]


def test_the_name_is_the_fallback_when_dart_gave_no_id():
    assert values(ask([SAMSUNG], ["2025FY"], ["cash"])) == [(SAMSUNG, "2025FY", "cash", "balance", 50_000)]


def test_a_line_in_both_statements_comes_from_the_income_statement():
    (f,) = ask([SAMSUNG], ["2025FY"], ["net_income"]).figures
    assert f.statement == "IS"


def test_the_comprehensive_income_statement_serves_a_company_without_an_is():
    (f,) = ask([NAVER], ["2025FY"], ["매출액"]).figures
    assert (f.value, f.statement, f.account_name) == (10_000, "CIS", "영업수익")


def test_a_banks_revenue_is_missing_with_its_own_accounts_named():
    result = ask([KB], ["2025FY"], ["revenue"])
    assert [f.account for f in result.figures] == ["net_interest_income"]  # never a revenue figure
    (m,) = result.missing
    assert (m.reason, m.corp_code, m.period) == ("bank_account", KB, "2025FY")
    assert "순이자이익" in m.detail


def test_a_banks_revenue_comes_with_the_accounts_it_reports_instead():
    result = ask([KB], ["2025FY"], ["revenue"])

    assert values(result) == [(KB, "2025FY", "net_interest_income", "ytd", 12_000)]  # no fee line on file
    assert [m.reason for m in result.missing] == ["bank_account"]


def test_a_company_with_revenue_gets_no_bank_accounts_beside_it():
    result = ask([SAMSUNG], ["2025FY"], ["revenue"])

    assert [f.account for f in result.figures] == ["revenue"] and result.missing == ()


def test_a_banks_own_accounts_are_found():
    assert values(ask([KB], ["2025FY"], ["순이자이익", "영업이익"])) == [
        (KB, "2025FY", "net_interest_income", "ytd", 12_000),
        (KB, "2025FY", "operating_income", "ytd", 7_000),
    ]


def test_a_quarterly_report_gives_the_quarter_alone_and_the_year_to_date():
    assert values(ask([SAMSUNG], ["2026Q3"], ["revenue"])) == [
        (SAMSUNG, "2026Q3", "revenue", "three_month", 90_000),
        (SAMSUNG, "2026Q3", "revenue", "ytd", 395_400),
    ]


def test_the_first_half_is_the_six_months_alone():
    # its Q2 three months, labelled 2026H1, could be cited as the half (review, checkpoint 6a)
    assert values(ask([SAMSUNG], ["2026H1"], ["revenue"])) == [(SAMSUNG, "2026H1", "revenue", "ytd", 305_400)]
    assert values(ask([SAMSUNG], ["2026Q2", "2026H1"], ["revenue"])) == [
        (SAMSUNG, "2026Q2", "revenue", "three_month", 171_500),
        (SAMSUNG, "2026H1", "revenue", "ytd", 305_400),
    ]


def test_q2_is_the_half_year_reports_three_months():
    assert values(ask([SAMSUNG], ["2026Q2"], ["revenue"])) == [
        (SAMSUNG, "2026Q2", "revenue", "three_month", 171_500)
    ]


def test_q4_is_the_year_less_its_first_three_quarters_with_both_inputs_cited():
    (f,) = ask([SAMSUNG], ["2026Q4"], ["revenue"]).figures
    assert (f.period, f.kind, f.value) == ("2026Q4", "three_month", 500_000 - 395_400)
    assert f.source_id is None and f.formula == "2026FY ytd − 2026Q3 ytd"
    assert [i.period for i in f.inputs] == ["2026FY", "2026Q3"]
    assert all(i.citation.mapped for i in f.inputs)


def test_h2_is_the_year_less_its_first_half():
    (f,) = ask([SAMSUNG], ["2026H2"], ["revenue"]).figures
    assert (f.kind, f.value, f.formula) == ("six_month", 500_000 - 305_400, "2026FY ytd − 2026H1 ytd")
    assert f.account == "revenue"


def test_q4_without_the_years_q3_report_is_missing_not_the_annual_figure():
    result = ask([SAMSUNG], ["2025Q4"], ["revenue"])
    assert result.figures == ()
    assert [(m.reason, m.period) for m in result.missing] == [("no_filing", "2025Q4")]
    assert "2025Q3" in result.missing[0].detail


def test_a_balance_sheet_line_is_the_period_end_balance():
    assert values(ask([SAMSUNG], ["2025FY"], ["total_assets"])) == [
        (SAMSUNG, "2025FY", "total_assets", "balance", 500_000)
    ]


def test_a_derived_quarters_balance_is_the_balance_at_its_end():
    rows = [*ROWS, row(SAMSUNG, "2026FY", "BS", "ifrs-full_Assets", "자산총계", balance=600_000, line=30)]
    (f,) = ask([SAMSUNG], ["2026Q4"], ["total_assets"], rows=rows).figures
    assert (f.period, f.kind, f.value, f.formula) == ("2026Q4", "balance", 600_000, None)
    assert f.source_id == f"r{SAMSUNG}2026FY#7:r30c0"


def test_a_derived_quarters_cash_flow_is_the_difference_of_year_to_date_flows():
    rows = [
        *ROWS,
        row(
            SAMSUNG,
            "2026FY",
            "CF",
            "ifrs-full_CashFlowsFromUsedInOperatingActivities",
            "영업활동현금흐름",
            ytd=80,
            line=60,
        ),
        row(
            SAMSUNG,
            "2026Q3",
            "CF",
            "ifrs-full_CashFlowsFromUsedInOperatingActivities",
            "영업활동현금흐름",
            ytd=50,
            line=60,
        ),
    ]
    (f,) = ask([SAMSUNG], ["2026Q4"], ["operating_cash_flow"], rows=rows).figures
    assert (f.kind, f.value) == ("three_month", 30)


def test_cash_is_a_balance_even_where_a_bank_reports_it_in_the_cash_flow_statement():
    rows = [
        row(
            KB, "2026FY", "CF", "ifrs-full_CashAndCashEquivalents", "기말 현금 및 현금성자산", ytd=9, line=92
        ),
        row(
            KB, "2026Q3", "CF", "ifrs-full_CashAndCashEquivalents", "기말 현금 및 현금성자산", ytd=5, line=92
        ),
    ]
    (f,) = ask([KB], ["2026Q4"], ["cash"], rows=rows).figures
    assert (f.value, f.formula) == (9, None)


def test_per_share_figures_say_so():
    (f,) = ask([SAMSUNG], ["2025FY"], ["eps"]).figures
    assert (f.value, f.per_share) == (5_000, True)


def test_several_companies_periods_and_accounts_in_one_call_in_request_order():
    result = ask([NAVER, SAMSUNG], ["2025FY", "2026H1"], ["revenue"])
    assert [(f.corp_code, f.period, f.kind) for f in result.figures] == [
        (NAVER, "2025FY", "ytd"),
        (SAMSUNG, "2025FY", "ytd"),
        (SAMSUNG, "2026H1", "ytd"),
    ]
    assert [(m.corp_code, m.period, m.reason) for m in result.missing] == [(NAVER, "2026H1", "no_filing")]


def test_a_period_without_a_filing_is_missing():
    (m,) = ask([SAMSUNG], ["2024FY"], ["revenue"]).missing
    assert (m.reason, m.period) == ("no_filing", "2024FY")


def test_an_account_the_filing_lacks_is_missing():
    (m,) = ask([SAMSUNG], ["2025FY"], ["재고자산"]).missing
    assert (m.reason, m.account) == ("no_account", "inventories")


def test_two_rows_answering_one_name_are_ambiguous_never_picked():
    rows = [
        *ROWS,
        row(SAMSUNG, "2025FY", "BS", None, "기타", balance=1, line=40),
        row(SAMSUNG, "2025FY", "BS", None, "기타", balance=2, line=41),
    ]
    (m,) = ask([SAMSUNG], ["2025FY"], ["기타"], rows=rows).missing
    assert m.reason == "ambiguous_account"


def test_separate_figures_are_missing_where_only_consolidated_ones_are_stored():
    """ADR 0023 keeps one basis per filing (num-008)."""
    result = ask([SAMSUNG], ["2025FY"], ["revenue"], basis="별도")
    assert result.figures == ()
    assert result.missing[0].reason == "basis_not_stored"


def test_the_default_basis_is_consolidated():
    (f,) = ask([SAMSUNG], ["2025FY"], ["revenue"]).figures
    assert f.basis == "연결"


def test_the_equity_statement_is_never_read():
    rows = [*ROWS, row(SAMSUNG, "2025FY", "SCE", "ifrs-full_Equity", "자본총계", ytd=9, line=50)]
    (m,) = ask([SAMSUNG], ["2025FY"], ["total_equity"], rows=rows).missing
    assert m.reason == "no_account"


def test_a_figure_without_a_matching_cell_keeps_its_fallback_citation():
    def fallback(conn, figures):
        return [
            FigureCitation(
                f.rcept_no, ("III. 재무에 관한 사항", "2. 연결재무제표"), f.line_no, f.kind, reason="no_match"
            )
            for f in figures
        ]

    result = get_financials(None, [SAMSUNG], ["2025FY"], ["revenue"], load=load(), cite=fallback)
    (f,) = result.figures
    assert f.source_id == f"r{SAMSUNG}2025FY#fin1:ytd" and f.citation.source == "dart_structured_data"


# ---- input checks ---------------------------------------------------------------


@pytest.mark.parametrize("period", ["2025", "FY2025", "2025Q5", "25FY", ""])
def test_a_malformed_period_is_refused(period):
    with pytest.raises(ValueError, match="period"):
        ask([SAMSUNG], [period], ["revenue"])


def test_an_unknown_basis_is_refused():
    with pytest.raises(ValueError, match="basis"):
        ask([SAMSUNG], ["2025FY"], ["revenue"], basis="개별")


@pytest.mark.parametrize(
    ("companies", "periods", "accounts"),
    [
        ([SAMSUNG] * (MAX_COMPANIES + 1), ["2025FY"], ["revenue"]),
        ([SAMSUNG], ["2025FY"] * (MAX_PERIODS + 1), ["revenue"]),
        ([SAMSUNG], ["2025FY"], ["revenue"] * (MAX_ACCOUNTS + 1)),
        ([], ["2025FY"], ["revenue"]),
        ([SAMSUNG], [], ["revenue"]),
        ([SAMSUNG], ["2025FY"], [" "]),
    ],
)
def test_a_request_outside_the_caps_is_refused(companies, periods, accounts):
    with pytest.raises(ValueError):
        ask(companies, periods, accounts)


def test_repeated_requests_are_answered_once():
    assert len(ask([SAMSUNG, SAMSUNG], ["2025FY", "2025FY"], ["revenue", "매출액"]).figures) == 1


# ---- periods the corpus can't serve -------------------------------------------


def test_2022_is_missing_since_structured_figures_keep_no_earlier_columns():
    """The resolver reads 2022 text from the 2023 report; the tool is asked for 2022 itself."""
    result = ask([SAMSUNG], ["2022FY"], ["revenue"])
    assert [(m.period, m.reason) for m in result.missing] == [("2022FY", "no_filing")]


def test_no_name_points_to_two_catalog_accounts():
    owners: dict[str, str] = {}
    for a in CATALOG:
        for name in {a.key, a.label, *a.names, *a.aliases}:
            assert owners.setdefault(_key(name), a.key) == a.key, name


def test_per_share_figures_are_never_derived_by_subtraction():
    """Q4 EPS isn't FY − Q3: the share count changes through the year."""
    rows = [
        row(SAMSUNG, "2026FY", "IS", "ifrs-full_BasicEarningsLossPerShare", "기본주당이익", ytd=9, line=4),
        row(SAMSUNG, "2026Q3", "IS", "ifrs-full_BasicEarningsLossPerShare", "기본주당이익", ytd=6, line=4),
    ]
    result = ask([SAMSUNG], ["2026Q4"], ["eps"], rows=rows)
    assert result.figures == () and result.missing[0].reason == "not_derivable"


# ---- the local database ------------------------------------------------------------


@pytest.fixture(scope="module")
def db():
    from backend.ingest import store

    with store.connect() as conn:
        codes = dict(conn.execute("select distinct company, corp_code from public.filings").fetchall())
        yield conn, codes


@pytest.mark.integration
def test_every_catalog_id_is_used_by_some_corpus_filing(db):
    conn, _ = db
    used = {r[0] for r in conn.execute("select distinct account_id from public.financials").fetchall()}
    assert {i for a in ACCOUNTS.values() for i in a.ids} <= used


@pytest.mark.integration
def test_samsungs_half_year_revenue_is_the_quarter_and_the_half(db):
    """ADR 0023's check: Samsung 2026 H1 revenue 171.5조 for Q2 alone, 305.4조 for the half."""
    conn, codes = db
    result = get_financials(conn, [codes["삼성전자"]], ["2026Q2", "2026H1"], ["매출액"])
    three, ytd = result.figures
    assert (three.kind, round(three.value / 10**12, 1)) == ("three_month", 171.5)
    assert (ytd.kind, round(ytd.value / 10**12, 1)) == ("ytd", 305.4)
    assert three.statement == "IS" and three.citation.mapped and ytd.citation.mapped


@pytest.mark.integration
def test_a_company_without_an_is_and_a_bank_through_the_database(db):
    conn, codes = db
    result = get_financials(
        conn, [codes["NAVER"], codes["KB금융"]], ["2025FY"], ["revenue", "operating_income"]
    )
    found = {(f.corp_code, f.account): f for f in result.figures}
    assert found[(codes["NAVER"], "revenue")].statement == "CIS"
    assert found[(codes["KB금융"], "operating_income")].value > 0
    assert [(m.corp_code, m.reason) for m in result.missing] == [(codes["KB금융"], "bank_account")]


@pytest.mark.integration
def test_every_company_has_the_core_lines_for_its_latest_annual_report(db):
    """Revenue (or net interest income for a bank), operating income, net income, assets, cash."""
    conn, codes = db
    misses = []
    corps = sorted(set(codes.values()))
    for start in range(0, len(corps), MAX_COMPANIES):
        batch = corps[start : start + MAX_COMPANIES]
        result = get_financials(
            conn, batch, ["2025FY"], ["revenue", "operating_income", "net_income", "total_assets", "cash"]
        )
        misses += [(m.corp_code, m.account, m.reason) for m in result.missing if m.reason != "bank_account"]
        banks = {m.corp_code for m in result.missing if m.reason == "bank_account"}
        if banks:
            nii = get_financials(conn, sorted(banks), ["2025FY"], ["net_interest_income"])
            assert not nii.missing and all(f.value > 0 for f in nii.figures)
    assert misses == []


@pytest.mark.integration
def test_most_figures_cite_a_table_cell(db):
    conn, codes = db
    result = get_financials(
        conn,
        [codes["삼성전자"], codes["현대자동차"]],
        ["2025FY", "2026Q3"],
        ["revenue", "net_income", "total_assets"],
    )
    mapped = [f for f in result.figures if f.citation.mapped]
    assert len(result.figures) >= 12 and len(mapped) / len(result.figures) >= 0.9


def test_a_per_share_q4_is_a_difference_of_per_share_figures_not_the_won_only_q4_op():
    from backend.agent.financials import Figure, _derive

    def eps(period: str, value: int, line: int) -> Figure:
        cite = FigureCitation(f"r{period}", ("재무제표",), line, "ytd")
        return Figure(SAMSUNG, period, "x", "주당배당금", "IS", "연결", "ytd", value, True, cite)

    c = _derive("2026Q4", eps("2026FY", 1_000, 1), eps("2026Q3", 700, 2))
    assert (c.op, c.value, c.unit, c.expression) == ("difference", 300, "원/주", "2026FY ytd − 2026Q3 ytd")
    assert (c.period, c.kind) == ("2026Q4", "three_month")
