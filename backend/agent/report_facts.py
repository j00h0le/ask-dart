"""Report facts for the research loop (task 6b.10e, ADR 0068, 0072): DART's DS002 / DS005 facts stored in
`report_facts`, read for one company and item, each with a source id of its own, a citation, a figure
for the ledger and a line the models read.

    facts = fetch(conn, corp_code, "empSttus", periods=("2025FY",))      # DS002: per regular report
    facts = fetch(conn, corp_code, "tsstkAqDecsn", date_range=(a, b))    # DS005: by filing date
    reg.add(source(f, company)); ledger.add(operand(f, company)); line(f, company, latest=...)

Rules:
- **One source id per fact, from its natural key** (ADR 0072 decision 2): `rcept_no#<item code><row
  number>:<DART field>`, the derived headcount `rcept_no#empt:sm`. The field is DART's own (ASCII) name
  for the stored Korean key (`ingest.report_facts.field_name`), so the id holds no space or Korean and the
  citation repair rules leave it alone.
- **A fact's period is the one its value is for:** the filing's period, except a dividend's 전기 and
  전전기, which are the one and two years before (the number check reads the year a claim names against
  it). An event fact has none: it is dated by its filing.
- **Figures for the number check:** a fact with a unit goes in the ledger as a figure (`명`, `주`, `%`,
  money; a dividend row about 주당 amounts in 원/주), so verify holds a claim citing it to its value;
  `년` (tenure) and text stay out. Pay and dividend amounts and treasury flows are flows over the period
  (kind `ytd`), the rest balances on the base date.
- **Events newest first, the latest named by code:** DS005 facts come newest decision first (so a size
  cap drops the oldest), each line names its filing (a correction says so), and the filings on the
  latest date among those shown are marked latest, so "the latest decision" is never the model's guess.
- **Text values are capped** at `MAX_TEXT_CHARS` (a key audit matter runs to 1,000 characters).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Literal, get_args

from backend.agent.calculate import MONEY, Operand
from backend.agent.calculate import figure as calc_figure
from backend.agent.citations import Source
from backend.agent.generate import show_amount
from backend.ingest.dart_client import DS002_ENDPOINTS, DS005_ENDPOINTS
from backend.ingest.report_facts import EVENT_LABELS, field_name

MAX_TEXT_CHARS = 500
TRIMMED = "…(trimmed)"

# What the model names (the tool's enum)
ItemName = Literal[
    "직원 현황",
    "최대주주 현황",
    "배당",
    "주식의 총수",
    "자기주식 취득 및 처분",
    "회계감사인",
    "자기주식 취득 결정",
    "자기주식취득 신탁계약 체결 결정",
    "자기주식취득 신탁계약 해지 결정",
    "자기주식 처분 결정",
    "유상증자 결정",
    "회사합병 결정",
]
# ... → DART's endpoint. DS002 first, then DS005.
ITEMS: dict[str, str] = {
    "직원 현황": "empSttus",
    "최대주주 현황": "hyslrSttus",
    "배당": "alotMatter",
    "주식의 총수": "stockTotqySttus",
    "자기주식 취득 및 처분": "tesstkAcqsDspsSttus",
    "회계감사인": "accnutAdtorNmNdAdtOpinion",
    **{label: item for item, label in EVENT_LABELS.items()},
}
LABELS = {item: label for label, item in ITEMS.items()}
# The item's part of a source id: short, ASCII, never "fin" or a digit (other ids' shapes)
CODES = {
    "empSttus": "emp",
    "hyslrSttus": "holder",
    "alotMatter": "div",
    "stockTotqySttus": "stock",
    "tesstkAcqsDspsSttus": "treasury",
    "accnutAdtorNmNdAdtOpinion": "audit",
    "tsstkAqDecsn": "buyback",
    "tsstkAqTrctrCnsDecsn": "trust",
    "tsstkAqTrctrCcDecsn": "trustend",
    "tsstkDpDecsn": "disposal",
    "piicDecsn": "rights",
    "cmpMgDecsn": "merger",
}
# The item's standard section in a regular report (as the corpus's own section paths spell it); an
# event's is its filing's title.
SECTIONS: dict[str, tuple[str, ...]] = {
    "empSttus": ("VIII. 임원 및 직원 등에 관한 사항", "1. 임원 및 직원 등의 현황"),
    "hyslrSttus": ("VII. 주주에 관한 사항",),
    "alotMatter": ("III. 재무에 관한 사항", "6. 배당에 관한 사항"),
    "stockTotqySttus": ("I. 회사의 개요", "4. 주식의 총수 등"),
    "tesstkAcqsDspsSttus": ("I. 회사의 개요", "4. 주식의 총수 등"),
    "accnutAdtorNmNdAdtOpinion": ("V. 회계감사인의 감사의견 등", "1. 외부감사에 관한 사항"),
    **{item: (label,) for item, label in EVENT_LABELS.items()},
}
assert set(get_args(ItemName)) == set(ITEMS)
assert set(ITEMS.values()) == DS002_ENDPOINTS | DS005_ENDPOINTS == set(CODES) == set(SECTIONS)

DECISION_KEYS = frozenset({"취득결정일", "처분결정일", "이사회결의일(결정일)", "이사회결의일"})
TOTAL_ROWS = frozenset({"계", "합계", "총계", "소계"})
_DATE = re.compile(r"((?:19|20)\d{2})\D{1,3}(\d{1,2})\D{1,3}(\d{1,2})")
_EARLIER = {"전기": 1, "전전기": 2}  # a dividend's earlier columns: years before the filing's
_FLOWS = frozenset({"취득", "처분", "소각"})  # treasury-share movements over the period


@dataclass(frozen=True)
class ReportFact:
    """One stored fact, as the tool returns it."""

    rcept_no: str
    corp_code: str
    report_name: str
    item: str
    row_no: int
    derived: bool
    row_label: str
    key: str
    value: Decimal | None  # a number, with `unit`
    text: str | None  # or text
    unit: str | None
    fiscal_year: int | None  # DS002
    period: str | None  # DS002: Q1 | H1 | Q3 | FY
    base_date: date | None  # DS002
    filing_date: date | None  # DS005

    @property
    def event(self) -> bool:
        return self.item in DS005_ENDPOINTS

    @property
    def field(self) -> str:
        return field_name(self.item, self.key, derived=self.derived)

    @property
    def source_id(self) -> str:
        row = "t" if self.derived else str(self.row_no)
        return f"{self.rcept_no}#{CODES[self.item]}{row}:{self.field}"

    @property
    def report_period(self) -> str | None:
        """The filing's period label (2025FY); None for an event filing."""
        return f"{self.fiscal_year}{self.period}" if self.fiscal_year and self.period else None

    @property
    def value_period(self) -> str | None:
        """The period the value is for: a dividend's 전기 is the year before the filing's, an opening
        (기초) value the previous year's end."""
        if self.fiscal_year is None or self.period is None:
            return None
        if self.key.startswith("기초"):  # an opening value: the previous year's end
            return f"{self.fiscal_year - 1}FY"
        back = _EARLIER.get(self.key, 0) if self.item == "alotMatter" else 0
        return f"{self.fiscal_year - back}FY" if back else self.report_period

    @property
    def per_share(self) -> bool:
        """A 원 value per share: a dividend row about 주당 amounts, an event's share price or par value."""
        return self.unit == "원" and (
            "주당" in self.row_label or "주당" in self.key or "주식가격" in self.key
        )

    @property
    def ledger_unit(self) -> str | None:
        """The unit the ledger holds it in; None keeps it out (text, 년)."""
        if self.value is None or self.unit in (None, "년"):
            return None
        return "원/주" if self.per_share else self.unit

    @property
    def kind(self) -> str:
        flow = self.item == "alotMatter" or "급여" in self.key or self.key in _FLOWS
        return "ytd" if flow else "balance"

    @property
    def label(self) -> str:
        """Item, row and key, as the line and the citation name the fact."""
        parts = (LABELS[self.item], self.row_label, self.key)
        return " · ".join(dict.fromkeys(parts))  # an event row's label is its item's name


