"""Citations built in code (task 6a.8, ADR 0007, 0021, 0042): the model cites source ids, code renders them.

    reg = Registry()
    reg.add(Source(id, kind, rcept_no, company, report_name, section_path, detail=..., inputs=...))
    reg.resolve(raw)            # → Resolution(ids, repaired): known ids only
    reg.resolve_all(raws)       # → ids, how many were repaired, which were dropped
    numbers, lines = render_citations(reg, ids)

Source ids (one per thing cited, ADR 0042, 0049):
- a passage: `rcept_no#chunk_index`
- a statement figure's table cell: `rcept_no#chunk_index:rNcM`
- a figure from DART's structured data (no cell found): `rcept_no#finN:kind`
- a DART report fact (DS002 / DS005, task 6b.10e): `rcept_no#<item code><row number>:<DART field>`, a
  derived headcount `rcept_no#empt:sm` (`backend.agent.report_facts`)
- a calculation: `calc:N` (`backend.agent.calculate`)

**Repair before the unknown-id rule.** Models write a known id in near-miss shapes; RAGFlow repairs
about seven (`research/findings/agentic-rag-references.md`). Each shape below is normalised, and only
an id the registry holds comes out: full-width characters (NFKC), wrapping brackets and quotes
(`[..]`, `(..)`, `【..】`), label prefixes (`ID:`, `ref=`, `source:`, `출처:`), stray spaces, several
ids in one string (`,` `;` `、`), a range of passages in one filing (`#12-14`, at most five), and
spelling of calculation and cell ids (`CALC 1`, `:R3C0`). What still matches nothing is dropped; the
caller drops the claim and counts both.

**Rendering:** section path plus a link to the filing in DART's viewer (ADR 0021); a cell names its row
and column, structured data is marked as such, and a calculation shows its formula with its inputs
cited by number. A report fact is marked as DART data with its item, row and key. Never a page: no
filing's page breaks match the pages a reader can open (ADR 0052).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Literal

SourceKind = Literal["passage", "cell", "dart_data", "calculation"]
MAX_RAW_CHARS = 200  # a citation string longer than this is not an id
MAX_RANGE = 5  # passages one range may stand for
RCEPT_NO = re.compile(r"\d{14}")
DART_VIEWER = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo="
SECTION_SEP = " > "

_SPLIT = re.compile(r"[,;、/·]")
_OPEN, _CLOSE = "[({<【〔「『\"'`", "])}>】〕」』\"'`"
_PREFIX = re.compile(r"^(?:id|ref|source|src|chunk|출처|근거)\s*[:=]?\s*", re.IGNORECASE)
_CALC = re.compile(r"calc[:_\-]?(\d+)", re.IGNORECASE)
_CELL = re.compile(r"(\d{14})#(\d+):r(\d+)c(\d+)", re.IGNORECASE)
_RANGE = re.compile(r"(\d{14})#(\d+)[-~–—](?:\1#)?(\d+)")


@dataclass(frozen=True)
class Source:
    """One thing an answer can cite."""

    id: str
    kind: SourceKind
    rcept_no: str | None  # None for a calculation
    company: str | None
    report_name: str | None  # e.g. "사업보고서 (2025.12)"; None when not known
    section_path: tuple[str, ...]
    detail: str = ""  # a cell: "row / column"; a calculation: its formula and result
    inputs: tuple[str, ...] = ()  # a calculation's input ids
    input_values: tuple[str, ...] = ()  # a calculation: each input's amount as shown, beside `inputs`
    # dart_data only: "" for DART's structured financial statements, "report_facts" for a DS002 / DS005
    # fact (task 6b.10e, ADR 0068), labelled apart and counted apart by the answer eval
    dataset: str = ""
    # the period the source is about, as figures write it ("2025FY", "2026Q1"); None when not known (an
    # event filing, a calculation). Verify counts a comparison's sides by it (ADR 0076)
    period: str | None = field(default=None, compare=False)  # describes the source, never names it

    @property
    def url(self) -> str | None:
        return dart_url(self.rcept_no) if self.rcept_no else None


@dataclass(frozen=True)
class Resolution:
    ids: tuple[str, ...]  # known ids, in the order written
    repaired: bool  # the raw string wasn't already a known id


@dataclass(frozen=True)
class Resolved:
    ids: tuple[str, ...]  # known ids, each once, in the order written
    repaired: int  # citations that needed repair to match
    dropped: tuple[str, ...]  # citations that matched nothing


def dart_url(rcept_no: str) -> str:
    """The filing in DART's viewer (ADR 0021): built from the receipt number only."""
    if not RCEPT_NO.fullmatch(rcept_no):
        raise ValueError(f"not a DART receipt number: {rcept_no!r}")
    return f"{DART_VIEWER}{rcept_no}"


