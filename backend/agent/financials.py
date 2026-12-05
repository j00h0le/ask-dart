"""`get_financials`: DART's structured figures by company, period and account, each cited (task 6a.6).

The figures come from the `financials` table (ADR 0023): one basis per filing (consolidated), amounts in
won, three amount columns that each mean one thing. Rules (SPEC §10.3, ADR 0023):
- **Accounts** are matched by XBRL `account_id` first (names drift between years), then by name once
  normalised; an account in both the income statement and the comprehensive income statement comes
  from the `IS`, and from the `CIS` where a company files no `IS`. A bank has no revenue line: asking
  for it names the bank's own accounts (순이자이익, 순수수료이익) instead of guessing.
- **Periods** are the asked ones (`PeriodResolution.asked`): DART's structured figures keep no
  prior-year columns, so a report that stands in for another period would answer with its own year.
  A Q1, H1 or Q3 report gives the quarter alone and the year to date; an annual report the full year.
  Q2 is the half-year report's three months; Q4 and H2 are the year to date less the earlier report's
  (Q4 = FY − Q3, by `calculate`'s own op), with both inputs cited. A balance in any period is the
  balance at its end.
- **Citations:** each figure carries its source id through the figure map (ADR 0049): its statement
  table cell, or its `financials` line marked as DART data. A derived figure has no id of its own; it
  cites its inputs.
- **Missing** is said, never filled: no filing, a basis that isn't stored, an account the filing
  lacks, two lines answering one name.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any, Literal

from backend.agent.calculate import DERIVED, DERIVED_KIND, Calculation, DerivedKind, derive_period
from backend.agent.calculate import figure as calc_figure
from backend.agent.figure_map import FigureCitation, Kind, StatementFigure, map_figures, normal_label

MAX_COMPANIES = 5
MAX_PERIODS = 8
MAX_ACCOUNTS = 8
# figures read beside an asked account because answers state them with it: net income's share for the
# parent's owners (the gold answers for 순이익 give both); for revenue, the lines a bank reports instead
# (only the banks have them). Never reported missing when absent.
COMPANIONS: dict[str, tuple[str, ...]] = {
    "net_income": ("net_income_owners",),
    "revenue": ("net_interest_income", "net_fee_income"),
}
BASES = ("연결", "별도")
DEFAULT_BASIS = "연결"
PERIOD = re.compile(r"^((?:19|20)\d{2})(Q1|Q2|H1|Q3|Q4|H2|FY)$")
CORP_CODE = re.compile(r"^\d{8}$")
REPORTED = ("Q1", "H1", "Q3", "FY")  # periods with their own report
# a period inside a report: (the report whose end it shares, the earlier report its flows start after)
INCOME = ("IS", "CIS")
ANY_STATEMENT = ("IS", "CIS", "BS", "CF")  # never the 자본변동표: its columns are equity components

Measure = Literal["flow", "balance"]
Reason = Literal[
    "no_filing", "basis_not_stored", "no_account", "bank_account", "ambiguous_account", "not_derivable"
]


@dataclass(frozen=True)
class Account:
    """An account `get_financials` knows: XBRL ids tried in order, the statements it is read from in
    order, and names for rows DART gave no id."""

    key: str
    label: str  # Korean, for answers
    ids: tuple[str, ...]
    statements: tuple[str, ...]
    names: tuple[str, ...]
    measure: Measure | None = None  # None: by the row's statement (BS → balance)
    aliases: tuple[str, ...] = ()
    bank_hint: str = ""  # said when a bank has no such line
    additive: bool = True  # False: a period inside a report can't be found by subtracting (per share)


BANK_REVENUE = "금융회사는 매출액이 없습니다: 순이자이익(net_interest_income)과 순수수료이익(net_fee_income)"
CATALOG = (
    Account(
        key="revenue",
        label="매출액",
        ids=("ifrs-full_Revenue",),
        statements=INCOME,
        names=("매출액", "매출", "영업수익", "수익"),
        measure="flow",
        aliases=("sales", "매출수익"),
        bank_hint=BANK_REVENUE,
    ),
    Account(
        key="cost_of_sales",
        label="매출원가",
        ids=("ifrs-full_CostOfSales",),
        statements=INCOME,
        names=("매출원가",),
        measure="flow",
        aliases=("cost of sales", "cogs"),
    ),
    Account(
        key="gross_profit",
        label="매출총이익",
        ids=("ifrs-full_GrossProfit",),
        statements=INCOME,
        names=("매출총이익",),
        measure="flow",
        aliases=("gross profit",),
    ),
    Account(
        key="sga",
        label="판매비와관리비",
        ids=(
            "dart_TotalSellingGeneralAdministrativeExpenses",
            "ifrs-full_SellingGeneralAndAdministrativeExpense",
        ),
        statements=INCOME,
        names=("판매비와관리비", "판매비와일반관리비"),
        measure="flow",
        aliases=("판관비", "sg&a"),
    ),
    Account(
        key="operating_income",
        label="영업이익",
        ids=("dart_OperatingIncomeLoss", "ifrs-full_ProfitLossFromOperatingActivities"),
        statements=INCOME,
        names=("영업이익", "영업손익", "영업손실"),
        measure="flow",
        aliases=("operating income", "operating profit"),
    ),
    Account(
        key="profit_before_tax",
        label="법인세비용차감전순이익",
        ids=("ifrs-full_ProfitLossBeforeTax",),
        statements=INCOME,
        names=("법인세비용차감전순이익", "법인세차감전순이익"),
        measure="flow",
        aliases=("profit before tax", "세전이익"),
    ),
    Account(
        key="income_tax",
        label="법인세비용",
        ids=("ifrs-full_IncomeTaxExpenseContinuingOperations",),
        statements=INCOME,
        names=("법인세비용",),
        measure="flow",
        aliases=("income tax",),
    ),
    Account(
        key="net_income",
        label="당기순이익",
        ids=("ifrs-full_ProfitLoss",),
        statements=INCOME,
        names=("당기순이익", "당기순손실"),
        measure="flow",
        aliases=("net income", "net profit", "순이익"),
    ),
    Account(
        key="net_income_owners",
        label="지배기업 소유주지분 순이익",
        ids=("ifrs-full_ProfitLossAttributableToOwnersOfParent",),
        statements=INCOME,
        names=("지배기업의소유주에게귀속되는당기순이익", "지배기업소유주지분순이익"),
        measure="flow",
        aliases=(
            "지배기업주주지분순이익",
            "지배회사지분순이익",
            "net income to owners",
        ),
    ),
    Account(
        key="eps",
        label="기본주당이익",
        ids=("ifrs-full_BasicEarningsLossPerShare",),
        statements=INCOME,
        names=("기본주당이익", "기본주당순이익"),
        measure="flow",
        aliases=("basic eps", "주당순이익", "주당이익"),
        additive=False,
    ),
    Account(
        key="comprehensive_income",
        label="총포괄이익",
        ids=("ifrs-full_ComprehensiveIncome",),
        statements=("CIS",),
        names=("총포괄이익", "총포괄손익"),
        measure="flow",
        aliases=("comprehensive income",),
    ),
    Account(
        key="net_interest_income",
        label="순이자이익",
        ids=("ifrs-full_InterestRevenueExpense",),
        statements=INCOME,
        names=("순이자이익", "순이자손익"),
        measure="flow",
        aliases=("net interest income",),
    ),
    Account(
        key="net_fee_income",
        label="순수수료이익",
        ids=("ifrs-full_FeeAndCommissionIncomeExpense",),
        statements=INCOME,
        names=("순수수료이익", "순수수료손익"),
        measure="flow",
        aliases=("net fee income", "net fee and commission income"),
    ),
    Account(
        key="total_assets",
        label="자산총계",
        ids=("ifrs-full_Assets",),
        statements=("BS",),
        names=("자산총계",),
        measure="balance",
        aliases=("total assets", "총자산", "자산"),
    ),
    Account(
        key="current_assets",
        label="유동자산",
        ids=("ifrs-full_CurrentAssets",),
        statements=("BS",),
        names=("유동자산",),
        measure="balance",
        aliases=("current assets",),
    ),
    Account(
        key="inventories",
        label="재고자산",
        ids=("ifrs-full_Inventories",),
        statements=("BS",),
        names=("재고자산",),
        measure="balance",
        aliases=("inventory", "inventories"),
    ),
    Account(
        key="total_liabilities",
        label="부채총계",
        ids=("ifrs-full_Liabilities",),
        statements=("BS",),
        names=("부채총계",),
        measure="balance",
        aliases=("total liabilities", "총부채", "부채"),
    ),
    Account(
        key="current_liabilities",
        label="유동부채",
        ids=("ifrs-full_CurrentLiabilities",),
        statements=("BS",),
        names=("유동부채",),
        measure="balance",
        aliases=("current liabilities",),
    ),
    Account(
        key="total_equity",
        label="자본총계",
        ids=("ifrs-full_Equity",),
        statements=("BS",),
        names=("자본총계",),
        measure="balance",
        aliases=("total equity", "총자본", "자본"),
    ),
    Account(
        key="equity_owners",
        label="지배기업 소유주지분",
        ids=("ifrs-full_EquityAttributableToOwnersOfParent",),
        statements=("BS",),
        names=("지배기업의소유주에게귀속되는자본", "지배기업소유주지분자본"),
        measure="balance",
        aliases=("equity to owners",),
    ),
    Account(
        key="cash",
        label="현금및현금성자산",
        ids=("ifrs-full_CashAndCashEquivalents", "dart_CashAndCashEquivalentsAtEndOfPeriodCf"),
        statements=("BS", "CF"),
        names=("현금및현금성자산", "기말현금및현금성자산"),
        measure="balance",
        aliases=("cash", "cash and cash equivalents", "현금"),
    ),
    Account(
        key="operating_cash_flow",
        label="영업활동현금흐름",
        ids=("ifrs-full_CashFlowsFromUsedInOperatingActivities",),
        statements=("CF",),
        names=("영업활동현금흐름", "영업활동으로인한현금흐름"),
        measure="flow",
        aliases=("operating cash flow",),
    ),
    Account(
        key="investing_cash_flow",
        label="투자활동현금흐름",
        ids=("ifrs-full_CashFlowsFromUsedInInvestingActivities",),
        statements=("CF",),
        names=("투자활동현금흐름", "투자활동으로인한현금흐름"),
        measure="flow",
        aliases=("investing cash flow",),
    ),
    Account(
        key="financing_cash_flow",
        label="재무활동현금흐름",
        ids=("ifrs-full_CashFlowsFromUsedInFinancingActivities",),
        statements=("CF",),
        names=("재무활동현금흐름", "재무활동으로인한현금흐름"),
        measure="flow",
        aliases=("financing cash flow",),
    ),
)
ACCOUNTS: dict[str, Account] = {a.key: a for a in CATALOG}


def _key(text: str) -> str:
    return normal_label(text).lower().replace("_", "")


_BY_NAME: dict[str, str] = {}
for _a in ACCOUNTS.values():
    for _name in (_a.key, _a.label, *_a.names, *_a.aliases):
        _BY_NAME.setdefault(_key(_name), _a.key)


def resolve_account(text: str) -> Account:
    """A catalog account by its key or a common name; any other name is matched by itself."""
    if not text.strip():
        raise ValueError("an account name is empty")
    key = _BY_NAME.get(_key(text))
    if key:
        return ACCOUNTS[key]
    name = text.strip()
    return Account(name, name, (), ANY_STATEMENT, (name,))


# ---------- rows in, figures out ----------


@dataclass(frozen=True)
class FinancialRow:
    """One `financials` row (ADR 0023)."""

    rcept_no: str
    corp_code: str
    fiscal_year: int
    period: str  # Q1 | H1 | Q3 | FY
    basis: str
    statement: str
    line_no: int
    account_id: str | None
    account_name: str
    three_month: int | None
    ytd: int | None
    balance: int | None

    def amount(self, kind: Kind) -> int | None:
        return {"three_month": self.three_month, "ytd": self.ytd, "balance": self.balance}[kind]

    def statement_figure(self, kind: Kind) -> StatementFigure:
        amount = self.amount(kind)
        assert amount is not None
        return StatementFigure(
            self.rcept_no,
            self.basis,
            self.statement,
            self.account_name,
            amount,
            kind,
            self.line_no,
            self.account_id,
        )


@dataclass(frozen=True)
class Figure:
    """One amount for one company, period and account, in won (per-share figures: won per share)."""

    corp_code: str
    period: str  # as asked, e.g. "2026Q4"
    account: str  # the account's key (or the name asked)
    account_name: str  # as the filing names it
    statement: str
    basis: str
    kind: Kind | DerivedKind  # three_month | ytd | balance; six_month for a derived H2
    value: int
    per_share: bool
    citation: FigureCitation | None  # None for a derived figure: its inputs are cited
    formula: str | None = None  # a derived figure's, e.g. "2026FY ytd − 2026Q3 ytd"
    inputs: tuple[Figure, ...] = ()
    unit: str = "원"

    @property
    def source_id(self) -> str | None:
        return self.citation.source_id if self.citation else None


@dataclass(frozen=True)
class Missing:
    corp_code: str
    period: str
    account: str
    reason: Reason
    detail: str


@dataclass(frozen=True)
class FinancialsResult:
    figures: tuple[Figure, ...]
    missing: tuple[Missing, ...]


Loader = Callable[[Any, Sequence[str], Sequence[int]], list[FinancialRow]]
Citer = Callable[[Any, list[StatementFigure]], list[FigureCitation]]


class _Ambiguous(Exception):
    pass


def _find(rows: Sequence[FinancialRow], account: Account) -> FinancialRow | None:
    """The account's row in one filing: by XBRL id first (statement order within each id), then by
    normalised name. Two rows on one tier is ambiguous, never a pick."""
    for account_id in account.ids:
        for statement in account.statements:
            hits = [r for r in rows if r.statement == statement and r.account_id == account_id]
            if len(hits) > 1:
                raise _Ambiguous
            if hits:
                return hits[0]
    names = {normal_label(n) for n in account.names}
    for statement in account.statements:
        hits = [r for r in rows if r.statement == statement and normal_label(r.account_name) in names]
        if len(hits) > 1:
            raise _Ambiguous
        if hits:
            return hits[0]
    return None


def _is_bank(rows: Sequence[FinancialRow]) -> bool:
    return any(r.account_id == ACCOUNTS["net_interest_income"].ids[0] for r in rows)


def _measure(account: Account, row: FinancialRow) -> Measure:
    return account.measure or ("balance" if row.statement == "BS" else "flow")


def _kinds(row: FinancialRow, measure: Measure) -> list[Kind]:
    """The amounts a report gives for its own period: the quarter alone, then the year to date."""
    if measure == "balance":
        # cash a bank reports only in the cash flow statement sits in that row's ytd column
        return [k for k in ("balance", "ytd") if row.amount(k) is not None][:1]
    return [k for k in ("three_month", "ytd") if row.amount(k) is not None]


@dataclass
class _Plan:
    """What one (company, period, account) needs from the rows: figures to cite, or why it's missing."""

    corp_code: str
    period: str
    account: Account
    rows: list[tuple[FinancialRow, Kind]]  # direct: one figure each; derived: (end, prev) inputs
    derived: bool = False
    missing: Missing | None = None


