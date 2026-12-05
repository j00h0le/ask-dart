"""Verify node (task 6a.9, ADR 0051): each claim is checked before the outcome stands.

    from backend.agent.verify import verify
    answer = verify(answer, evidence, understanding, providers=..., budgets=[...])
    answer.outcome      # answer | partial | refuse, now final
    answer.drops        # generate's and verify's drops, each with its stage and reason

Code first, then one model call, then code again (ADR 0051):
1. **Calculation inputs fold in:** an id that feeds a calculation the claim also cites is removed (the
   citation list shows it as that calculation's input).
2. **Numbers, in code:** every amount with a unit in a claim that cites a figure or a calculation must
   be one of the values it cites, of its dimension, within display rounding capped at 0.5 % (amounts) or
   0.05 %p (percentages); the nearest period phrase in its clause (Korean before it first, English after)
   must name that value's period, and its sign must agree: for a change, its minus or direction word
   (ADR 0053). Failures are classed `number_unit`, `number_sign`, `number_period`, `number_value`
   and drop the claim; in a claim that also cites a passage, an unmatched amount goes to the model
   flagged instead, except a 명, 주 or % amount in a claim with a DART report fact behind it (cited, or
   a cited calculation's input; task 6b.10e, ADR 0068): held to the cited values in code, never flagged.
   Counts of people (명) are read only in such a claim. Each cited calculation is rerun through
   `calculate` (`calc_mismatch`).
3. **Claims, by the model:** one structured call on the verify role, each claim with only its cited
   sources, all wrapped as data: supported (the sources together state it) and unneeded ids (ALCE).
4. **Code acts:** unsupported or unanswered claims are dropped; unneeded ids go, never the last one or
   the value a number matched, and the numbers are checked again; past the cap the claim is dropped:
   3 ids, or for a claim about two or more companies or periods 2 per side and 6 in all (ADR 0076).
   A company the question named that no kept claim cites is stated as missing; a dropped claim is
   stated by the companies and periods its text names, read in code (ADR 0064), never its wording.
5. **Outcome:** refuse (nothing left), partial (something missing or dropped), answer. Generate's notes
   (caveats the question didn't ask about) never change it (task 6a.18); being cited by nothing, a note
   stands only beside kept claims and states no amount they don't. Model errors and
   caps propagate: the graph ends the question as an error, never publishing unverified claims.

Untrusted text: claim text came from a model that read filings, so it goes in as data like the
sources; verdicts name claims by number and ids from the claim's own list, anything else is ignored.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from backend.agent.calculate import (
    CALC_PREFIX,
    DIMENSIONS,
    MONEY,
    PERIOD,
    Calculation,
    CalculationError,
    Ledger,
    Operand,
)
from backend.agent.calculate import calculate as run_calculation
from backend.agent.generate import (
    DIRECTION,
    REFUSE,
    Answer,
    Claim,
    Drop,
    Evidence,
    gap_covered,
    render,
    show_amount,
    source_companies,
)
from backend.agent.resolve import _en_period, _ko_period, english_name, find_companies
from backend.agent.understand import Understanding
from backend.llm.call import Budget, CallResult, Provider, StrictOutput, call
from backend.llm.prompts import as_data, load_prompt
from backend.llm.settings import ROLES

log = logging.getLogger("verify")

PROMPT = Path(__file__).parent / "prompts" / "verify.md"
MAX_IDS = 3  # citations per claim (ALCE)
# ADR 0076: a claim whose sources span two or more companies or periods (a comparison, a trend) keeps at
# most two ids per side, six in all
MAX_IDS_PER_SIDE, MAX_IDS_SPANNING = 2, 6
DROPPED_LINE = {
    "ko": "일부 내용은 공시로 확인되지 않아 답변에서 제외했습니다.",
    "en": "Some statements could not be confirmed in the filings and were left out.",
}
# ADR 0064: what a dropped claim was about, from code-read tokens of its text, never its wording
DROPPED_ABOUT = {
    "ko": (
        "{about} 관련 일부 내용은 확인되지 않아 제외했습니다.",
        "{about} 관련 내용은 확인되지 않아 제외했습니다.",
    ),
    "en": (
        "Some content on {about} could not be confirmed and was left out.",
        "Content on {about} could not be confirmed and was left out.",
    ),
}
MAX_NAMED_DROPS = 3  # named lines; further drops share the generic line
MAX_NAMED_COMPANIES = 3
NOT_COVERED_LINE = {
    "ko": "{name}: 공시에서 확인된 답을 찾지 못했습니다.",
    "en": "{name}: no confirmed answer found in the filings.",
}

# ---------------------------------------------------------------- amounts in claim text

_DIGITS = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_MINUS = "-−–△"  # △ is the filings' minus
# a minus mark, or the filings' parentheses around the number alone ("(30)조원"; "(30조원)" is an aside)
_NUM = rf"(?:(?:[{_MINUS}]\s?)?{_DIGITS}|\(\s?{_DIGITS}\s?\))"
KOREAN_SCALE = {
    "조": 10**12,
    "천억": 10**11,
    "백억": 10**10,
    "십억": 10**9,
    "억": 10**8,
    "천만": 10**7,
    "백만": 10**6,
    "만": 10**4,
    "천": 10**3,
}
ENGLISH_SCALE = {"trillion": 10**12, "billion": 10**9, "million": 10**6}
# one alternation, longest units first; each branch names its groups
_AMOUNT = re.compile(
    rf"(?P<jo>{_NUM})\s?조\s?(?P<eok>\d{{1,3}}(?:,\d{{3}})*|\d+)(?:\.(?P<eokf>\d+))?\s?억\s?원"
    rf"|(?:KRW|₩)\s?(?P<krw>{_NUM})(?:\s?(?P<krw_scale>trillion|billion|million))?"
    rf"(?P<krw_ps>\s?per share)?"
    # with won, or alone when no other word follows ("was 900 trillion."; not "300 million shares")
    rf"|(?P<en>{_NUM})\s?(?P<en_scale>trillion|billion|million)"
    r"(?:\s?won\b|(?!\s?[A-Za-z])|(?=\s(?:in|for|and|from|to|of|at|on|by|versus|vs|compared)\b))"
    rf"|(?P<pp>{_NUM})\s?(?:%p|%\s?포인트|퍼센트\s?포인트|percentage points?|pp\b)"
    rf"|(?P<pct>{_NUM})\s?(?:%|퍼센트|percent\b)"
    rf"|(?P<ps>{_NUM})\s?원\s?/\s?주"
    rf"|(?P<ko>{_NUM})\s?(?P<ko_scale>조|[천백십]억|억|[천백]만|천|만)?\s?원"
    rf"|(?P<big>{_NUM})\s?(?P<big_scale>조|[천백십]억|억)(?!직|정|건|사|치|합|달|성|항|선|업|명|례|제|압|측|원)"
    rf"|(?P<sh>{_NUM})\s?(?:주(?!요|식|주|가|권|당|력|된|로서|간|기|말|년|차|\s?(?:최고|최저|신고|연속|동안|후|뒤|전|만에|이내))"
    rf"|shares?\b)",
    re.IGNORECASE,
)
_PER_SHARE = re.compile(r"주당|per share|per-share", re.IGNORECASE)
# Counts of people (명) and shares written with Korean number words ("12만 3,456명", "59억 6,978만 주",
# "12만여 명"), and English headcounts ("1,234 full-time employees"): read only in a claim with a report
# fact behind it (ADR 0063 decision 9); elsewhere a count of people stays words, as before
_PART = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_NOT_PEOPLE = r"(?!목|칭|단|령|예|시|확|성|문|함|품|소|절|언|백|암|복|분|당)"
_NOT_SHARES = (
    r"(?!요|식|주|가|권|당|력|된|로서|간|기|말|년|차|\s?(?:최고|최저|신고|연속|동안|후|뒤|전|만에|이내))"
)
# a Korean number: digits, each optionally times 천 / 백 / 십 and then 억 / 만 ("1억 5천만", "12만 3,456")
# (a number joins the one after it only through 천 / 백 / 십 / 억 / 만: "4 1,234명" is 1,234, not 41,234)
_KO_GROUP = rf"{_PART}(?:\s?[천백십])?"
_KO_COUNT = re.compile(
    rf"(?<![\d.,\-])(?P<num>(?:{_PART}\s?(?:[천백십]\s?[억만]?|[억만])\s?)*{_KO_GROUP}(?:\s?[억만])?)"
    rf"\s?(?:여\s?)?(?P<unit>명{_NOT_PEOPLE}|주{_NOT_SHARES})"
)
_KO_TOKEN = re.compile(rf"(?P<n>{_PART})\s?(?P<small>[천백십])?\s?(?P<big>[억만])?")
_SMALL = {"천": 1000, "백": 100, "십": 10}
_BIG = {"억": 10**8, "만": 10**4}
# English: a number, a scale word, up to three words ("treasury", "full-time and contract"), the noun
_EN_COUNT = re.compile(
    rf"(?<![\w.,])(?P<n>{_NUM})(?:\s(?P<scale>thousand|million|billion))?\s(?:[A-Za-z][\w-]*\s){{0,3}}?"
    r"(?P<noun>employees|people|persons|staff|workers|shares)\b(?!-)",
    re.IGNORECASE,
)
_EN_SCALE = {"thousand": 10**3, **ENGLISH_SCALE}
_YEAR_BEFORE = re.compile(r"\b(?:in|since|by|for|of|until|from|to|during|end)\s$", re.IGNORECASE)


@dataclass(frozen=True)
class Amount:
    """An amount a claim states: its magnitude in base units (원, 원/주, 주, %, %p), its dimension, the
    value of its last shown digit, whether it is written with a minus, and where it sits in the text."""

    value: Decimal
    dim: str  # money | per_share | shares | percent | pp
    step: Decimal
    negative: bool
    text: str
    start: int = 0
    maybe_per_share: bool = False  # English "N won" read as money: may be a per-share figure too


def _parse(num: str) -> tuple[Decimal, Decimal, bool]:
    """A written number → magnitude, its last digit's value, minus sign."""
    raw = num.replace(" ", "")
    negative = raw[:1] in _MINUS or raw[:1] == "("
    digits = raw.strip("()").lstrip(_MINUS).replace(",", "")
    places = len(digits.split(".")[1]) if "." in digits else 0
    return Decimal(digits), Decimal(1).scaleb(-places), negative


