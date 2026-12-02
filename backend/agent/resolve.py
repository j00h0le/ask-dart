"""Company and period resolvers: the words of a question → corpus companies and period labels.

Pure code, no model (SPEC §10.3 step 1): the understand node's model writes the mentions, and code
decides what they mean, so a nickname or a relative date can't be resolved differently from one
run to the next. Two entry points per kind:

- `find_companies(text)` scans any text for corpus names; `resolve_company(mention)` resolves one
  name the model extracted. Each returns `CompanyMatch`es: covered (one company), ambiguous
  (a group name such as LG: the corpus companies it may mean, for the ask-back) or not covered.
- `resolve_periods(text, coverage, event=...)` reads the period words against the corpus "as of"
  date: regular reports resolve to labels such as 2025FY, 2026H1, 2026Q3; event questions to a
  date range. A period the corpus lacks is reported in `missing`, never swapped for a nearby one.

Names come from `aliases.json`: DART's Korean and English names per corpus company (refreshed from
corpCode.xml with `python -m backend.agent.resolve [corpCode.zip]`) plus hand-kept nicknames and
group names.
"""

from __future__ import annotations

import argparse
import calendar
import json
import os
import re
import sys
import zipfile
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import cache
from pathlib import Path
from typing import Literal

from lxml import etree

from backend.ingest.corpus import COMPANIES, PERIOD_ORDER, CorpusCompany
from backend.ingest.dart_client import PERIOD_RE, REPORT_PERIODS

ALIASES = Path(__file__).with_name("aliases.json")
CORP_CODE_ZIP = Path(__file__).resolve().parents[2] / "data" / "raw" / "corpCode.zip"

# ---- companies ----------------------------------------------------------------


@dataclass(frozen=True)
class Company:
    stock_code: str
    corp_code: str
    name: str  # DART's Korean name


@dataclass(frozen=True)
class CompanyMatch:
    text: str  # the name as written
    status: Literal["covered", "ambiguous", "not_covered"]
    companies: tuple[Company, ...]  # one if covered, the candidates if ambiguous, none if not covered


# Korean particles that may follow a name: "삼성전자가", "SK하이닉스에서", "제주항공이랑". The Hangul
# right after a name must be particles only, so "LG전자" and "카카오뱅크" don't read as LG or 카카오.
_PARTICLES = (
    r"(?:이랑|랑|하고|에서|에게|으로|로|보다|처럼|까지|부터|이나|나"
    r"|와|과|은|는|이|가|을|를|의|에|도|만|쪽|측|요)++"  # possessive: no exponential backtracking
)
_LEFT = r"(?<![A-Za-z0-9가-힣])"
_RIGHT = rf"(?![A-Za-z0-9])(?:(?![가-힣])|(?={_PARTICLES}(?![가-힣])))"
_LEGAL_SUFFIX = re.compile(r"[\s,.]*(?:co[\s,.]*ltd|corporation|corp|inc|ltd|company|co)[\s,.]*$", re.I)


def _key(name: str) -> str:
    """Lookup key: case, spaces, dots and commas don't matter ("JYP Ent." = "jyp ent")."""
    return re.sub(r"[\s.,]", "", name).casefold()


def _english_short(eng_name: str) -> str:
    """'SAMSUNG ELECTRONICS CO,.LTD' → 'SAMSUNG ELECTRONICS'."""
    prev = None
    while prev != eng_name:
        prev, eng_name = eng_name, _LEGAL_SUFFIX.sub("", eng_name).strip()
    return eng_name


def _pattern(alias: str) -> str:
    body = re.escape(alias).replace(r"\ ", r"\s*")
    # Short Latin names (NC, LG, APR) match only as written: "Apr" in a date is not 에이피알.
    if alias.isascii() and len(alias) <= 3:
        return body
    return f"(?i:{body})"


@dataclass(frozen=True)
class _AliasTable:
    index: dict[str, tuple[Company, ...]]  # key → companies; more than one, or a group, = ambiguous
    groups: frozenset[str]  # keys that are group names
    regex: re.Pattern[str]

    def match(self, text: str, key: str) -> CompanyMatch:
        companies = self.index[key]
        status = "ambiguous" if key in self.groups else "covered"
        return CompanyMatch(text, status, companies)


@cache
def _aliases(path: Path = ALIASES) -> _AliasTable:
    data = json.loads(path.read_text(encoding="utf-8"))
    by_code = {code: Company(code, row["corp_code"], row["name"]) for code, row in data["companies"].items()}
    forms: dict[str, tuple[str, tuple[Company, ...]]] = {}

    def add(alias: str, companies: tuple[Company, ...]) -> None:
        key = _key(alias)
        if key in forms and forms[key][1] != companies:
            raise ValueError(f"alias {alias!r} names two different things in {path.name}")
        forms.setdefault(key, (alias, companies))

    for code, row in data["companies"].items():
        one = (by_code[code],)
        for alias in (row["name"], code, row["eng_name"], _english_short(row["eng_name"]), *row["nicknames"]):
            add(alias, one)
    for alias, members in data["groups"].items():
        add(alias, tuple(by_code[m] for m in members))

    aliases = sorted((alias for alias, _ in forms.values()), key=len, reverse=True)
    regex = re.compile(_LEFT + "(?:" + "|".join(_pattern(a) for a in aliases) + ")" + _RIGHT)
    return _AliasTable(
        index={key: companies for key, (_, companies) in forms.items()},
        groups=frozenset(_key(g) for g in data["groups"]),
        regex=regex,
    )


