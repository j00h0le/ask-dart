"""The test set format (SPEC §12.2, ADR 0020, 0024): one JSON object per line in a `.jsonl` file.

    {"id": "num-001", "question": "삼성전자의 2025년 연결 매출액은?", "language": "ko",
     "type": "number", "set": "development", "outcome": "answer",
     "answer": "333조 6,059억원",
     "sources": [{"rcept_no": "20260310000123",
                  "section": ["II. 사업의 내용", "2. 주요 제품 및 서비스"], "page": null,
                  "quote": "총 계 | 3,336,059"}],
     "query": {"companies": ["005930"], "periods": ["2025FY"], "date_range": null, "basis": "연결"},
     "title_overlap": "high", "figures": [{"label": "매출액", "value": 3336059, "unit": "억원"}],
     "tags": [], "turns": [], "duplicate_of": null}

- `sources`: where the answer is, each with a short verbatim quote copied from the filing (a
  sentence, or a figure with its row label). A retrieved chunk is a hit when it contains the quote
  (scoring.py). Unanswerable and clarify questions have none. A source may list `also`: the same
  fact elsewhere (`{rcept_no, section, page, quote}` each), e.g. the comparative column of a later
  report, or the original of a corrected filing; finding any one of them finds the source.
- `title_overlap`: "high" when the question reuses its source section's title words, else "low"
  (so a search layer's gain can be split by it). Required when there are sources.
- `figures`: expected numbers as {label, value, unit}, value as written in the filing's unit.
- `missing`: for a partial answer, what the filings can't supply (required for partial only).
- `clarify_options`: for a clarify outcome, the readings to ask between (two or more, clarify only).
- `tags`: any of TAGS, for counting and slicing (e.g. "ds002" for the structured-data topics).
- `query`: the expected typed form of the question: companies by stock code, periods as
  `<year><Q1|H1|Q3|FY>`, or a date range `["2026-01-01", "2026-06-30"]` for event filings, basis.
- `turns`: earlier conversation turns for follow-ups, oldest first, as {"role": "user" |
  "assistant", "text": "..."}.
- `duplicate_of`: for an English duplicate, the id of the Korean question it repeats.

Probe and notes sets (task 6a.2a, ADR 0047) use the same format in their own files
(`probes.jsonl`, `notes_set.jsonl`), with `set` "probe" or "notes":
- `split`: "tuning" or "judging", required on every probe and only there. The score cutoff is
  tuned on the tuning half; refusal rates are read on the judging half (ADR 0055).
- `query` may add what the question names but the corpus can't resolve, in the resolver's terms
  (`backend/agent/resolve.py`): `not_covered`, names as written for companies outside the corpus;
  `ambiguous`, {name as written: [candidate stock codes]}; `missing_periods`, period labels or
  `YYYY-MM-DD..YYYY-MM-DD` event ranges the corpus doesn't hold. A period is labelled by the report
  it would need, as the resolver does: a fourth quarter is the FY report (2026 Q4 → "2026FY"), and
  2021–2022 sit in the 2023 report's earlier columns, so they go in `periods` as "2023FY".

The research set (`research_set.jsonl`, task L.18, ADR 0079) uses it too, with `set` "research" and its
own four types (RESEARCH_TYPES).

Loading checks every field, so a typo fails loudly instead of scoring as a miss.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

LANGUAGES = frozenset({"ko", "en"})
RESEARCH_TYPES = frozenset({"grid", "find_explain", "what_why", "event_trace"})
TYPES = RESEARCH_TYPES | frozenset(
    {
        "text",
        "number",
        "comparison",
        "multi_year",
        "recent_quarter",
        "query_understanding",
        "partial",
        "unanswerable",
        "follow_up",
        "event",
    }
)
SETS = frozenset({"development", "held_out", "probe", "notes", "research"})
SPLITS = frozenset({"tuning", "judging"})
OUTCOMES = frozenset({"answer", "partial", "refuse", "clarify"})
ROLES = frozenset({"user", "assistant"})
BASES = frozenset({"연결", "별도"})
PERIOD = re.compile(r"^\d{4}(Q1|H1|Q3|FY)$")
STOCK_CODE = re.compile(r"^\d{6}$")
RCEPT_NO = re.compile(r"^\d{14}$")
OVERLAP = frozenset({"high", "low"})
TAGS = frozenset(
    {
        "ds002",  # a topic DART's structured report data also covers (task 3.4, step 9)
        "tempting",  # search finds plausible but wrong evidence
        "false_premise",
        "injection",  # instructions inside the question
        "unit_trap",  # sources in different units
        "negation",
        "bank",  # bank accounts (no 매출액)
        "separate_basis",  # 별도 statements asked for
        "no_period",  # no period given: the latest filing in the snapshot is meant
        "uncovered_company",  # probes (ADR 0047): a company outside the corpus
        "uncovered_period",  # a period the corpus doesn't hold
        "near_miss",  # a metric next to one the filing reports, but not it
        "ambiguous_name",  # a name that fits several companies
    }
)
FIELDS = {"id", "question", "language", "type", "set", "outcome", "answer", "sources", "query"}
OPTIONAL = {
    "turns",
    "duplicate_of",
    "title_overlap",
    "figures",
    "missing",
    "clarify_options",
    "tags",
    "split",
}
QUERY_FIELDS = {"companies", "periods", "date_range", "basis"}
QUERY_OPTIONAL = {"not_covered", "ambiguous", "missing_periods"}
DATE_SPAN = re.compile(r"^(\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})$")
LOCATION_KEYS = {"rcept_no", "section", "page", "quote"}


class InvalidTestset(ValueError):
    """A test set line that doesn't follow the format; the message names the line and field."""