def read_amounts(text: str) -> list[Amount]:
    """Every amount with a unit in `text`, in order; a number without a unit is not an amount. A money
    amount just after 주당 / per share is per share."""
    out: list[Amount] = []
    for m in _AMOUNT.finditer(text):
        g = {k: v for k, v in m.groupdict().items() if v is not None}
        if "jo" in g:
            jo, _, negative = _parse(g["jo"])
            eok = Decimal(g["eok"].replace(",", "") + ("." + g["eokf"] if "eokf" in g else ""))
            step = Decimal(1).scaleb(-len(g.get("eokf", ""))) * 10**8
            value, dim = jo * 10**12 + eok * 10**8, "money"
        else:
            key = next(k for k in ("krw", "en", "pp", "pct", "ps", "ko", "big", "sh") if k in g)
            number, step, negative = _parse(g[key])
            scale = 1
            if key == "krw":
                scale = ENGLISH_SCALE.get(g.get("krw_scale", "").lower(), 1)
                dim = "per_share" if "krw_ps" in g else "money"
            elif key == "en":
                scale, dim = ENGLISH_SCALE[g["en_scale"].lower()], "money"
            elif key in ("ko", "big"):
                scale, dim = KOREAN_SCALE.get(g.get(f"{key}_scale", ""), 1), "money"
            else:
                dim = {"pp": "pp", "pct": "percent", "ps": "per_share", "sh": "shares"}[key]
            value, step = number * scale, step * scale
        if dim == "money" and _PER_SHARE.search(text[max(0, m.start() - 12) : m.start()]):
            dim = "per_share"
        out.append(Amount(value, dim, step, negative, m.group(), m.start()))
    return out