def _plan(
    by_filing: dict[tuple[str, int, str], list[FinancialRow]],
    corp: str,
    label: str,
    account: Account,
    basis: str,
) -> _Plan:
    year, period = int(label[:4]), label[4:]
    report, prev = DERIVED.get(period, (period, None))

    def gone(reason: Reason, detail: str) -> _Plan:
        return _Plan(corp, label, account, [], missing=Missing(corp, label, account.key, reason, detail))

    def filing(p: str) -> list[FinancialRow] | None:
        return by_filing.get((corp, year, p))

    rows = filing(report)
    if rows is None:
        return gone("no_filing", f"{year}{report} 보고서가 코퍼스에 없습니다")
    rows = [r for r in rows if r.basis == basis]
    if not rows:
        return gone(
            "basis_not_stored", f"DART 구조화 재무데이터에는 {year}{report}의 {basis} 수치가 없습니다"
        )
    try:
        row = _find(rows, account)
    except _Ambiguous:
        return gone("ambiguous_account", f"'{account.key}'에 해당하는 줄이 둘 이상입니다")
    if row is None:
        if account.bank_hint and _is_bank(rows):
            return gone("bank_account", account.bank_hint)
        return gone("no_account", f"{year}{report} 재무제표에 '{account.label}' 계정이 없습니다")
    measure = _measure(account, row)
    if prev is None or measure == "balance":
        kinds = _kinds(row, measure)
        if period == "H1" and "ytd" in kinds:  # 상반기 is the six months; its Q2 alone is asked as Q2
            kinds = ["ytd"]
        return _Plan(corp, label, account, [(row, k) for k in kinds])
    if period == "Q2" and row.three_month is not None:
        return _Plan(corp, label, account, [(row, "three_month")])
    if not account.additive:
        return gone("not_derivable", f"'{account.label}'은 {label}을 누적 차감으로 구할 수 없습니다")
    earlier = filing(prev)
    if earlier is None:
        return gone(
            "no_filing",
            f"{label}은 {year}{report} 누적에서 {year}{prev} 누적을 빼야 하는데 "
            f"{year}{prev} 보고서가 코퍼스에 없습니다",
        )
    try:
        before = _find([r for r in earlier if r.basis == basis], account)
    except _Ambiguous:
        before = None
    if before is None or row.ytd is None or before.ytd is None:
        return gone("no_account", f"{year}{prev} 보고서에서 '{account.label}' 누적 금액을 찾지 못했습니다")
    return _Plan(corp, label, account, [(row, "ytd"), (before, "ytd")], derived=True)