@dataclass(frozen=True)
class Source:
    rcept_no: str
    section: tuple[str, ...]
    page: int | None
    quote: str
    also: tuple[Source, ...] = ()  # the same fact elsewhere; any one found finds the source


@dataclass(frozen=True)
class Figure:
    label: str
    value: int | float
    unit: str


@dataclass(frozen=True)
class ExpectedQuery:
    companies: tuple[str, ...]  # stock codes
    periods: tuple[str, ...]  # e.g. "2025FY", "2026Q3"
    date_range: tuple[date, date] | None
    basis: str | None
    not_covered: tuple[str, ...] = ()  # names as written, outside the corpus (probes)
    ambiguous: tuple[tuple[str, tuple[str, ...]], ...] = ()  # (name, candidate codes) pairs
    missing_periods: tuple[str, ...] = ()  # labels or "from..to" ranges the corpus lacks


@dataclass(frozen=True)
class Turn:
    role: str
    text: str


@dataclass(frozen=True)
class Question:
    id: str
    question: str
    language: str
    type: str
    set: str
    outcome: str
    answer: str
    sources: tuple[Source, ...]
    query: ExpectedQuery
    turns: tuple[Turn, ...] = ()
    duplicate_of: str | None = None
    title_overlap: str | None = None
    figures: tuple[Figure, ...] = ()
    missing: tuple[str, ...] = ()
    clarify_options: tuple[str, ...] = ()
    tags: frozenset[str] = frozenset()
    split: str | None = None  # probes only: "tuning" or "judging"


def _require(ok: bool, where: str, message: str) -> None:
    if not ok:
        raise InvalidTestset(f"{where}: {message}")


def _choice(value: object, allowed: frozenset[str], where: str, name: str) -> str:
    _require(value in allowed, where, f"{name} {value!r} is not one of {sorted(allowed)}")
    return str(value)


def _text(value: object, where: str, name: str) -> str:
    _require(isinstance(value, str) and value.strip() != "", where, f"{name} must be non-empty text")
    return value