# English won amounts `_AMOUNT` leaves out (task 6a.19, shared with `evals/answer.py`, task 6a.17): won
# with no scale word or with KRW after it ("995 won", "53,453,142,300 KRW", "1.80 trillion KRW"). A year,
# or a day after a month name, is never one.
EN_NUM = r"(?<![\w.,])(?P<n>[-−–]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)"
_EN_PER_SHARE = r"per[- ](?:(?:common|preferred|ordinary)\s)?share"
_EN_WON = re.compile(  # not an exchange rate ("1,300 won per US dollar", "KRW/USD")
    rf"{EN_NUM}\s?(?:(?P<scale>trillion|billion|million)\s)?(?:(?:Korean\s)?won|KRW)\b"
    r"(?!\s?(?:per\s(?:U\.?S\.?\s?)?(?:dollar|\$|USD)|/\s?(?:US)?(?:D|\$)"
    r"|(?:to|against)\s(?:the\s|one\s|a\s)?(?:U\.?S\.?\s)?dollar))"
    rf"(?P<ps>\s?{_EN_PER_SHARE})?",
    re.IGNORECASE,
)
_EN_PER_SHARE_BEFORE = re.compile(_EN_PER_SHARE, re.IGNORECASE)
_AFTER_AN_AMOUNT = re.compile(r"(?:\d|won|KRW)\s?$", re.IGNORECASE)  # "995 won| per share"
_YEAR = re.compile(r"-?(?:19|20)\d{2}")
_MONTH = (
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?"
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
)
_MONTH_BEFORE = re.compile(rf"\b(?:{_MONTH})\.?\s$", re.IGNORECASE)


def date_like(text: str, m: re.Match) -> bool:
    """A year (2024, not 2,024), or a day of the month (December 31): `m`'s group `n`."""
    return bool(
        _YEAR.fullmatch(m.group("n")) or _MONTH_BEFORE.search(text[max(0, m.start() - 11) : m.start()])
    )


def _per_share_before(text: str, start: int) -> bool:
    """A "per share" within 16 characters before an amount ("dividends per share of 995 won") that isn't
    the previous amount's own ("995 won per share, 53,453,142,300 won in total")."""
    lo = max(0, start - 16)
    return any(
        not _AFTER_AN_AMOUNT.search(text[max(0, lo + w.start() - 8) : lo + w.start()])
        for w in _EN_PER_SHARE_BEFORE.finditer(text[lo:start])
    )


def read_english_won(text: str) -> list[Amount]:
    """English won amounts, in `read_amounts`' form; per share when "per share" follows the amount, or
    comes just before it as no other amount's. Overlaps `read_amounts` on "N trillion won"."""
    out = []
    for m in _EN_WON.finditer(text):
        if date_like(text, m):
            continue
        number, step, negative = _parse(m.group("n"))
        scale = ENGLISH_SCALE.get((m.group("scale") or "").lower(), 1)
        per_share = m.group("ps") or _per_share_before(text, m.start())
        dim = "per_share" if per_share else "money"
        # per share is worded many ways ("won/share", "EPS: 995 won"): a money reading may match one
        out.append(Amount(number * scale, dim, step * scale, negative, m.group(), m.start(), dim == "money"))
    return out


def read_people(text: str) -> list[Amount]:
    """Counts of people (명, or employees and the like) and shares in Korean number words, in order."""
    out = []
    for m in _KO_COUNT.finditer(text):
        tokens = list(_KO_TOKEN.finditer(m.group("num")))
        plain = len(tokens) == 1 and not (tokens[0].group("small") or tokens[0].group("big"))
        if plain and m.group("unit") == "주":
            continue  # a plain share count: `read_amounts` reads it
        total, section, step = Decimal(0), Decimal(0), Decimal(1)
        for t in tokens:  # 1천5백만 = (1×1000 + 5×100) × 10^4
            n, digit, _ = _parse(t.group("n"))
            small = _SMALL.get(t.group("small") or "", 1)
            big = _BIG.get(t.group("big") or "", 1)
            section += n * small
            step = digit * small * big
            if t.group("big"):
                total, section = total + section * big, Decimal(0)
        value = total + section
        dim = "people" if m.group("unit") == "명" else "shares"
        out.append(Amount(value, dim, step, False, m.group(), m.start()))
    for m in _EN_COUNT.finditer(text):
        if _YEAR.fullmatch(m.group("n")) and _YEAR_BEFORE.search(text[max(0, m.start() - 8) : m.start()]):
            continue  # "In 2025 employees numbered ...": a year
        number, step, negative = _parse(m.group("n"))
        scale = _EN_SCALE.get((m.group("scale") or "").lower(), 1)
        dim = "shares" if m.group("noun").lower() == "shares" else "people"
        out.append(Amount(number * scale, dim, step * scale, negative, m.group(), m.start()))
    return sorted(out, key=lambda a: a.start)


def _claim_amounts(text: str, english: bool, *, people: bool = False) -> list[Amount]:
    """`read_amounts`, plus in English the won amounts it leaves out, plus counts of people when
    `people` (none read twice), in order."""
    amounts = read_amounts(text)
    for a in read_english_won(text) if english else []:
        if not any(_overlap(a, b) for b in amounts):
            amounts.append(a)
    if people:  # a count in number words is read whole, in place of the parts read as other amounts
        counts = read_people(text)
        amounts = [b for b in amounts if not any(_overlap(a, b) for a in counts)] + counts
        # a plain 원 amount may be a per-share figure written without 주당 ("보통주 배당금은 1,444원")
        amounts = [
            replace(a, maybe_per_share=True) if a.dim == "money" and a.step <= 1 else a for a in amounts
        ]
    return sorted(amounts, key=lambda a: a.start)


def _overlap(a: Amount, b: Amount) -> bool:
    return b.start < a.start + len(a.text) and a.start < b.start + len(b.text)


# ---------------------------------------------------------------- the tolerance (ADR 0051 decision 2)

AMOUNT_RTOL = Decimal("0.005")
PERCENT_ATOL = Decimal("0.05")
LEVELS = ("money", "per_share", "shares", "people")
# Held to a cited report fact in code, never left to the model (ADR 0068; ADR 0063 decision 9, % new)
FACT_DIMS = frozenset({"people", "shares", "percent"})
UNIT_SLIPS = tuple(Decimal(10) ** k for k in (1, 2, 3, 4, 6, 8, 12))