def find_companies(text: str) -> list[CompanyMatch]:
    """Every corpus company or group name in a text, in order, each once (longest name wins)."""
    table = _aliases()
    seen: set[tuple[Company, ...]] = set()
    matches = []
    for m in table.regex.finditer(text):
        match = table.match(m.group(0), _key(m.group(0)))
        if match.companies not in seen:
            seen.add(match.companies)
            matches.append(match)
    return matches


# What may sit beside the names in one extracted mention: particles, a possessive, joining words and a
# legal suffix ("삼성전자와 SK하이닉스", "Samsung's", "NAVER Corp"). Any other word makes it a longer
# name: "Samsung SDI" and "Kakao Bank" are other companies, not the nicknames they start with.
_FILLER = re.compile(
    rf"{_PARTICLES}|s|and|vs|versus|및|그리고|대비|co|ltd|inc|corp|corporation|company", re.I
)


def _only_names(text: str) -> bool:
    """The text is corpus names and filler words only."""
    rest = _aliases().regex.sub(" ", text)
    return all(_FILLER.fullmatch(word) for word in re.findall(r"[A-Za-z0-9가-힣]+", rest))


@cache
def _english_names(path: Path = ALIASES) -> dict[str, str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {code: _english_short(row["eng_name"]) for code, row in data["companies"].items()}


def english_name(company: Company) -> str:
    """DART's English name without its legal suffix ('LG CHEM LTD' → 'LG CHEM'); an alias too."""
    return _english_names().get(company.stock_code, company.name)


def resolve_company(mention: str) -> CompanyMatch:
    """One company name the understand form extracted → covered, ambiguous or not covered."""
    text = mention.strip()
    table = _aliases()
    if _key(text) in table.index:
        return table.match(text, _key(text))
    found = find_companies(text) if _only_names(text) else []
    if len(found) == 1:
        return found[0]
    if found:  # two names in one mention: let the user pick
        return CompanyMatch(text, "ambiguous", tuple(c for m in found for c in m.companies))
    return CompanyMatch(text, "not_covered", ())


def refresh_aliases(
    corp_code_zip: Path, path: Path | None = None, corpus: Sequence[CorpusCompany] | None = None
) -> None:
    """Rewrite each corpus company's DART names from corpCode.xml, keeping nicknames and groups.

    Matches by stock code, never by name (unlisted companies share listed names, ADR 0005).
    Companies that left the corpus are dropped; a corpus company missing from the file fails.
    """
    path = path or ALIASES
    corpus = COMPANIES if corpus is None else corpus
    with zipfile.ZipFile(corp_code_zip) as zf:
        root = etree.fromstring(zf.read(zf.namelist()[0]))
    listed = {
        (item.findtext("stock_code") or "").strip(): item
        for item in root.iter("list")
        if (item.findtext("stock_code") or "").strip()
    }
    old = json.loads(path.read_text(encoding="utf-8"))
    companies = {}
    for c in corpus:
        if c.stock_code not in listed:
            raise LookupError(f"{c.stock_code} {c.name} is not a listed company in {corp_code_zip.name}")
        item = listed[c.stock_code]
        companies[c.stock_code] = {
            "corp_code": item.findtext("corp_code").strip(),
            "name": item.findtext("corp_name").strip(),
            "eng_name": (item.findtext("corp_eng_name") or "").strip(),
            "nicknames": old["companies"].get(c.stock_code, {}).get("nicknames", []),
        }
    out = {**old, "companies": companies}
    # Write beside the file, check the new table builds (a rename may clash with a nickname), then swap
    # it in at once, so a failure or a crash mid-write leaves the old file whole.
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        _aliases.__wrapped__(tmp)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    _aliases.cache_clear()


# ---- periods ------------------------------------------------------------------


def _order(label: str) -> tuple[int, int]:
    return int(label[:4]), PERIOD_ORDER[label[4:]]


@dataclass(frozen=True)
class Coverage:
    """What the corpus holds: its "as of" date, its period labels and where its event window starts."""

    as_of: date
    periods: frozenset[str]
    event_start: date

    @classmethod
    def from_snapshot(cls, path: Path) -> Coverage:
        data = json.loads(path.read_text(encoding="utf-8"))
        labels = set()
        for f in data["filings"]:
            months = REPORT_PERIODS.get(f["report_type"])
            m = PERIOD_RE.search(f["report_name"])
            if months and m and int(m.group(2)) in months:
                labels.add(f"{m.group(1)}{months[int(m.group(2))]}")
        first_fy = min(int(label[:4]) for label in labels if label.endswith("FY"))
        return cls(date.fromisoformat(data["as_of"]), frozenset(labels), date(first_fy, 1, 1))

    def latest(self) -> str:
        return max(self.periods, key=_order)

    def latest_fy(self) -> str | None:
        annual = [p for p in self.periods if p.endswith("FY")]
        return max(annual, key=_order) if annual else None

    def latest_of_year(self, year: int) -> str | None:
        labels = [p for p in self.periods if int(p[:4]) == year]
        return max(labels, key=_order) if labels else None


_KO_PART = {"Q1": "1분기", "Q2": "2분기", "Q3": "3분기", "Q4": "4분기", "H1": "상반기", "H2": "하반기"}
_KO_REPORT = {"Q1": "1분기보고서", "H1": "반기보고서", "Q3": "3분기보고서", "FY": "사업보고서"}


def _ko_period(label: str) -> str:
    """2026Q2 → 2026년 2분기, 2025FY → 2025년."""
    part = _KO_PART.get(label[4:])
    return f"{label[:4]}년 {part}" if part else f"{label[:4]}년"


def _en_period(label: str) -> str:
    """2026Q2 → Q2 2026, 2025FY → FY2025."""
    return f"FY{label[:4]}" if label[4:] == "FY" else f"{label[4:]} {label[:4]}"


def missing_as_asked(res: PeriodResolution, *, english: bool) -> list[str]:
    """The missing periods as the visitor asked them, in words: "2026년 4분기", not the 2026FY report
    it would have been read from. A date range stays as it is."""
    out: list[str] = []
    for label in res.missing:
        if ".." in label:
            out.append(label)
            continue
        for asked in [a for a, src in res.read_from if src == label] or [label]:
            out.append(_en_period(asked) if english else _ko_period(asked))
    return list(dict.fromkeys(out))


def _ko_report(label: str) -> str:
    """The report a label names: 2026H1 → 2026년 반기보고서."""
    return f"{label[:4]}년 {_KO_REPORT.get(label[4:], label[4:])}"


@dataclass(frozen=True)
class Note:
    """How a period was read, for the answer to state in its language; evals keep `en`."""

    en: str
    ko: str

    def text(self, english: bool) -> str:
        return self.en if english else self.ko


@dataclass(frozen=True)
class PeriodResolution:
    periods: tuple[str, ...]  # in the corpus, in time order
    missing: tuple[str, ...]  # asked for, not in the corpus: labels, or "from..to" for event dates
    date_range: tuple[date, date] | None  # event questions only
    notes: tuple[Note, ...]  # how a period was read, for the answer to state
    unresolved: tuple[str, ...] = ()  # period-looking words no rule could read (ask back)
    # (asked, read) where another report stands in for the asked period: a quarter or half inside a
    # report, or last year's figures in a later report's columns; `get_financials` reads the asked one
    read_from: tuple[tuple[str, str], ...] = ()
    # the periods as asked, before any stand-in (`get_financials` reads these), in time order
    asked: tuple[str, ...] = ()


_YEAR_AFTER = r"(?!\s*(?:동안|간|만|째|이상|이내|후|뒤|전|넘|가까이|연속|차))"  # "10년 만에" is no year
_YR = (
    r"(?:(?<!\d)(?:19|20)\d{2}(?!\d)(?:\s*년도?)?|(?<![\d.'])'\d{2}(?!\d)"
    rf"|(?<![\d.])\d{{2}}\s*년도?{_YEAR_AFTER}|재작년|작년|지난\s*해|전년도|올해|금년"
    r"|the\s+year\s+before\s+last|last\s+(?:fiscal\s+)?year|this\s+(?:fiscal\s+)?year)"
)
_Y4 = r"(?<!\d)((?:19|20)\d{2})(?!\d)(?:\s*년도?)?"
_YNUM = r"((?:19|20)\d{2}|'?\d{2})(?!\d)"  # after FY, 3Q, 1H, Q3: 2025, 25 or '25
_MON = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b"
)
_NUM = r"(\d{1,2}|한|두|세|네|다섯|one|two|three|four|five|ten)"
_DASH = r"[~\-–—]"
_WORDS = {
    "한": 1,
    "두": 2,
    "세": 3,
    "네": 4,
    "다섯": 5,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "ten": 10,
}
_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "1st": 1, "2nd": 2, "3rd": 3, "4th": 4}
_ANNUAL_REPORT = re.compile(r"사업\s*보고서|annual\s+report", re.I)
# What may follow "N년 전" when it means a year: the end, a space, punctuation or a particle. A list of
# allowed endings, not of words to skip: 전체, 전략, 전환, 전통, 전후 all start with 전.
_AGO_END = r"(?=$|[\s,.?!)]|에|의|과|와|보다|대비|까지|만)(?!\s*(?:창업|설립))"
# Period-looking words left after every rule: returned as unresolved rather than defaulted, including
# "N years ago" in words no rule reads (삼 년 전, 두 해 전, 수년 전).
_LEFTOVER = re.compile(
    r"(?<!\d)\d+\s*(?:분기|반기)|\b[QH]\d+\b|\b\d+[QH]\b|\bFY\w*"
    rf"|(?:[일이삼사오육칠팔구십수몇]+\s*년|(?:한|두|세|네|다섯|여섯|일곱|여덟|아홉|열)\s*해)\s*전{_AGO_END}",
    re.I,
)
_EARLIER_COLUMNS = 2  # an annual report also shows the two years before it (요약재무정보)
# "10년 전" / "two years ago"; "N년 전부터" is a span (taken first).
_YEARS_AGO = rf"(?<!\d)(\d{{1,2}}|한|두|세|네|다섯)\s*년\s*전{_AGO_END}|\b{_NUM}\s+years?\s+ago\b"
_YEARS_AGO_ON = r"(?<!\d)(\d{1,2}|한|두|세|네|다섯)\s*년\s*전\s*부터"