def _period_label(row: FinancialRow) -> str:
    return f"{row.fiscal_year}{row.period}"


def _figure(plan: _Plan, row: FinancialRow, kind: Kind, cite: FigureCitation, period: str) -> Figure:
    amount = row.amount(kind)
    assert amount is not None
    per_share = "PerShare" in (row.account_id or "") or "주당" in row.account_name
    return Figure(
        plan.corp_code,
        period,
        plan.account.key,
        row.account_name,
        row.statement,
        row.basis,
        kind,
        amount,
        per_share,
        cite,
    )


def _derive(period: str, end: Figure, prev: Figure) -> Calculation:
    """A period inside a report, by `calculate.derive_period` (Q4 = FY − Q3, Q2 = H1 − Q1, H2 = FY − H1)."""
    unit = "원/주" if end.per_share else "원"
    inputs = []
    for f in (end, prev):
        assert f.source_id, "a report's own figure is always cited"
        label = f"{f.period} {f.kind}"
        inputs.append(calc_figure(f.source_id, f.value, unit, label, f.period, kind=f.kind, basis=f.basis))
    return derive_period(period, *inputs)


def _whole(value: Decimal) -> int:
    assert value == value.to_integral_value(), f"a difference of won amounts is whole: {value}"
    return int(value)


# ---------- the tool ----------