def matches(amount: Amount, value: Decimal) -> bool:
    """Whether a shown amount (magnitude) is `value`'s magnitude as displayed: rounded half up, or for
    amounts truncated, to the shown digit, and no further off than 0.5 % (amounts) or 0.05 %p."""
    target = abs(Decimal(value))
    gap = abs(target - amount.value)
    if amount.dim in LEVELS:
        if target == 0:
            return amount.value == 0
        if gap / target > AMOUNT_RTOL:
            return False
    elif gap > PERCENT_ATOL:
        return False
    rounded = (target / amount.step).quantize(Decimal(1), rounding=ROUND_HALF_UP) * amount.step
    truncated = Decimal(0) <= target - amount.value < amount.step
    return rounded == amount.value or (amount.dim in LEVELS and truncated)


# ---------------------------------------------------------------- periods named in claim text

_PERIOD_PHRASE = re.compile(
    r"(?P<iy>(?:19|20)\d{2})\s?[-.]\s?(?P<im>0?[369]|12)\s?[-.]\s?(?P<id>3[01])(?!\d)"  # 2025-06-30
    r"|FY\s?'?(?P<fy>(?:19|20)\d{2})"
    r"|(?:Q(?P<eq>[1-4])|H(?P<eh>[12]))\s?(?P<ey>(?:19|20)\d{2})"
    r"|(?P<y>(?:19|20)\d{2})\s?년?\s?(?:(?:누적|누계)\s?\(\s?)?(?:(?P<m1>1[0-2]|[1-9])\s?[~∼-]\s?(?P<m2>1[0-2]|[1-9])\s?월"
    r"|(?:1\s?[~∼-]\s?)?(?P<q>[1-4])\s?(?:분기|Q)|Q(?P<q2>[1-4])"
    r"|(?P<h>[상하])반기|H(?P<h2>[12])|(?P<annual>연간|사업연도)"
    r"|(?P<me>(?:12|3)(?=\s?월\s?(?:31\s?일|말))|[69](?=\s?월\s?(?:30\s?일|말)))\s?월\s?(?:3[01]\s?일|말))?",
    re.IGNORECASE,
)
_CUMULATIVE = re.compile(
    r"누적|누계|1\s?[~∼-]\s?[2-4]\s?분기|1\s?[~∼-]\s?(?:6|9|12)\s?월|year[- ]to[- ]date|cumulative"
    r"|nine months",
    re.I,
)
_LOSS = re.compile(r"손실|적자|유출|마이너스|loss|deficit|outflow|negative|minus", re.IGNORECASE)
_FALL = re.compile(r"감소|하락|줄|떨어|decrease|decline|fell|down|drop", re.IGNORECASE)
SIGN_WINDOW = 14  # characters before an amount where its sign word sits
# a loss word right after a level: "30조원 적자", "5조원의 손실", "5 trillion won loss"
_LOSS_AFTER = re.compile(
    r"\s?(?:의\s?)?(?:순\s?)?(?:적자|손실)|\s?(?:net\s)?(?:loss|deficit)\b", re.IGNORECASE
)
# where an amount's clause ends: the words after it up to here are about it
_CLAUSE_END = re.compile(r"[,;]|\.(?!\d)|\band\b|및|이며|이고|였고|했고|되었고", re.IGNORECASE)


@dataclass(frozen=True)
class Named:
    """A period a claim names: its year and the period label part it stands for (None: a year alone)."""

    year: int
    part: str | None  # Q1 Q2 Q3 Q4 H1 H2 FY
    cumulative: bool
    end: int
    start: int = 0


# a year right before a report's name names the report, not the period of an amount: a 2025 사업보고서
# gives the 2024 year-end as its opening value (task 6b.10e)
_REPORT_NAME = re.compile(
    r"\s?(?:년\s?)?(?:의\s?)?(?:사업|반기|분기)?\s?보고서|\s?(?:annual|half-year|quarterly)\s?report",
    re.IGNORECASE,
)


def _named_periods(text: str) -> list[Named]:
    out = []
    for m in _PERIOD_PHRASE.finditer(text):
        g = {k: v for k, v in m.groupdict().items() if v}
        if set(g) <= {"y"} and _REPORT_NAME.match(text, m.end()):
            continue
        year = int(g.get("iy") or g.get("fy") or g.get("ey") or g["y"])
        q = g.get("q") or g.get("q2") or g.get("eq")
        h = {"상": "1", "하": "2"}.get(g.get("h", ""), "") or g.get("h2") or g.get("eh")
        part = "FY" if ("fy" in g or "annual" in g) else (f"Q{q}" if q else (f"H{h}" if h else None))
        if "m1" in g:  # a month range: 1~9월 is nine months to date, 7~9월 the third quarter
            part = _month_part(int(g["m1"]), int(g["m2"]))
        elif "me" in g or "im" in g:  # 6월 30일, 6월 말, 2025-06-30: the report period ending then
            part = _month_part(1, int(g.get("me") or g["im"]))
        out.append(Named(year, part, False, m.end(), m.start()))
    return out


def _month_part(first: int, last: int) -> str:
    if first == 1 and last in (3, 6, 9, 12):
        return {3: "Q1", 6: "H1", 9: "Q3", 12: "FY"}[last]
    if last - first == 2 and last % 3 == 0:
        return f"Q{last // 3}"
    return "?"  # a range no report period is: not checked


@dataclass(frozen=True)
class Cited:
    """A value a claim cites, in base units, with what its period is."""

    id: str
    value: Decimal
    dim: str
    period: str | None
    kind: str | None
    years: frozenset[int]  # its own year, or a growth rate's inputs' years
    trend: int | None = None  # a change between periods: +1 up, −1 down, 0 flat; None for a level


def _cited_values(ids: Sequence[str], evidence: Evidence) -> list[Cited]:
    """Every value behind a claim's ids: figures, calculations and the calculations' inputs."""
    out: dict[str, Cited] = {}
    ledger = evidence.ledger

    def add(i: str) -> None:
        if i in out or i not in ledger:
            return
        o: Operand = ledger.get(i)
        years = {int(o.period[:4])} if o.period else set()
        for s in o.sources:
            if s != i and s in ledger:
                src = ledger.get(s)
                years |= {int(src.period[:4])} if src.period and not o.period else set()
        value = o.value * MONEY.get(o.unit, 1)
        out[i] = Cited(i, value, DIMENSIONS[o.unit], o.period, o.kind, frozenset(years), o.trend)
        for s in evidence.registry[i].inputs if i in evidence.registry else ():
            add(s)

    for i in ids:
        add(i)
    return list(out.values())