def _number(word: str) -> int:
    return int(word) if word.isdigit() else _WORDS[word.lower()]


def _month(word: str) -> int:
    return [m.lower() for m in calendar.month_abbr].index(word[:3].lower())


def _shift(day: date, years: int = 0, months: int = 0) -> date:
    """`day` moved back by whole years and months, clamped to the month's last day."""
    total = day.year * 12 + day.month - 1 - years * 12 - months
    y, m = divmod(total, 12)
    return date(y, m + 1, min(day.day, calendar.monthrange(y, m + 1)[1]))


def _month_end(y: int, month: int) -> date:
    return date(y, month, calendar.monthrange(y, month)[1])


_ASKED_ORDER = {"Q1": 1, "Q2": 2, "H1": 3, "Q3": 4, "Q4": 5, "H2": 6, "FY": 7}


class _Labels(set[str]):
    """Report labels, remembering which were asked directly (a stand-in adds with `set.add`)."""

    def __init__(self) -> None:
        super().__init__()
        self.direct: set[str] = set()

    def add(self, label: str) -> None:
        self.direct.add(label)
        super().add(label)

    def update(self, *labels: Iterable[str]) -> None:
        for group in labels:
            for label in group:
                self.add(label)


@dataclass
class _Reader:
    """One pass over a question's period words; each rule blanks the words it used.

    A quarter, half or month written without a year takes the last year named before it ("2024년
    3분기와 4분기"). With none named, regular reports share one year: the latest in which every such
    period has ended ("상반기 대비 하반기" → both 2025). Event questions take the latest year in which
    each has started.
    """

    text: str
    cover: Coverage
    event: bool = False
    prior_year_columns: bool = False
    labels: _Labels = field(default_factory=lambda: _Labels())
    ranges: list[tuple[date, date]] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)
    read_from: list[tuple[str, str]] = field(default_factory=list)
    pos: int = 0  # where the rule being applied matched
    marks: list[tuple[int, int]] = field(default_factory=list)  # (end, year) of each year word
    loose: list[str] = field(default_factory=list)  # bare "NN년" words read as neither (`loose_year`)
    quarters: list[tuple[int, int]] = field(default_factory=list)  # (year, quarter) of each quarter read
    previous_quarter: str = ""  # a quarter-on-quarter phrase (전분기 대비), resolved at the end
    pending: list[tuple[int, Callable[[int], None]]] = field(default_factory=list)  # (month end, add)

    @property
    def year(self) -> int:
        return self.cover.as_of.year

    def loose_year(self, word: str) -> bool:
        """A bare "NN년" far from the corpus years: maybe a count (근속 12년), maybe a year (15년 매출).

        A two-digit year counts as a year from three years before the event window to next year; any
        other is left in the text for `unresolved`, so the caller asks back instead of guessing either
        way. Before a quarter, half or month ("15년 3분기") it is a year: those rules don't call this."""
        if not re.fullmatch(r"\d{2}\s*년도?", word.strip()):
            return False
        return not (self.cover.event_start.year - 3 <= self.year_of(word) <= self.year + 1)

    def take(self, pattern: str, rule: Callable[[re.Match[str]], None]) -> None:
        def used(m: re.Match[str]) -> str:
            self.pos = m.start()
            rule(m)
            return " " * len(m.group(0))

        self.text = re.sub(pattern, used, self.text, flags=re.I)

    def mark_years(self) -> None:
        """Note where each year word sits, so later bare quarters and halves can take it."""
        for m in re.finditer(_YR, self.text, flags=re.I):
            if self.loose_year(m.group(0)):
                continue
            self.pos = m.start()
            self.marks.append((m.end(), self.year_of(m.group(0))))

    def context_year(self) -> int | None:
        before = [y for end, y in self.marks if end <= self.pos]
        return before[-1] if before else None

    def year_of(self, word: str) -> int:
        """A year word → the year."""
        if digits := re.match(r"(?:19|20)\d{2}", word):
            return int(digits.group(0))
        if short := re.match(r"'?(\d{2})", word):
            yy = int(short.group(1))
            return 2000 + yy if 2000 + yy <= self.year + 1 else 1900 + yy
        word = re.sub(r"\s+", " ", word.lower()).replace("fiscal ", "")
        if word in ("재작년", "the year before last"):
            return self.year - 2
        if word in ("작년", "지난 해", "지난해", "last year"):
            return self.year - 1
        if word == "전년도":  # the year before the one in context
            return (self.context_year() or self.year) - 1
        return self.year  # 올해, 금년, this year

    def years_ago(self, m: re.Match[str]) -> int:
        """Years back from the year named before it, else from the as-of year: 10년 전, two years ago."""
        return (self.context_year() or self.year) - _number(m[1] or m[2])

    def since_years_ago(self, m: re.Match[str]) -> None:
        """2년 전부터: that year through the latest annual report."""
        first = self.years_ago(m)
        latest = self.cover.latest_fy()
        last = int(latest[:4]) if latest else self.year - 1
        self.labels.update(f"{y}FY" for y in range(first, max(first, last) + 1))

    def latest_year(self, month: int) -> int:
        """The latest year whose `month` has ended (regular) or begun (event) by the as-of date."""
        if self.event:
            return self.year if date(self.year, month, 1) <= self.cover.as_of else self.year - 1
        return self.year if _month_end(self.year, month) <= self.cover.as_of else self.year - 1

    def months(self, year_word: str | None, first: int, last: int) -> None:
        """Months `first`..`last` of a year: a report label, or an event date range."""
        if year_word:
            self.add_months(self.year_of(year_word), first, last)
        elif (y := self.context_year()) is not None:
            self.add_months(y, first, last)
        elif self.event:
            self.add_months(self.latest_year(first), first, last)
        else:
            self.pending.append((last, lambda y: self.add_months(y, first, last)))

    def add_months(self, y: int, first: int, last: int) -> None:
        if self.event:
            self.ranges.append((date(y, first, 1), _month_end(y, last)))
            return
        if first == 7 and last == 12:
            self.notes.append(
                Note(
                    f"{y}H2: the second half is the {y}FY report less its first half",
                    f"{y}년 하반기: {y}년 사업보고서 수치에서 상반기를 뺀 값입니다",
                )
            )
            self.stand_in(f"{y}H2", f"{y}FY")
            return
        end = next(e for e in (3, 6, 9, 12) if last <= e)
        if first == last - 2 and last == end:
            self.quarters.append((y, end // 3))
        if end != last:
            self.notes.append(
                Note(
                    f"no report ends in month {last}: used the one ending in month {end}",
                    f"{last}월에 끝나는 보고서가 없어 {end}월에 끝나는 보고서를 썼습니다",
                )
            )
        period = {3: "Q1", 6: "H1", 9: "Q3", 12: "FY"}[end]
        if first == end - 2 and end in (6, 12):
            q = "Q2" if end == 6 else "Q4"
            self.notes.append(
                Note(
                    f"{y}{q}: the three months come from the {y}{period} report",
                    f"{_ko_period(f'{y}{q}')}: 3개월 수치는 {_ko_report(f'{y}{period}')}에서 구했습니다",
                )
            )
            self.stand_in(f"{y}{q}", f"{y}{period}")
            return
        self.labels.add(f"{y}{period}")

    def by_month_end(self, year_word: str | None, month: int, start: int | None = None) -> None:
        """The report that ends with `month` (3 → Q1, 6 → H1, 9 → Q3, 12 → FY); in an event question,
        that month (or `start`..`month`)."""
        self.months(year_word, start or (month if self.event else 1), month)

    def quarter(self, year_word: str | None, q: int) -> None:
        self.months(year_word, q * 3 - 2, q * 3)

    def half(self, year_word: str | None, h: int) -> None:
        self.months(year_word, 1 if h == 1 else 7, 6 if h == 1 else 12)

    def quarter_or_half(self, year_word: str | None, period: str) -> None:
        """'Q3', '3Q', 'H1' or '1H' → that quarter or half."""
        n = int(re.search(r"\d", period)[0])
        (self.quarter if "q" in period.lower() else self.half)(year_word, n)

    def recent_quarters(self, n: int) -> None:
        """The latest `n` quarters, back from the latest report's end (최근 2개 분기, last two quarters)."""
        latest = self.cover.latest()
        y, q = int(latest[:4]), {"Q1": 1, "H1": 2, "Q3": 3, "FY": 4}[latest[4:]]
        for _ in range(max(1, min(n, 8))):
            self.add_months(y, q * 3 - 2, q * 3)
            y, q = (y, q - 1) if q > 1 else (y - 1, 4)

    def compare_with_previous_quarter(self) -> None:
        """전분기 대비: each quarter named and the one before it; with no period named, the latest two
        quarters; beside a year or half alone it can't be read, so it is asked about."""
        if self.quarters:
            for y, q in list(self.quarters):
                py, pq = (y, q - 1) if q > 1 else (y - 1, 4)
                self.add_months(py, pq * 3 - 2, pq * 3)
        elif not self.labels:
            self.recent_quarters(2)
        else:
            self.loose.append(self.previous_quarter)

    def recent_years(self, n: int) -> None:
        latest = self.cover.latest_fy()
        last = int(latest[:4]) if latest else self.year - 1
        self.labels.update(f"{y}FY" for y in range(last - n + 1, last + 1))

    def shorthand(self) -> None:
        """Quarter and half shorthand shared by both modes: 2026Q3, Q3 2026, 3Q25, 1H 2026, 2025년 3Q,
        3분기, 상반기, first half of 2025, the third quarter."""
        self.take(r"(?<!\d)((?:19|20)\d{2})\s?(Q[1-4]|H[12])\b", lambda m: self.quarter_or_half(m[1], m[2]))
        self.take(rf"\b(Q[1-4]|H[12])\s?{_YNUM}", lambda m: self.quarter_or_half(m[2], m[1]))
        self.take(rf"(?<![\dA-Za-z])([1-4]Q|[12]H)\s?{_YNUM}", lambda m: self.quarter_or_half(m[2], m[1]))
        self.take(
            rf"(?:({_YR})\s*)?(?<![\dA-Za-z])([1-4]Q|[12]H)\b", lambda m: self.quarter_or_half(m[1], m[2])
        )
        self.take(rf"(?:({_YR})\s*)?(상|하)반기", lambda m: self.half(m[1], 1 if m[2] == "상" else 2))
        self.take(
            rf"(?:the\s+)?(first|second)\s+half(?:\s+(?:of\s+)?({_YR}))?",
            lambda m: self.half(m[2], 1 if m[1].lower() == "first" else 2),
        )
        self.take(
            rf"(?:({_YR})\s*)?(?<!\d)([1-4])\s*(?:분기)?\s*{_DASH}\s*([1-4])\s*분기",
            lambda m: self.months(m[1], int(m[2]) * 3 - 2, int(m[3]) * 3),
        )
        self.take(rf"(?:({_YR})\s*)?(?<!\d)([1-4])\s*분기", lambda m: self.quarter(m[1], int(m[2])))
        self.take(
            rf"(?:the\s+)?(first|second|third|fourth|1st|2nd|3rd|4th)\s+quarter(?:\s+(?:of\s+)?({_YR}))?",
            lambda m: self.quarter(m[2], _ORDINALS[m[1].lower()]),
        )
        self.take(rf"\bQ([1-4])\b(?:\s+(?:of\s+)?({_YR}))?", lambda m: self.quarter(m[2], int(m[1])))

    # -- regular reports --

    def regular(self) -> None:
        self.take(
            # 전년 means the year before the one in context, so alone it is only a comparison base.
            r"(?:작년|전년|지난\s*해)\s*(?:같은|동기|동일)\s*(?:기간|분기|시기)?|전년도?\s*(?:동기|대비)|전년(?!도)"
            r"|year[-\s]on[-\s]year|\byoy\b|(?:compared\s+with|versus|vs\.?)\s+the\s+(?:previous|prior)\s+year"
            r"|(?:the\s+)?same\s+(?:period|quarter|months?)\s+(?:of\s+|a\s+)?(?:last|the\s+previous|the\s+prior)"
            r"\s+year|a\s+year\s+(?:earlier|ago)|(?:versus|vs\.?|compared\s+with)\s+one\s+year\s+ago"
            r"|(?<!\d)(?:1|한)\s*년\s*전\s*(?:과|와|대비|보다|에\s*비해)",
            lambda m: self.notes.append(
                Note(
                    "a year earlier: read from the same report's prior-year columns",
                    "전년 수치: 같은 보고서의 전기 열에서 읽었습니다",
                )
            ),
        )
        self.mark_years()
        self.take(_YEARS_AGO_ON, self.since_years_ago)
        self.take(_YEARS_AGO, lambda m: self.labels.add(f"{self.years_ago(m)}FY"))
        self.take(rf"\bFY\s?{_YNUM}", lambda m: self.labels.add(f"{self.year_of(m[1])}FY"))
        self.take(r"(?<!\d)((?:19|20)\d{2})\s?FY\b", lambda m: self.labels.add(f"{m[1]}FY"))
        self.take(rf"{_Y4}\s*(?:부터|{_DASH}|to|through)\s*{_Y4}\s*(?:까지)?", self.year_span)
        self.take(rf"between\s+{_Y4}\s+and\s+{_Y4}", self.year_span)
        self.take(
            rf"(?:최근|지난)\s*{_NUM}\s*(?:개\s*)?년(?:\s*(?:동안|간))?",
            lambda m: self.recent_years(_number(m[1])),
        )
        self.take(r"(?<!\d)(\d{1,2})\s*년\s*(?:동안|간)", lambda m: self.recent_years(int(m[1])))
        self.take(
            rf"(?:the\s+)?(?:last|past)\s+{_NUM}\s+(?:fiscal\s+)?years",
            lambda m: self.recent_years(_number(m[1])),
        )
        self.take(
            rf"(?:최근|지난)\s*{_NUM}\s*개\s*분기(?:\s*(?:동안|간))?|(?:the\s+)?(?:last|past)\s+{_NUM}\s+quarters",
            lambda m: self.recent_quarters(_number(m[1] or m[2])),
        )
        self.take(
            r"(?:전|직전|이전|지난)\s*분기\s*(?:대비|보다|에\s*비해)|quarter[-\s]on[-\s]quarter|\bqoq\b"
            r"|(?:compared\s+with|versus|vs\.?|from)\s+the\s+(?:previous|prior|preceding)\s+quarter",
            lambda m: setattr(self, "previous_quarter", m.group(0)),
        )
        self.take(
            r"(?:최근|지난|직전)\s*분기|(?:the\s+)?(?:latest|most\s+recent|last)\s+quarter",
            lambda m: self.labels.add(self.cover.latest()),
        )
        self.shorthand()
        self.take(
            rf"(?:({_YR})\s*)?(?<!\d)(\d{{1,2}})\s*월?\s*{_DASH}\s*(\d{{1,2}})\s*월",
            lambda m: self.by_month_end(m[1], int(m[3]), start=int(m[2])),
        )
        self.take(
            rf"(?:from\s+)?({_MON})\s*(?:{_DASH}|to|through|until)\s*({_MON})(?:\s+(?:of\s+)?({_YR}))?",
            lambda m: self.by_month_end(m[3], _month(m[2]), start=_month(m[1])),
        )
        self.take(
            rf"(?:({_YR})\s*)?(?<!\d)(\d{{1,2}})\s*월\s*말", lambda m: self.by_month_end(m[1], int(m[2]))
        )
        self.take(
            rf"(?:the\s+)?end\s+of\s+({_MON})(?:\s+({_YR}))?",
            lambda m: self.by_month_end(m[2], _month(m[1])),
        )
        self.take(rf"({_MON})\s+(?:of\s+)?({_YR})", lambda m: self.by_month_end(m[2], _month(m[1])))
        self.take(
            rf"(?:({_YR})\s*)?(?<!\d)(1[0-2]|[1-9])\s*월(?!\s*결산)",
            lambda m: self.by_month_end(m[1], int(m[2])),
        )
        self.take(
            rf"({_YR})\s*말|(?:the\s+)?end\s+of\s+({_YR})|({_YR})\s+year[-\s]end",
            lambda m: self.labels.add(f"{self.year_of(m[1] or m[2] or m[3])}FY"),
        )
        self.take(
            rf"({_YR})", lambda m: self.loose.append(m[1]) if self.loose_year(m[1]) else self.whole_year(m)
        )
        if self.pending:  # bare quarters and halves share the latest year in which all have ended
            y = self.latest_year(max(last for last, _ in self.pending))
            for _, add in self.pending:
                add(y)
        if self.previous_quarter:
            self.compare_with_previous_quarter()
        self.earlier_columns()
        if not self.labels and not self.unresolved():
            if _ANNUAL_REPORT.search(self.text) and (fy := self.cover.latest_fy()):
                self.labels.add(fy)
                self.notes.append(
                    Note(
                        f"no year named: used the latest annual report ({fy})",
                        f"연도가 없어 최신 사업보고서({fy[:4]}년)를 기준으로 했습니다",
                    )
                )
            else:
                self.labels.add(self.cover.latest())
                latest = self.cover.latest()
                self.notes.append(
                    Note(
                        f"no period named: used the latest report ({latest})",
                        f"기간이 없어 최신 보고서({_ko_report(latest)})를 기준으로 했습니다",
                    )
                )

    def stand_in(self, asked: str, read: str) -> None:
        """Read `asked` from the `read` report (a quarter inside it, or its earlier columns)."""
        self.read_from.append((asked, read))
        set.add(self.labels, read)  # not a direct ask: `asked` is

    def asked(self) -> tuple[str, ...]:
        """The periods as asked: direct labels and stand-ins' asked labels, never a report that was only
        read for another period (2025Q3 read from the 2026Q3 report asks for 2025Q3 alone)."""
        read_only = {r for _, r in self.read_from} - self.labels.direct
        labels = (self.labels.direct | {a for a, _ in self.read_from}) - read_only
        return tuple(sorted(labels, key=lambda label: (int(label[:4]), _ASKED_ORDER[label[4:]])))

    def earlier_columns(self) -> None:
        """A year before the corpus whose figures a later annual report in it still shows → that report.
        With `prior_year_columns`, a missing Q1, H1 or Q3 whose next year's report of the same period is
        in the corpus → that report (its prior-year columns show the period's flows, task 6a.3)."""
        for label in sorted(self.labels):
            if label in self.cover.periods:
                continue
            if not label.endswith("FY"):
                later = f"{int(label[:4]) + 1}{label[4:]}"
                if self.prior_year_columns and later in self.cover.periods:
                    self.labels.discard(label)
                    self.stand_in(label, later)
                    self.notes.append(
                        Note(
                            f"{label}: read from the {later} report's prior-year columns",
                            f"{_ko_period(label)}: {_ko_report(later)}의 전년 동기 열에서 읽었습니다",
                        )
                    )
                continue
            y = int(label[:4])
            later = [
                f"{y + k}FY" for k in range(1, _EARLIER_COLUMNS + 1) if f"{y + k}FY" in self.cover.periods
            ]
            if later and int(later[0][:4]) <= self.cover.as_of.year:
                self.labels.discard(label)
                self.stand_in(label, later[0])
                self.notes.append(
                    Note(
                        f"{label}: read from the {later[0]} report's earlier-year columns",
                        f"{_ko_period(label)}: {_ko_report(later[0])}의 이전 연도 열에서 읽었습니다",
                    )
                )

    def unresolved(self) -> tuple[str, ...]:
        return (*self.loose, *(m.group(0) for m in _LEFTOVER.finditer(self.text)))

    def year_span(self, m: re.Match[str]) -> None:
        first, last = int(m[1]), int(m[2])
        if first <= last <= first + 30:
            self.labels.update(f"{y}FY" for y in range(first, last + 1))

    def whole_year(self, m: re.Match[str]) -> None:
        y = self.year_of(m[1])
        relative = not re.match(r"'?\d", m[1])
        if y == self.year and relative and (latest := self.cover.latest_of_year(y)):
            self.labels.add(latest)  # 올해: the latest report of this year
            self.notes.append(
                Note(
                    f"this year: used the latest report ({latest})",
                    f"올해: 최신 보고서({_ko_report(latest)})를 기준으로 했습니다",
                )
            )
        else:
            self.labels.add(f"{y}FY")

    # -- event questions --

    def events(self) -> None:
        self.mark_years()
        self.take(_YEARS_AGO, lambda m: self.year_range_of(self.years_ago(m)))
        self.take(rf"\bFY\s?{_YNUM}", lambda m: self.labels.add(f"{self.year_of(m[1])}FY"))
        self.take(
            rf"({_YR})\s*말|(?:the\s+)?end\s+of\s+({_YR})",
            lambda m: self.labels.add(f"{self.year_of(m[1] or m[2])}FY"),
        )
        self.take(r"지난\s*달|저번\s*달|전월|last\s+month", lambda m: self.month(*self.last_month()))
        self.take(r"이번\s*달|이달|this\s+month", lambda m: self.month(self.year, self.cover.as_of.month))
        self.shorthand()
        self.take(
            rf"(?:({_YR})\s*)?(?<!\d)(1[0-2]|[1-9])\s*월?\s*(?:부터|{_DASH}|to)\s*(1[0-2]|[1-9])\s*월\s*(?:까지)?",
            lambda m: self.months(m[1], int(m[2]), int(m[3])) if int(m[2]) <= int(m[3]) else None,
        )
        self.take(
            rf"({_YR})\s*(?<!\d)(\d{{1,2}})\s*월(?!\s*말)",
            lambda m: self.month(self.year_of(m[1]), int(m[2])),
        )
        self.take(
            rf"({_MON})\s+(?:of\s+)?((?:19|20)\d{{2}})(?!\d)",
            lambda m: self.month(int(m[2]), _month(m[1])),
        )
        self.take(rf"{_Y4}\s*(?:부터|{_DASH}|to|through)\s*{_Y4}\s*(?:까지)?", self.year_range)
        self.take(
            rf"(?:최근|지난)\s*{_NUM}\s*(년|개월|달)(?:\s*(?:동안|간|사이))?|(?:the\s+)?(?:last|past)\s+{_NUM}\s+(years?|months?)",
            self.recent_span,
        )
        self.take(
            rf"({_YR})",
            lambda m: (
                self.loose.append(m[1]) if self.loose_year(m[1]) else self.year_range_of(self.year_of(m[1]))
            ),
        )
        if not self.ranges:
            self.ranges.append((self.cover.event_start, self.cover.as_of))
            start = self.cover.event_start
            self.notes.append(
                Note(
                    f"no date named: searched every event from {start}",
                    f"날짜가 없어 {start} 이후 모든 주요사항보고서를 찾았습니다",
                )
            )

    def last_month(self) -> tuple[int, int]:
        d = _shift(self.cover.as_of.replace(day=1), months=1)
        return d.year, d.month

    def month(self, y: int, month: int) -> None:
        if 1 <= month <= 12:
            self.ranges.append((date(y, month, 1), _month_end(y, month)))

    def year_range(self, m: re.Match[str]) -> None:
        first, last = int(m[1]), int(m[2])
        if first <= last:
            self.ranges.append((date(first, 1, 1), date(last, 12, 31)))

    def year_range_of(self, y: int) -> None:
        self.ranges.append((date(y, 1, 1), date(y, 12, 31)))

    def recent_span(self, m: re.Match[str]) -> None:
        n, unit = (m[1], m[2]) if m[1] else (m[3], m[4])
        years = unit.startswith(("년", "year"))
        n_years, n_months = (_number(n), 0) if years else (0, _number(n))
        start = _shift(self.cover.as_of, years=n_years, months=n_months)
        self.ranges.append((start, self.cover.as_of))


def resolve_periods(
    text: str, coverage: Coverage, *, event: bool = False, prior_year_columns: bool = False
) -> PeriodResolution:
    """The period words of a question → corpus labels (and a date range for an event question).

    `event` comes from the understand form's intent: an event question (자사주 매입, 합병, ...) asks
    about 주요사항보고서 filed in a date range; a year-end or annual report named beside it still
    resolves to its label. Period-looking words no rule could read come back in `unresolved` (and a
    regular question then gets no default period), so the caller can ask back instead of guessing.

    `prior_year_columns` says the question asks for a flow (revenue, profit) or a balance a later
    quarterly report still prints for last year (cash, equity): then a missing quarter or half is read
    from the next year's report of the same period. Other balances and text stay missing, since the
    item decides it and only the understand form knows the item (owner, 2026-11-30).
    """
    reader = _Reader(
        re.sub(r"[～∼〜]", "~", text), coverage, event=event, prior_year_columns=prior_year_columns
    )
    reader.events() if event else reader.regular()

    ordered = sorted(reader.labels, key=_order)
    missing = [label for label in ordered if label not in coverage.periods]
    date_range = None
    if reader.ranges:
        start = min(s for s, _ in reader.ranges)
        end = min(max(e for _, e in reader.ranges), coverage.as_of)
        if start > coverage.as_of:  # wholly after the as-of day: nothing is filed yet
            missing.append(f"{start}..{max(e for _, e in reader.ranges)}")
        elif end < coverage.event_start:
            missing.append(f"{start}..{end}")
        else:
            if start < coverage.event_start:
                missing.append(f"{start}..{coverage.event_start - timedelta(days=1)}")
                start = coverage.event_start
            date_range = (start, end)
    return PeriodResolution(
        periods=tuple(label for label in ordered if label in coverage.periods),
        missing=tuple(missing),
        date_range=date_range,
        notes=tuple(reader.notes),
        unresolved=reader.unresolved(),
        read_from=tuple(dict.fromkeys(reader.read_from)),
        asked=() if event else reader.asked(),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Refresh DART names in aliases.json from corpCode.xml.")
    parser.add_argument("corp_code_zip", nargs="?", type=Path, default=CORP_CODE_ZIP)
    args = parser.parse_args(argv)
    refresh_aliases(args.corp_code_zip)
    print(f"Refreshed {ALIASES.name} from {args.corp_code_zip}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
