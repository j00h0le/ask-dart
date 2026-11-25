"""The test set format (SPEC §12.2, ADR 0020, 0024): one JSON object per line in a `.jsonl` file.

    {"id": "num-001", "question": "삼성전자의 2025년 연결 매출액은?", "language": "ko",
     "type": "number", "set": "development", "outcome": "answer",
     "answer": "333조 6,059억원",
     "sources": [{"rcept_no": "20260310000123",
                  "section": ["II. 사업의 내용", "2. 주요 제품 및 서비스"], "page": null,
                  "quote": "총 계 | 3,336,059"}],
     "query": {"companies": ["005930"], "periods": ["2025FY"], "date_range": null, "basis": "연결"},
     "turns": [], "duplicate_of": null}

- `sources`: where the answer is, each with a short verbatim quote copied from the filing (a
  sentence, or a figure with its row label). A retrieved chunk is a hit when it contains the quote
  (scoring.py). Unanswerable and clarify questions have none.
- `query`: the expected typed form of the question: companies by stock code, periods as
  `<year><Q1|H1|Q3|FY>`, or a date range `["2026-01-01", "2026-06-30"]` for event filings, basis.
- `turns`: earlier conversation turns for follow-ups, oldest first, as {"role": "user" |
  "assistant", "text": "..."}.
- `duplicate_of`: for an English duplicate, the id of the Korean question it repeats.

Loading checks every field, so a typo fails loudly instead of scoring as a miss.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

LANGUAGES = frozenset({"ko", "en"})
TYPES = frozenset(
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
SETS = frozenset({"development", "held_out"})
OUTCOMES = frozenset({"answer", "partial", "refuse", "clarify"})
ROLES = frozenset({"user", "assistant"})
BASES = frozenset({"연결", "별도"})
PERIOD = re.compile(r"^\d{4}(Q1|H1|Q3|FY)$")
STOCK_CODE = re.compile(r"^\d{6}$")
RCEPT_NO = re.compile(r"^\d{14}$")
FIELDS = {"id", "question", "language", "type", "set", "outcome", "answer", "sources", "query"}
OPTIONAL = {"turns", "duplicate_of"}


class InvalidTestset(ValueError):
    """A test set line that doesn't follow the format; the message names the line and field."""


@dataclass(frozen=True)
class Source:
    rcept_no: str
    section: tuple[str, ...]
    page: int | None
    quote: str


@dataclass(frozen=True)
class ExpectedQuery:
    companies: tuple[str, ...]  # stock codes
    periods: tuple[str, ...]  # e.g. "2025FY", "2026Q3"
    date_range: tuple[date, date] | None
    basis: str | None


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


def _require(ok: bool, where: str, message: str) -> None:
    if not ok:
        raise InvalidTestset(f"{where}: {message}")


def _choice(value: object, allowed: frozenset[str], where: str, name: str) -> str:
    _require(value in allowed, where, f"{name} {value!r} is not one of {sorted(allowed)}")
    return str(value)


def _text(value: object, where: str, name: str) -> str:
    _require(isinstance(value, str) and value.strip() != "", where, f"{name} must be non-empty text")
    return value


def _source(raw: object, where: str) -> Source:
    _require(isinstance(raw, dict), where, "each source must be an object")
    _require(set(raw) == {"rcept_no", "section", "page", "quote"}, where, f"source keys {sorted(raw)}")
    _require(RCEPT_NO.match(str(raw["rcept_no"])) is not None, where, f"rcept_no {raw['rcept_no']!r}")
    section = raw["section"]
    _require(isinstance(section, list) and section, where, "source section must be a non-empty list")
    page = raw["page"]
    _require(page is None or (isinstance(page, int) and page >= 1), where, f"page {page!r}")
    return Source(
        raw["rcept_no"],
        tuple(_text(s, where, "section title") for s in section),
        page,
        _text(raw["quote"], where, "quote"),
    )


def _query(raw: object, where: str) -> ExpectedQuery:
    _require(isinstance(raw, dict), where, "query must be an object")
    _require(set(raw) == {"companies", "periods", "date_range", "basis"}, where, f"query keys {sorted(raw)}")
    companies = raw["companies"]
    _require(isinstance(companies, list), where, "query companies must be a list")
    for code in companies:
        _require(STOCK_CODE.match(str(code)) is not None, where, f"company {code!r} is not a stock code")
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
    return ExpectedQuery(tuple(companies), tuple(periods), date_range, basis)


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