def _period_problem(named: Named | None, c: Cited, cumulative: bool) -> str:
    """Why the period named before an amount isn't the matched value's, or ''."""
    if named is None or not c.years:
        return ""
    if named.year not in c.years:
        return f"names {named.year}, the value is {c.period or sorted(c.years)}"
    if not c.period:  # a growth rate: its inputs' years are enough
        return ""
    m = PERIOD.match(c.period)
    part = m.group(2) if m else None
    wanted = named.part
    if wanted and wanted.startswith("Q") and cumulative:
        wanted = {"Q1": "Q1", "Q2": "H1", "Q3": "Q3", "Q4": "FY"}[wanted]
    if wanted == "?":
        return ""
    if wanted is None:  # a year alone reads as the year, or its end for a balance
        return "" if part == "FY" else f"names the year only, the value is {c.period}"
    if wanted != part:
        return f"names {named.year}{named.part}, the value is {c.period}"
    if c.kind == "ytd" and part == "Q3" and not cumulative:
        return f"{c.period} is nine months to date: say 누적"
    if c.kind == "three_month" and cumulative:
        return f"{c.period} is the quarter alone, not year to date"
    return ""


def _clause_after(text: str) -> str:
    """The words after an amount that are still about it: up to its clause's end."""
    m = _CLAUSE_END.search(text)
    return text[: m.start()] if m else text


def _clause_before(text: str) -> str:
    ends = list(_CLAUSE_END.finditer(text))
    return text[ends[-1].end() :] if ends else text


def _direction(before: str, after: str, english: bool) -> str | None:
    """'up' | 'down' | None: the direction word nearest the amount, on the side the language puts it
    first (Korean after, English before), else the other side."""
    last = [m.lastgroup for m in DIRECTION.finditer(_clause_before(before[-SIGN_WINDOW:]))]
    first = DIRECTION.search(after)
    sides = [last[-1] if last else None, first.lastgroup if first else None]
    for said in sides if english else reversed(sides):
        if said:
            return said
    return None


def _sign_ok(a: Amount, c: Cited, before: str, after: str, english: bool) -> bool:
    value = c.value
    if c.trend is not None:  # a change: a minus or a fall word says down, a rise word or neither up
        said = _direction(before, after, english)
        if a.negative and said == "up":
            return False
        down = a.negative or said == "down"
        return c.trend == 0 or down == (c.trend < 0)
    window = before[-SIGN_WINDOW:]
    loss = bool(_LOSS.search(window) or (a.dim in LEVELS and _LOSS_AFTER.match(after)))
    if a.negative:
        return value < 0
    if value < 0:
        return loss or (a.dim not in LEVELS and bool(_FALL.search(window)))
    return a.dim not in LEVELS or not loss


@dataclass(frozen=True)
class NumberCheck:
    problem: str  # "" | number_unit | number_sign | number_period | number_value
    detail: str = ""
    matched: frozenset[str] = frozenset()  # ids an amount matched
    flagged: tuple[str, ...] = ()  # amounts left to the model (the claim also cites a passage)


def compared_citations(text: str, ids: tuple[str, ...], evidence: Evidence) -> tuple[str, ...]:
    """The claim's ids, with one figure added for each company the claim names that none of them is
    about ("삼양식품이 셋 중 가장 큽니다" citing two of the three): that company's only figure for the
    item, period, kind and basis of a figure the claim cites (directly or as a calculation's input).
    Never a guess between two figures; a company with none stays uncited."""
    cited = {
        j
        for i in ids
        for j in (
            evidence.registry[i].inputs if i.startswith(CALC_PREFIX) and i in evidence.registry else (i,)
        )
        if j in evidence.ledger and j in evidence.registry and not j.startswith(CALC_PREFIX)
    }
    keys = {_item(j, evidence) for j in cited}
    if not keys:
        return ids
    have = set().union(*(source_companies(i, evidence.registry) for i in ids))
    named = {c.name for m in find_companies(text) if m.status == "covered" for c in m.companies}
    added = []
    for name in sorted(named - have):
        hits = [
            j
            for j in evidence.ledger.ids()
            if j not in ids
            and not j.startswith(CALC_PREFIX)
            and j in evidence.registry
            and evidence.registry[j].company == name
            and _item(j, evidence) in keys
        ]
        if len(hits) == 1:
            added.append(hits[0])
    return (*ids, *added)


def _item(j: str, evidence: Evidence) -> tuple[str, str | None, str | None, str | None]:
    """A figure's item, period, kind and basis: its label without the company and period."""
    o = evidence.ledger.get(j)
    company = evidence.registry[j].company or ""
    item = o.label.removeprefix(f"{company} ").removeprefix(f"{o.period} ")
    return item, o.period, o.kind, o.basis


_FROM_TO = re.compile(r"\s*에서\s*")  # between the two amounts of "A에서 B로"


def repair_citations(
    text: str, ids: Sequence[str], evidence: Evidence, *, english: bool = False, limit: int = 3
) -> tuple[tuple[str, ...], NumberCheck]:
    """The claim's ids, with a compared company's figure added (`compared_citations`) and up to `limit`
    ids added for amounts, and the number check on the ids it ends with. An id
    is added for an amount none of the claim's ids holds when exactly one other figure about the same
    companies matches it, as the check matches (a claim citing the decision filing for a count read
    from the year-end table). Never a calculation's id, never a pick between two matching figures."""
    ids = compared_citations(text, tuple(ids), evidence)
    check = check_numbers(text, ids, evidence, english=english)
    companies = set().union(*(source_companies(i, evidence.registry) for i in ids))
    while check.problem == "number_value" and limit > 0 and companies:
        shown = check.detail.removesuffix(" is none of the cited values")
        amount = next((a for a in _claim_amounts(text, english, people=True) if a.text == shown), None)
        if amount is None:
            break
        others = [
            i
            for i in evidence.ledger.ids()
            if i not in ids
            and not i.startswith(CALC_PREFIX)
            and source_companies(i, evidence.registry) & companies
        ]
        hits = {
            c.id
            for c in _cited_values(others, evidence)
            if c.id in others
            and (c.dim == amount.dim or (amount.maybe_per_share and c.dim == "per_share"))
            and matches(amount, c.value)
        }
        if len(hits) != 1:
            break
        ids = (*ids, *hits)
        limit -= 1
        check = check_numbers(text, ids, evidence, english=english)
    return ids, check