FACT_ROWS = """
select rf.rcept_no, rf.corp_code, f.report_name, rf.item, rf.row_no, rf.derived, rf.row_label, rf.key,
       rf.value_num, rf.value_text, rf.unit, rf.fiscal_year, rf.period, rf.base_date, rf.filing_date
from public.report_facts rf
join public.filings f using (rcept_no)
where rf.corp_code = %(corp)s and rf.item = %(item)s
  and (%(any_period)s or (rf.fiscal_year::text || rf.period) = any(%(periods)s))
  and (%(start)s::date is null or rf.filing_date between %(start)s and %(end)s)
  and (%(any_filing)s or rf.rcept_no = any(%(rcept_nos)s))
order by rf.filing_date desc nulls first, rf.base_date, rf.rcept_no desc, rf.derived desc, rf.row_no, rf.id
"""
# With no period named: the latest stored regular report holding the item
LATEST_REPORT = """
select rf.fiscal_year::text || rf.period
from public.report_facts rf
where rf.corp_code = %(corp)s and rf.item = %(item)s
  and (%(any_filing)s or rf.rcept_no = any(%(rcept_nos)s))
order by rf.base_date desc, rf.rcept_no desc
limit 1
"""


def fetch(
    conn: Any,
    corp_code: str,
    item: str,
    *,
    periods: Sequence[str] = (),
    date_range: tuple[date, date] | None = None,
    rcept_nos: Sequence[str] = (),
) -> list[ReportFact]:
    """The company's stored facts for one item: a DS002 item for these report periods (none: the latest
    report holding it), a DS005 item filed in `date_range` (none: every one); `rcept_nos` narrows to
    those filings (the eval's corpus snapshot)."""
    if item not in CODES:
        raise ValueError(f"not a report-facts item: {item!r}")
    args: dict[str, Any] = {
        "corp": corp_code,
        "item": item,
        "any_filing": not rcept_nos,
        "rcept_nos": list(rcept_nos),
        "start": date_range[0] if date_range and item in DS005_ENDPOINTS else None,
        "end": date_range[1] if date_range and item in DS005_ENDPOINTS else None,
    }
    wanted = list(periods) if item in DS002_ENDPOINTS else []
    if item in DS002_ENDPOINTS and not wanted:
        latest = conn.execute(LATEST_REPORT, args).fetchone()
        if latest is None:
            return []
        wanted = [latest[0]]
    rows = conn.execute(FACT_ROWS, {**args, "any_period": not wanted, "periods": wanted}).fetchall()
    return [ReportFact(*r) for r in rows]