class Registry:
    """Every source one answer may cite, by id."""

    def __init__(self) -> None:
        self._sources: dict[str, Source] = {}

    def add(self, source: Source) -> None:
        held = self._sources.get(source.id)
        if held is not None and held != source:
            raise ValueError(f"source id {source.id!r} already names another source")
        self._sources[source.id] = source

    def __contains__(self, source_id: object) -> bool:
        return source_id in self._sources

    def __getitem__(self, source_id: str) -> Source:
        return self._sources[source_id]

    def __len__(self) -> int:
        return len(self._sources)

    def resolve(self, raw: str) -> Resolution:
        """The known ids one citation string stands for (see the module docstring)."""
        if raw in self._sources:
            return Resolution((raw,), False)
        if not raw.strip() or len(raw) > MAX_RAW_CHARS:
            return Resolution((), False)
        text = unicodedata.normalize("NFKC", raw)
        ids = [i for part in _SPLIT.split(text) for i in self._one(part)]
        return Resolution(tuple(dict.fromkeys(ids)), bool(ids))

    def resolve_all(self, raws: Iterable[str]) -> Resolved:
        ids: list[str] = []
        repaired, dropped = 0, []
        for raw in dict.fromkeys(raws):
            r = self.resolve(raw)
            ids += r.ids
            repaired += r.repaired
            if not r.ids:
                dropped.append(raw)
        return Resolved(tuple(dict.fromkeys(ids)), repaired, tuple(dropped))

    def _one(self, part: str) -> list[str]:
        text = part.strip()
        for _ in range(3):  # brackets around a prefix around brackets: "[source: (id)]"
            text = _PREFIX.sub("", text.strip().lstrip(_OPEN).rstrip(_CLOSE).strip())
        text = re.sub(r"\s+", "", text)
        if m := _CALC.fullmatch(text):
            text = f"calc:{int(m.group(1))}"
        elif m := _CELL.fullmatch(text):
            text = f"{m.group(1)}#{int(m.group(2))}:r{int(m.group(3))}c{int(m.group(4))}"
        elif m := _RANGE.fullmatch(text):
            first, last = int(m.group(2)), int(m.group(3))
            if not 0 < last - first < MAX_RANGE:
                return []
            ids = (f"{m.group(1)}#{i}" for i in range(first, last + 1))
            return [i for i in ids if i in self._sources]
        return [text] if text in self._sources else []


_INERT = str.maketrans({"<": None, ">": None, "[": "［", "]": "］"})


def _plain(text: str) -> str:
    """Stored filing text made inert in markdown: one line, no HTML, no link or image brackets."""
    return " ".join(text.split()).translate(_INERT)


def _section(source: Source) -> str:
    return SECTION_SEP.join(_plain(p) for p in source.section_path)


def _line(source: Source, n: int, numbers: dict[str, int], english: bool) -> str:
    if source.kind == "calculation":
        if len(source.input_values) == len(source.inputs):
            refs = ", ".join(
                f"[{numbers[i]}] {v}" for i, v in zip(source.inputs, source.input_values, strict=True)
            )
        else:
            refs = " ".join(f"[{numbers[i]}]" for i in source.inputs)
        return (
            f"[{n}] Calculation: {source.detail} (inputs {refs})"
            if english
            else f"[{n}] 계산: {source.detail} (입력 {refs})"
        )
    name = _plain(" ".join(p for p in (source.company, source.report_name) if p))
    parts = [name, _section(source)]
    if source.kind == "cell":
        parts.append(f"{'table' if english else '표'}: {_plain(source.detail or '')}")
    elif source.kind == "dart_data" and source.dataset == "report_facts":
        parts.append(f"{'DART data' if english else 'DART 데이터'}: {_plain(source.detail)}")
    elif source.kind == "dart_data":
        parts.append("DART structured financial data" if english else "DART 구조화 재무데이터")
    parts.append(source.url or "")
    return f"[{n}] " + " · ".join(p for p in parts if p)


def render_citations(
    registry: Registry, ids: Sequence[str], *, english: bool = False
) -> tuple[dict[str, int], list[str]]:
    """Numbers in order of first use (a calculation's inputs after the ids cited), and one line per
    number. Every id must be in the registry (resolve first)."""
    order = list(dict.fromkeys(ids))
    for source_id in list(order):
        for i in registry[source_id].inputs:
            if i not in order:
                order.append(i)
    numbers = {source_id: n for n, source_id in enumerate(order, 1)}
    return numbers, [_line(registry[i], numbers[i], numbers, english) for i in order]