def check_numbers(text: str, ids: Sequence[str], evidence: Evidence, *, english: bool = False) -> NumberCheck:
    """Every amount in a claim against the values it cites (ADR 0051 decision 2). A period or direction
    word counts for an amount inside its clause; `english` says which side to read first."""
    cited = _cited_values(ids, evidence)
    # a report fact behind the claim (cited, or an input of a cited calculation; text facts too): its
    # 명, 주 and % amounts must match in code, with no passage to fall back on
    facts = _report_fact_behind(ids, evidence)
    if not cited and not facts:
        return NumberCheck("")
    has_passage = any(i in evidence.registry and evidence.registry[i].kind == "passage" for i in ids)
    named = _named_periods(text)
    matched: set[str] = set()
    flagged: list[str] = []
    previous_end = 0
    amounts = _claim_amounts(text, english, people=facts)
    for k, a in enumerate(amounts):
        if not cited and a.dim not in FACT_DIMS:
            continue  # only text facts cited: their rule alone applies
        end = a.start + len(a.text)
        before = text[previous_end : a.start]
        after = _clause_after(text[end : amounts[k + 1].start if k + 1 < len(amounts) else len(text)])
        previous_end = end
        ahead = next((n for n in reversed(named) if n.end <= a.start), None)
        if k and ahead is not None and ahead.end <= amounts[k - 1].start and _FROM_TO.fullmatch(before):
            # "2024년 말 기준 2023년 말 7,700,625주에서 4,468,561주로": the year before the first amount is
            # that amount's; the second takes the period named before it, if any
            ahead = next((n for n in reversed(named) if n.end <= ahead.start), None)
        behind = next((n for n in named if n.start >= end and n.end <= end + len(after)), None)
        phrase = (behind or ahead) if english else (ahead or behind)
        cumulative = bool(_CUMULATIVE.search(text[: a.start + len(a.text) + 6]))
        same = [c for c in cited if c.dim == a.dim or (a.maybe_per_share and c.dim == "per_share")]
        hits = [c for c in same if matches(a, c.value)]
        if not hits:
            slip = [c for c in cited if _same_level(a.dim, c.dim) and _slipped(a, c.value)]
            if slip:
                return NumberCheck("number_unit", f"{a.text} is {slip[0].id} at another scale")
            if has_passage and not (facts and a.dim in FACT_DIMS):
                flagged.append(a.text)
                continue
            return NumberCheck("number_value", f"{a.text} is none of the cited values")
        problems = [_period_problem(phrase, c, cumulative) for c in hits]
        fits = [c for c, p in zip(hits, problems, strict=True) if not p]
        if not fits:
            return NumberCheck("number_period", f"{a.text}: {problems[0]}")
        if not any(_sign_ok(a, c, before, after, english) for c in fits):
            return NumberCheck("number_sign", f"{a.text}: the sign disagrees with {fits[0].id}")
        matched |= {c.id for c in fits}
    return NumberCheck("", matched=frozenset(matched), flagged=tuple(flagged))


def _same_level(a: str, b: str) -> bool:
    """A unit slip is between amounts of one kind: money and per-share money, or shares, or people."""
    money = ("money", "per_share")
    return a in LEVELS and b in LEVELS and (a == b or (a in money and b in money))


def _report_fact_behind(ids: Sequence[str], evidence: Evidence) -> bool:
    todo, seen = list(ids), set()
    while todo:
        i = todo.pop()
        if i in seen or i not in evidence.registry:
            continue
        seen.add(i)
        source = evidence.registry[i]
        if source.dataset == "report_facts":
            return True
        todo += source.inputs
    return False


def _slipped(a: Amount, value: Decimal) -> bool:
    for k in UNIT_SLIPS:
        for scaled in (a.value * k, a.value / k):
            if scaled and matches(replace(a, value=scaled, step=a.step * scaled / a.value), value):
                return True
    return False


def recompute(calc_id: str, calculations: Sequence[Calculation], ledger: Ledger) -> str:
    """'' when a cited calculation reruns to the same value, else why not (a bug guard)."""
    held = next((c for c in calculations if c.id == calc_id), None)
    if held is None:
        return ""  # a derived figure gather made: checked there against get_financials
    try:
        again = run_calculation(held.op, [ledger.get(i) for i in held.input_ids], years=held.years)
    except CalculationError as exc:
        return f"rerun refused: {exc}"
    return "" if again.value == held.value else f"rerun gives {again.value}, not {held.value}"


# ---------------------------------------------------------------- the model's verdicts


class ClaimVerdict(StrictOutput):
    claim: int
    supported: bool
    unneeded: list[str]
    reason: str


class Verdicts(StrictOutput):
    """What the verify model fills (field meanings: `prompts/verify.md`)."""

    verdicts: list[ClaimVerdict]


def source_text(i: str, evidence: Evidence, english: bool) -> str:
    if i in evidence.texts:
        return evidence.texts[i]
    source = evidence.registry[i]
    if source.kind == "calculation":  # with what it is and the figures it took
        o = evidence.ledger.get(i)
        head = f"{i} | calculation ({o.basis or '-'}, {o.period or '-'}): {source.detail}"
        inputs = [f"  input {source_text(j, evidence, english)}{_exact(j, evidence)}" for j in source.inputs]
        return "\n".join([head, *inputs])
    o = evidence.ledger.get(i)
    shown = show_amount(o.value, o.unit, english=english)
    return f"{i} | {o.label} ({o.basis or '-'}) | {o.kind or '-'} | {shown}"