def decided(facts: Sequence[ReportFact]) -> dict[str, date]:
    """Each event filing's decision date: its 결정일 / 이사회결의일 fact where DART gives one, else its
    filing date (a correction filed long after keeps its decision's date)."""
    out: dict[str, date] = {}
    for f in facts:
        if f.event and f.filing_date is not None:
            out.setdefault(f.rcept_no, f.filing_date)
    for f in facts:
        if f.event and f.key in DECISION_KEYS and (day := _date(f.text)):
            out[f.rcept_no] = day
    return out


def latest_filings(facts: Sequence[ReportFact]) -> set[str]:
    """The latest event decisions among `facts`, per company and item, by decision date: every filing
    of the latest date (two decisions of one day, or a decision and its correction, are both latest;
    which came first is not code's to guess)."""
    days = decided(facts)
    best: dict[tuple[str, str], date] = {}
    for f in facts:
        if f.rcept_no in days:
            key = (f.corp_code, f.item)
            best[key] = max(best.get(key, days[f.rcept_no]), days[f.rcept_no])
    return {
        f.rcept_no for f in facts if f.rcept_no in days and days[f.rcept_no] == best[(f.corp_code, f.item)]
    }


def ordered(facts: Sequence[ReportFact]) -> list[ReportFact]:
    """In the order a size cap should cut: event filings newest decision first (on a tie the later
    receipt, so a correction before its original), each filing's decision-date row first so a cut filing
    keeps its date; a regular report's derived and total rows (계, 합계, 성별합계, 총계 / 총계) first."""
    days = decided(facts)
    if days:
        return sorted(
            facts,
            key=lambda f: (
                (-days[f.rcept_no].toordinal(), -int(f.rcept_no), f.key not in DECISION_KEYS)
                if f.rcept_no in days
                else (0, 0, True)
            ),
        )
    return sorted(facts, key=lambda f: not (f.derived or _total(f.row_label)))