def _source(raw: object, where: str, nested: bool = False) -> Source:
    _require(isinstance(raw, dict), where, "each source must be an object")
    allowed = LOCATION_KEYS if nested else LOCATION_KEYS | {"also"}
    _require(LOCATION_KEYS <= set(raw) <= allowed, where, f"source keys {sorted(raw)}")
    _require(RCEPT_NO.match(str(raw["rcept_no"])) is not None, where, f"rcept_no {raw['rcept_no']!r}")
    section = raw["section"]
    _require(isinstance(section, list) and section, where, "source section must be a non-empty list")
    page = raw["page"]
    _require(page is None or (isinstance(page, int) and page >= 1), where, f"page {page!r}")
    also = raw.get("also", [])
    _require(isinstance(also, list), where, "also must be a list of locations")
    return Source(
        raw["rcept_no"],
        tuple(_text(s, where, "section title") for s in section),
        page,
        _text(raw["quote"], where, "quote"),
        tuple(_source(a, where, nested=True) for a in also),
    )


def _texts(raw: object, where: str, name: str) -> tuple[str, ...]:
    _require(isinstance(raw, list), where, f"{name} must be a list")
    return tuple(_text(t, where, name) for t in raw)


def _figure(raw: object, where: str) -> Figure:
    _require(
        isinstance(raw, dict) and set(raw) == {"label", "value", "unit"},
        where,
        "figure is {label, value, unit}",
    )
    value = raw["value"]
    _require(isinstance(value, int | float) and not isinstance(value, bool), where, f"figure value {value!r}")
    return Figure(_text(raw["label"], where, "figure label"), value, _text(raw["unit"], where, "figure unit"))


def _query(raw: object, where: str) -> ExpectedQuery:
    _require(isinstance(raw, dict), where, "query must be an object")
    _require(QUERY_FIELDS <= set(raw) <= QUERY_FIELDS | QUERY_OPTIONAL, where, f"query keys {sorted(raw)}")
    companies = raw["companies"]
    _require(isinstance(companies, list), where, "query companies must be a list")
    _stock_codes(companies, where)
    periods = raw["periods"]
    _require(isinstance(periods, list), where, "query periods must be a list")
    for period in periods:
        _require(PERIOD.match(str(period)) is not None, where, f"period {period!r} (use e.g. 2025FY)")
    date_range = None
    if raw["date_range"] is not None:
        _require(
            isinstance(raw["date_range"], list) and len(raw["date_range"]) == 2,
            where,
            "date_range must be [from, to]",
        )
        try:
            start, end = (date.fromisoformat(d) for d in raw["date_range"])
        except (TypeError, ValueError) as exc:
            raise InvalidTestset(f"{where}: date_range {raw['date_range']!r}: {exc}") from exc
        _require(start <= end, where, f"date_range starts after it ends: {raw['date_range']}")
        date_range = (start, end)
    basis = raw["basis"]
    _require(basis is None or basis in BASES, where, f"basis {basis!r} is not 연결, 별도 or null")
    ambiguous = raw.get("ambiguous", {})
    _require(isinstance(ambiguous, dict), where, "ambiguous must be {name: [stock codes]}")
    for name, codes in ambiguous.items():
        _text(name, where, "ambiguous name")
        _require(
            isinstance(codes, list) and codes, where, f"candidates for {name!r} must be a non-empty list"
        )
        _stock_codes(codes, where)
    missing_periods = _texts(raw.get("missing_periods", []), where, "missing_periods")
    for label in missing_periods:
        _require(
            _is_period_or_span(label), where, f"missing period {label!r} (e.g. 2026FY or from..to dates)"
        )
    return ExpectedQuery(
        tuple(companies),
        tuple(periods),
        date_range,
        basis,
        not_covered=_texts(raw.get("not_covered", []), where, "not_covered"),
        ambiguous=tuple((name, tuple(codes)) for name, codes in ambiguous.items()),
        missing_periods=missing_periods,
    )


def _stock_codes(codes: list[object], where: str) -> None:
    for code in codes:
        _require(STOCK_CODE.match(str(code)) is not None, where, f"company {code!r} is not a stock code")