FINANCIAL_ROWS = """
select rcept_no, corp_code, fiscal_year, period, basis, statement, line_no, account_id, account_name,
       three_month_amount, ytd_amount, balance
from public.financials
where corp_code = any(%s) and fiscal_year = any(%s) and statement <> 'SCE'
order by corp_code, fiscal_year, period, line_no
"""


def load_rows(conn: Any, corp_codes: Sequence[str], years: Sequence[int]) -> list[FinancialRow]:
    """The companies' statement lines for those years (index `financials_company_year_period_idx`)."""
    return [
        FinancialRow(*r) for r in conn.execute(FINANCIAL_ROWS, (list(corp_codes), list(years))).fetchall()
    ]


def _unique(items: Sequence[str], what: str, cap: int) -> list[str]:
    if not items:
        raise ValueError(f"no {what} asked")
    if len(items) > cap:
        raise ValueError(f"at most {cap} {what} per call, got {len(items)}")
    return list(dict.fromkeys(items))


def get_financials(
    conn: Any,
    companies: Sequence[str],
    periods: Sequence[str],
    accounts: Sequence[str],
    basis: str | None = None,
    *,
    load: Loader | None = None,
    cite: Citer | None = None,
) -> FinancialsResult:
    """Figures for every company × period × account, in that order, each cited; what can't be found
    comes back in `missing` with the reason. `companies` are corp codes; `periods` are asked labels
    (`2025FY`, `2026Q3`, `2026Q2`, `2025Q4`, `2025H2`); `accounts` are catalog keys or names. An asked
    account's companions (`COMPANIONS`) come after the asked ones, and are left out silently when absent."""
    corps = _unique(companies, "companies", MAX_COMPANIES)
    labels = _unique(periods, "periods", MAX_PERIODS)
    asked = _unique(accounts, "accounts", MAX_ACCOUNTS)
    for c in corps:
        if not CORP_CODE.match(c):
            raise ValueError(f"not a corp code: {c!r}")
    for p in labels:
        if not PERIOD.match(p):
            raise ValueError(f"not a period label (e.g. 2025FY, 2026Q3): {p!r}")
    basis = basis or DEFAULT_BASIS
    if basis not in BASES:
        raise ValueError(f"basis must be one of {BASES}: {basis!r}")
    account_list = list({a.key: a for a in map(resolve_account, asked)}.values())
    asked_keys = {a.key for a in account_list}
    companions = [ACCOUNTS[k] for a in account_list for k in COMPANIONS.get(a.key, ()) if k not in asked_keys]
    account_list += list({a.key: a for a in companions}.values())
    extra = {a.key for a in companions}

    rows = (load or load_rows)(conn, corps, sorted({int(p[:4]) for p in labels}))
    by_filing: dict[tuple[str, int, str], list[FinancialRow]] = {}
    for r in rows:
        if r.statement != "SCE":
            by_filing.setdefault((r.corp_code, r.fiscal_year, r.period), []).append(r)

    plans = [_plan(by_filing, c, p, a, basis) for c in corps for p in labels for a in account_list]
    wanted = [(row, kind) for plan in plans for row, kind in plan.rows]
    citations = (cite or map_figures)(conn, [row.statement_figure(kind) for row, kind in wanted])
    cited = dict(zip(((row.rcept_no, row.line_no, kind) for row, kind in wanted), citations, strict=True))

    figures: list[Figure] = []
    for plan in plans:
        made = [
            _figure(plan, row, kind, cited[(row.rcept_no, row.line_no, kind)], _period_label(row))
            for row, kind in plan.rows
        ]
        if plan.derived:
            end, prev = made
            derived = _derive(plan.period, end, prev)
            figures.append(
                Figure(
                    plan.corp_code,
                    plan.period,
                    plan.account.key,
                    end.account_name,
                    end.statement,
                    end.basis,
                    DERIVED_KIND[plan.period[4:]],
                    _whole(derived.value),
                    end.per_share,
                    None,
                    derived.expression,
                    (end, prev),
                )
            )
        else:
            figures.extend(replace(f, period=plan.period) for f in made)
    missing = tuple(p.missing for p in plans if p.missing and p.account.key not in extra)
    return FinancialsResult(tuple(figures), missing)