def _exact(i: str, evidence: Evidence) -> str:
    """A calculation input's value as stored, unrounded: the shown amount is rounded for display, and a
    result redone from it can differ in its last digits (my-013, ADR 0076)."""
    if i not in evidence.ledger or i.startswith(CALC_PREFIX):
        return ""
    v = evidence.ledger.get(i).value
    shown = f"{int(v):,}" if v == v.to_integral_value() else f"{v.normalize():,f}"
    return f" (exact: {shown}{evidence.ledger.get(i).unit})"


def user_message(
    items: Sequence[tuple[int, Claim, tuple[str, ...]]], evidence: Evidence, english: bool
) -> str:
    blocks = []
    for n, claim, flagged in items:
        sources = "\n\n".join(source_text(i, evidence, english) for i in claim.source_ids)
        flag = f"\nAmounts not among the cited figures: {', '.join(flagged)}" if flagged else ""
        blocks.append(f"Claim {n}: {claim.text}\nCited ids: {', '.join(claim.source_ids)}{flag}\n{sources}")
    return as_data("claims", "\n\n=====\n\n".join(blocks)) + "\nVerdict language: English."


# ---------------------------------------------------------------- the node


@dataclass
class _Work:
    claim: Claim
    flagged: tuple[str, ...] = ()
    matched: frozenset[str] = frozenset()
    cited: tuple[str, ...] = ()  # the claim's ids as written


def _fold(claim: Claim, evidence: Evidence) -> Claim:
    inputs = {
        s for i in claim.source_ids if i.startswith(CALC_PREFIX) and i in evidence.registry
        for s in evidence.registry[i].inputs
    }  # fmt: skip
    kept = tuple(i for i in claim.source_ids if i not in inputs)
    return replace(claim, source_ids=kept or claim.source_ids)


def verify(
    answer: Answer,
    evidence: Evidence,
    u: Understanding,
    *,
    providers: Mapping[str, Provider],
    budgets: Sequence[Budget],
) -> Answer:
    """The checked answer with its final outcome (see the module docstring)."""
    english = answer.language == "en"
    drops = list(answer.drops)

    def drop(claim: Claim, reason: str, detail: str = "", cited: tuple[str, ...] = ()) -> None:
        # `cited`: the ids as the claim was written, before folding or removing unneeded ones (task 6b.3)
        drops.append(Drop(claim.text, reason, detail, stage="verify", source_ids=cited or claim.source_ids))

    work: list[_Work] = []
    for written in answer.claims:
        claim = _fold(written, evidence)
        cited = written.source_ids
        bad = next(
            (
                p
                for i in claim.source_ids
                if i.startswith(CALC_PREFIX) and (p := recompute(i, answer.calculations, evidence.ledger))
            ),
            "",
        )
        if bad:
            drop(claim, "calc_mismatch", bad, cited)
            continue
        ids, check = repair_citations(claim.text, claim.source_ids, evidence, english=english)
        if check.problem:
            drop(claim, check.problem, check.detail, cited)
            continue
        if ids != claim.source_ids:
            log.info("citation_added", extra={"fields": {"added": list(ids[len(claim.source_ids) :])}})
            claim = replace(claim, source_ids=ids)
        work.append(_Work(claim, check.flagged, check.matched, cited))

    verdict_call: CallResult[Verdicts] | None = None
    if work:
        items = [(n, w.claim, w.flagged) for n, w in enumerate(work, 1)]
        verdict_call = call(
            ROLES["verify"],
            prompt=load_prompt(PROMPT),
            user=user_message(items, evidence, english),
            schema=Verdicts,
            providers=providers,
            budgets=budgets,
        )
        work = _apply(work, verdict_call.output, evidence, drop, drops, english=english)

    kept = [w.claim for w in work]
    caveats = _caveats(answer.caveats, kept, drops, english)
    # a figure gap generate left out for a claim stating it comes back if that claim was dropped
    back = [
        g
        for g, gap in evidence.soft_gaps.items()
        if g in evidence.gaps and g not in answer.missing and not gap_covered(gap, kept, evidence.registry)
    ]
    missing = [*back, *answer.missing]
    missing += _not_covered(kept, evidence, u, answer.language, missing)
    missing += _dropped_lines(drops, answer.language, refused=not kept)
    text, numbers, lines = render(kept, evidence.registry, english=english)
    outcome = "refuse" if not kept else ("partial" if missing else "answer")
    verified = replace(
        answer,
        outcome=outcome,
        claims=tuple(kept),
        text=text if kept else "",
        citations=tuple(lines),
        numbers=numbers,
        missing=tuple(dict.fromkeys(missing)),
        caveats=caveats,
        drops=tuple(drops),
        verify_call=verdict_call,
    )
    counts = Counter(d.reason for d in drops if d.stage == "verify")
    log.info(
        "answer_verified",
        extra={"fields": {"outcome": outcome, "claims": len(kept), "dropped": dict(counts)}},
    )
    return verified


def _caveats(
    caveats: Sequence[str], kept: Sequence[Claim], drops: list[Drop], english: bool
) -> tuple[str, ...]:
    """Generate's notes that may stand (task 6a.18). A note is cited by nothing, so it may only qualify
    the kept claims: none stands beside a refusal, and every amount it states must be one a kept claim
    states (a dropped claim's figure must not come back as a note)."""
    stated = [a for c in kept for a in _claim_amounts(c.text, english)]
    out = []
    for note in caveats:
        reason = "" if kept else "note_without_claims"
        if not reason and not all(_restated(a, stated) for a in _claim_amounts(note, english)):
            reason = "note_amount"
        if reason:
            drops.append(Drop(note, reason, "", stage="verify", target="note"))
        else:
            out.append(note)
    return tuple(out)


def _restated(a: Amount, stated: Sequence[Amount]) -> bool:
    """Whether a note's amount is one a kept claim states, either written more precisely than the
    other (300.87조원 and 300,870,123,456,789 won)."""
    money = {"money", "per_share"}
    return any(
        (a.dim == k.dim or {a.dim, k.dim} <= money) and (matches(a, k.value) or matches(k, a.value))
        for k in stated
    )