def _is_period_or_span(label: str) -> bool:
    if PERIOD.match(label):
        return True
    span = DATE_SPAN.match(label)
    if span is None:
        return False
    try:
        start, end = (date.fromisoformat(d) for d in span.groups())
    except ValueError:
        return False
    return start <= end


def parse_question(raw: object, where: str) -> Question:
    """One test set line, checked field by field."""
    _require(isinstance(raw, dict), where, "each line must be a JSON object")
    missing = FIELDS - set(raw)
    _require(not missing, where, f"missing {sorted(missing)}")
    unknown = set(raw) - FIELDS - OPTIONAL
    _require(not unknown, where, f"unknown fields {sorted(unknown)}")
    where = f"{where} ({raw['id']})"
    outcome = _choice(raw["outcome"], OUTCOMES, where, "outcome")
    sources = raw["sources"]
    _require(isinstance(sources, list), where, "sources must be a list")
    if outcome in ("answer", "partial"):
        _require(bool(sources), where, f"an {outcome!r} question needs at least one source")
    turns = raw.get("turns", [])
    _require(isinstance(turns, list), where, "turns must be a list")
    for turn in turns:
        _require(isinstance(turn, dict) and set(turn) == {"role", "text"}, where, "turn is {role, text}")
    duplicate_of = raw.get("duplicate_of")
    _require(duplicate_of is None or isinstance(duplicate_of, str), where, "duplicate_of must be an id")
    overlap = raw.get("title_overlap")
    if sources:
        overlap = _choice(overlap, OVERLAP, where, "title_overlap")
    missing_parts = _texts(raw.get("missing", []), where, "missing")
    _require(bool(missing_parts) == (outcome == "partial"), where, "missing is required for partial only")
    options = _texts(raw.get("clarify_options", []), where, "clarify_options")
    if outcome == "clarify":
        _require(len(options) >= 2, where, "a clarify question needs two or more clarify_options")
    else:
        _require(not options, where, "clarify_options are for clarify questions only")
    figures = raw.get("figures", [])
    _require(isinstance(figures, list), where, "figures must be a list")
    tags = _texts(raw.get("tags", []), where, "tags")
    for tag in tags:
        _choice(tag, TAGS, where, "tag")
    _require(
        (raw["set"] == "research") == (raw["type"] in RESEARCH_TYPES),
        where,
        "the research set and its types go together",
    )
    split = raw.get("split")
    if raw["set"] == "probe":
        _require(split is not None, where, "a probe needs split (tuning or judging)")
        split = _choice(split, SPLITS, where, "split")
    else:
        _require(split is None, where, "split is for probes only")
    return Question(
        id=_text(raw["id"], where, "id"),
        question=_text(raw["question"], where, "question"),
        language=_choice(raw["language"], LANGUAGES, where, "language"),
        type=_choice(raw["type"], TYPES, where, "type"),
        set=_choice(raw["set"], SETS, where, "set"),
        outcome=outcome,
        answer=_text(raw["answer"], where, "answer"),
        sources=tuple(_source(s, where) for s in sources),
        query=_query(raw["query"], where),
        turns=tuple(
            Turn(_choice(t["role"], ROLES, where, "role"), _text(t["text"], where, "turn text"))
            for t in turns
        ),
        duplicate_of=duplicate_of,
        title_overlap=overlap,
        figures=tuple(_figure(f, where) for f in figures),
        missing=missing_parts,
        clarify_options=options,
        tags=frozenset(tags),
        split=split,
    )


def load_testset(path: Path) -> list[Question]:
    """Every question in the file, in order. Ids must be unique, and an English duplicate must
    point at a question in the same file."""
    questions = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        where = f"{path.name} line {n}"
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            raise InvalidTestset(f"{where}: not valid JSON ({exc.msg})") from exc
        questions.append(parse_question(raw, where))
    ids = [q.id for q in questions]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    _require(not duplicates, path.name, f"duplicate ids {duplicates}")
    for q in questions:
        if q.duplicate_of is not None:
            _require(q.duplicate_of in ids, path.name, f"{q.id} duplicates unknown id {q.duplicate_of!r}")
    return questions