def _total(label: str) -> bool:
    parts = label.split(" · ")[0].replace(" ", "").split("/")
    return all(p in TOTAL_ROWS or p.endswith("합계") for p in parts)


def _date(text: str | None) -> date | None:
    m = _DATE.search(text or "")
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def show_value(f: ReportFact, *, english: bool = False) -> str:
    """The value as an answer writes it: money in 조원 or 억원 (from 백만원 too), counts with their unit."""
    if f.value is None:
        text = _one_line(f.text or "")
        return text if len(text) <= MAX_TEXT_CHARS else text[: MAX_TEXT_CHARS - len(TRIMMED)] + TRIMMED
    if f.unit == "년":
        return f"{f.value} {'years' if english else '년'}"
    unit = f.ledger_unit or ""
    if unit in MONEY:
        return show_amount(f.value * MONEY[unit], "원", english=english)
    return show_amount(f.value, unit, english=english)


def _one_line(text: str) -> str:
    """Stored text made one line of a `|`-separated row."""
    return " ".join(text.replace("|", "/").split())


def source(f: ReportFact, company: str) -> Source:
    return Source(
        f.source_id,
        "dart_data",
        f.rcept_no,
        company,
        f.report_name,
        SECTIONS[f.item],
        detail=f.label,
        dataset="report_facts",
        period=f.value_period,  # a 전기 dividend or a 기초 balance is the earlier year's
    )


def operand(f: ReportFact, company: str) -> Operand | None:
    """The fact as a ledger figure, or None (text, 년)."""
    unit = f.ledger_unit
    if unit is None:
        return None
    when = f.value_period or (f.filing_date.isoformat() if f.filing_date else "")
    return calc_figure(f.source_id, f.value, unit, f"{company} {when} {f.label}", f.value_period, kind=f.kind)


def line(f: ReportFact, company: str, *, latest: bool = False, english: bool = False) -> str:
    """`id | company | period | item · row · key (DART data) | as of | value`: the figure line's shape. A
    DS002 fact's period is its value's, as of the report's base date; an event's is its filing date,
    marked latest or earlier."""
    data = "DART data" if english else "DART 데이터"
    if f.event:
        when = f"{'filed' if english else '공시일'} {f.filing_date} · {_one_line(f.report_name)}"
        if latest:
            status = "latest decision read" if english else "읽은 결정 중 최신"
        else:
            status = "earlier decision" if english else "이전 결정"
    else:
        when = f.value_period or ""
        as_of = f"{f.fiscal_year - 1}-12-31" if f.key.startswith("기초") else f.base_date  # an opening value
        status = f"{'as of' if english else '기준일'} {as_of}"
        if f.value_period != f.report_period:
            status += f" ({f.report_period} {'report' if english else '보고서'})"
    value = show_value(f, english=english)
    return f"{f.source_id} | {company} | {when} | {f.label} ({data}) | {status} | {value}"