def _apply(
    work: list[_Work], verdicts: Verdicts, evidence: Evidence, drop, drops: list[Drop], *, english: bool
) -> list[_Work]:
    by_claim: dict[int, ClaimVerdict] = {}
    for v in verdicts.verdicts:
        held = by_claim.get(v.claim)
        if held is None:
            by_claim[v.claim] = v
        else:  # two verdicts for one claim: the stricter, and every id either calls unneeded
            supported = held.supported and v.supported
            unneeded = list(dict.fromkeys([*held.unneeded, *v.unneeded]))
            by_claim[v.claim] = held.model_copy(update={"supported": supported, "unneeded": unneeded})
    kept: list[_Work] = []
    for n, w in enumerate(work, 1):
        v = by_claim.get(n)
        if v is None:
            drop(w.claim, "unverified", "no verdict", w.cited)
            continue
        if not v.supported:
            drop(w.claim, "unsupported", v.reason, w.cited)
            continue
        ids = list(w.claim.source_ids)
        for raw in v.unneeded:
            if raw in ids and raw not in w.matched and len(ids) > 1:
                ids.remove(raw)
                drops.append(Drop(raw, "unneeded_citation", w.claim.text, "verify", "citation", (raw,)))
        claim = replace(w.claim, source_ids=tuple(ids))
        if len(ids) != len(w.claim.source_ids):
            # an amount still flagged rests on a passage left in, which the model judged with the claim;
            # with no passage left, check_numbers reports it as a problem itself
            check = check_numbers(claim.text, claim.source_ids, evidence, english=english)
            if check.problem:
                drop(claim, check.problem, check.detail, w.cited)
                continue
        if over := citation_cap(claim, evidence):
            drop(claim, "citation_cap", over, w.cited)
            continue
        kept.append(_Work(claim))
    return kept


def citation_cap(claim: Claim, evidence: Evidence) -> str:
    """Why the claim's ids break the cap, or '' (ADR 0076). A side is what a source is about: its company
    and period (its filing when it has no period); a calculation is about its inputs' sides. A claim
    about one side keeps at most 3 ids; one about two or more (a comparison, a trend) at most 2 ids
    touching each side, a calculation counting against every side it spans, and 6 in all."""
    touched = {i: _sides(i, evidence) for i in claim.source_ids}
    sides = set().union(*touched.values())
    if len(sides) < 2:
        return f"{len(touched)} ids" if len(touched) > MAX_IDS else ""
    if len(touched) > MAX_IDS_SPANNING:
        return f"{len(touched)} ids"
    for side in sides:
        n = sum(side in s for s in touched.values())
        if n > MAX_IDS_PER_SIDE:
            return f"{n} ids on {side[0]} {side[1]}"
    return ""


def _sides(i: str, evidence: Evidence) -> set[tuple[str | None, str]]:
    """A source's sides. A calculation code knows the period of (a derived Q4, a ratio within one
    period) is that period, for each company its inputs are about; any other is its inputs' sides."""
    source = evidence.registry[i]
    if source.kind == "calculation":
        period = evidence.ledger.get(i).period if i in evidence.ledger else None
        inner = set().union(*(_sides(j, evidence) for j in source.inputs))
        return {(company, period) for company, _ in inner} if period else inner
    key = source.period or source.rcept_no
    return {(source.company, key)} if key else set()


def _companies(claim: Claim, evidence: Evidence) -> set[str]:
    out: set[str] = set()
    stack = list(claim.source_ids)
    while stack:
        source = evidence.registry[stack.pop()]
        if source.company:
            out.add(source.company)
        stack += source.inputs
    return out


def is_drop_line(line: str) -> bool:
    """Whether a missing line is one verify adds for dropped claims (generic or named, ADR 0064): it
    says a claim was left out, not a gap the answer found."""
    if line in DROPPED_LINE.values():
        return True
    for template in (t for pair in DROPPED_ABOUT.values() for t in pair):
        head, tail = template.split("{about}")
        if line.startswith(head) and line.endswith(tail) and len(line) > len(head) + len(tail):
            return True
    return False


def _about(text: str, english: bool) -> str:
    """The corpus companies and periods a claim names, in house form ('' when it names no company)."""
    names = [
        english_name(m.companies[0]) if english else m.companies[0].name
        for m in find_companies(text)
        if m.status == "covered"
    ]
    if not names:
        return ""
    joined = "·".join(names[:MAX_NAMED_COMPANIES])
    if len(names) > MAX_NAMED_COMPANIES:
        joined += " and others" if english else " 외"
    periods = []
    for n in _named_periods(text):
        if n.part == "?":
            continue
        label = f"{n.year}{n.part}" if n.part else None
        shown = (
            (_en_period(label) if english else _ko_period(label))
            if label
            else (str(n.year) if english else f"{n.year}년")
        )
        periods.append(shown)
    periods = list(dict.fromkeys(periods))
    return " ".join([joined, *(["·".join(periods)] if periods else [])])


def _dropped_lines(drops: Sequence[Drop], language: str, *, refused: bool) -> list[str]:
    """One line per distinct set of companies and periods verify's dropped claims were about, at most
    MAX_NAMED_DROPS; generate's drops, claims naming no company and any past the cap share the generic
    line (ADR 0064)."""
    english = language == "en"
    claims = [d for d in drops if d.target == "claim" and d.what]
    named: list[str] = []
    generic = False
    for d in claims:
        about = _about(d.what, english) if d.stage == "verify" else ""
        if not about or (about not in named and len(named) >= MAX_NAMED_DROPS):
            generic = True
        elif about not in named:
            named.append(about)
    template = DROPPED_ABOUT[language][1 if refused else 0]
    return [template.format(about=a) for a in named] + ([DROPPED_LINE[language]] if generic else [])


def _not_covered(
    kept: Sequence[Claim], evidence: Evidence, u: Understanding, language: str, missing
) -> list[str]:
    covered = set().union(*(_companies(c, evidence) for c in kept)) if kept else set()
    return [
        NOT_COVERED_LINE[language].format(name=c.name)
        for c in u.companies
        if c.name not in covered and not any(m.startswith(c.name) for m in missing)
    ]


__all__ = [
    "REFUSE",
    "Verdicts",
    "check_numbers",
    "is_drop_line",
    "matches",
    "read_amounts",
    "read_english_won",
    "verify",
]
