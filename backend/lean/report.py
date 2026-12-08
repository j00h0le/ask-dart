"""v2's reports (task L.9): the report's shape, the call that writes it and the code that checks it.

The agent researches first (`backend.lean.agent`, `mode="report"`); then `write` makes a separate
structured-output call with no tools, on this turn's tool results as text, that returns a `Draft`. `settle`
turns a draft into the `Report` the API and the UI read:
- **Table:** the model names each row and picks its figures by id; the values, periods, basis and kind come
  from the sources. A row is left out when an id isn't one figure of one period, when it mixes basis or
  kind (3개월, 누적, 기말), or when two figures fall in one cell.
- **Sentences:** each must cite an id a tool returned and pass the number check (`backend.lean.check`).
- **Title, headings, row names and the missing lines** carry no number that no calculation shows.
- **Missing lines** quote the words of the request that ask for them, so a report isn't called partial for
  what nobody asked; one without a real quote counts as a failing part.
What fails gets one repair call; what still fails is left out and counted in `Report.removed`.

Known limits: the check's own (`backend.lean.check`); and a row's name is the model's, so a figure of
another account under it is not caught (account names differ between years, 영업수익 and 매출액), though
each cell shows its source.

Source (langchain-anthropic 1.9.0, checked against the installed package 2026-12-07):
`with_structured_output(schema, method="json_schema", include_raw=True)`,
https://docs.langchain.com/oss/python/integrations/chat/anthropic#structured-output
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anthropic
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from backend.lean.check import check_claims, cited_ids, problem_line
from backend.lean.tools import Registry, Source, period_order

log = logging.getLogger(__name__)

PROMPT = (Path(__file__).with_name("report.md")).read_text(encoding="utf-8").strip()
REPAIR_NOTE = (
    "The check failed on these parts of the report:\n{problems}\n"
    "Write the whole report again, changing only these parts. Cite the result that shows each number, and "
    "use only ids from the results. Leave out what they don't support. What still fails will be removed."
)
_INLINE_IDS = re.compile(r"\s*\[([^\[\]\n]{1,200})\]")

# a basis or kind the model wrote after a row's name: the table shows the sources' own
_KIND_WORD = (
    r"(?:연결|별도|누적|3개월|기말(?: 잔액)?|consolidated|separate|(?:full-year )?cumulative|three months"
    r"|period[- ]end)"
)
_ROW_KIND = re.compile(
    rf"\s*[,·]\s*{_KIND_WORD}(?=\s*(?:[,·)]|$))|\s*\({_KIND_WORD}(?:\s*[,·]\s*{_KIND_WORD})*\)", re.IGNORECASE
)
_ENGLISH = {
    "연결": "consolidated",
    "별도": "separate",
    "3개월": "three months",
    "6개월": "six months",
    "누적": "cumulative",
    "기말 잔액": "period end",
}


class Sentence(BaseModel):
    text: str = Field(description="One sentence, without ids")
    ids: list[str] = Field(description="The ids of the results it rests on")


class Section(BaseModel):
    heading: str
    sentences: list[Sentence]


class FigureRow(BaseModel):
    label: str = Field(description="The row's name, e.g. 매출액")
    ids: list[str] = Field(description="The ids of its figures, one per period")


class Gap(BaseModel):
    asked: str = Field(description="The words of the request that ask for it, copied exactly")
    text: str = Field(description="One sentence saying it was not found")


class Draft(BaseModel):
    """A report as the model writes it."""

    title: str
    figures: list[FigureRow] = Field(description="The key-figures table's rows; empty if none fit")
    sections: list[Section]
    missing: list[Gap] = Field(
        description="Only what the request's own words ask for and the results don't show; usually empty"
    )


class Cell(BaseModel):
    id: str
    value: str


class TableRow(BaseModel):
    label: str
    basis: str | None  # 연결 | 별도
    measure: str | None  # 3개월 | 누적 | 기말 잔액
    cells: list[Cell | None]  # one per column; None: no figure for that period


class Table(BaseModel):
    columns: list[str]  # periods, with the company's name when there are several
    rows: list[TableRow]


class Report(BaseModel):
    """A checked report."""

    title: str
    table: Table | None
    sections: list[Section]
    missing: list[str]
    removed: int = 0  # parts the check left out

    @property
    def empty(self) -> bool:
        return not self.sections and self.table is None


def settle(
    draft: Draft, registry: Registry, *, question: str, english: bool, earlier: Sequence[str] = ()
) -> tuple[Report, list[str], list[str]]:
    """The draft's checked report, a line on each failing part (for the repair), and the failing parts.
    `earlier`: the conversation's earlier questions, which a follow-up's gap may quote."""
    notes: list[str] = []
    cut: list[str] = []

    def fails(text: str, ids: Sequence[str] = (), *, cited: bool = False) -> bool:
        problem = check_claims([(text, ids)], registry, english=english)[0]
        if problem is None and (ids or not cited):
            return False
        notes.append(problem_line(problem) if problem else f'- "{text}": no id; cite the result it rests on')
        cut.append(text)
        return True

    title = question if fails(draft.title) else draft.title
    rows: list[tuple[str, list[Source]]] = []
    for row in draft.figures:
        if fails(row.label):
            continue
        sources = [registry.get(i) for i in dict.fromkeys(row.ids)]
        if why := _row_problem(row, sources):
            notes.append(f'- table row "{row.label}": {why}')
            cut.append(row.label)
            continue
        rows.append((_ROW_KIND.sub("", row.label), [s for s in sources if s]))
    sections = []
    for section in draft.sections:
        kept = [
            s
            for s in (_ids_apart(s, registry) for s in section.sentences)
            if not fails(s.text, s.ids, cited=True)
        ]
        if kept:
            heading = "" if fails(section.heading) else section.heading
            sections.append(Section(heading=heading, sentences=kept))
    asked = [_squeezed(q) for q in (question, *earlier)]
    missing = []
    for gap in draft.missing:
        if fails(gap.text):
            continue
        quote = _squeezed(gap.asked)
        if len(quote) > 1 and any(quote in q for q in asked):
            missing.append(gap.text)
            continue
        notes.append(
            f'- missing "{gap.text}": the request does not say "{gap.asked}". Quote the words that ask for '
            "it, or leave it out if none do"
        )
        cut.append(gap.text)
    report = Report(
        title=title, table=_table(rows, english), sections=sections, missing=missing, removed=len(cut)
    )
    return report, notes, cut


def _squeezed(text: str) -> str:
    return "".join(text.split()).lower()


def _ids_apart(sentence: Sentence, registry: Registry) -> Sentence:
    """The sentence with any [id] written in its text moved to `ids`."""
    inline = cited_ids(sentence.text, registry)
    if not inline:
        return sentence
    text = _INLINE_IDS.sub(lambda m: "" if cited_ids(m.group(), registry) else m.group(), sentence.text)
    return Sentence(text=text.strip(), ids=list(dict.fromkeys([*sentence.ids, *inline])))


def _row_problem(row: FigureRow, sources: list[Source | None]) -> str:
    if not row.ids:
        return "no ids"
    for i, s in zip(dict.fromkeys(row.ids), sources, strict=True):
        if s is None:
            return f"no tool returned {i}"
        if s.value is None or s.period is None:
            return f"{i} is not one figure of one period"
    found = [s for s in sources if s]
    if len({(s.basis, s.measure) for s in found}) > 1:
        return "its figures mix 연결 and 별도, or 3개월, 누적 and 기말; keep one kind in a row"
    if len({(s.company, s.period) for s in found}) < len(found):
        return "two of its figures are for the same company and period; keep one"
    return ""


def _table(rows: list[tuple[str, list[Source]]], english: bool) -> Table | None:
    if not rows:
        return None
    sources = [s for _, found in rows for s in found]
    companies = list(dict.fromkeys(s.company for s in sources))
    if len(companies) > 1:
        rows = _merged(rows)
    keys = sorted(
        {(s.company, s.period or "") for s in sources},
        key=lambda k: (companies.index(k[0]), period_order(k[1])),
    )
    out = []
    for label, found in rows:
        at = {
            (s.company, s.period): Cell(id=s.id, value=(s.value_en if english else s.value) or "")
            for s in found
        }
        out.append(
            TableRow(
                label=label, basis=found[0].basis, measure=found[0].measure, cells=[at.get(k) for k in keys]
            )
        )
    columns = [f"{c} {p}" if len(companies) > 1 else p for c, p in keys]
    return Table(columns=columns, rows=out)


def _merged(rows: list[tuple[str, list[Source]]]) -> list[tuple[str, list[Source]]]:
    """One account's rows, written one per company, as one row: the columns name the companies."""
    out: dict[tuple[str, str | None, str | None], list[Source]] = {}
    for label, found in rows:
        for s in found:
            label = label.replace(s.company, "").strip() or label
        key = (label, found[0].basis, found[0].measure)
        held = {(s.company, s.period) for s in out.get(key, [])}
        if any((s.company, s.period) in held for s in found):
            key = (f"{label} ({found[0].section})", *key[1:])  # the same cell twice: two accounts, kept apart
        out.setdefault(key, []).extend(found)
    return [(label, found) for (label, _, _), found in out.items()]


def markdown(report: Report, *, english: bool) -> str:
    """The report as text, its citations as [id]: the reply a conversation keeps and the CLI prints."""

    def cell(text: str) -> str:
        return text.replace("|", "/").replace("\n", " ")

    lines = [f"# {report.title}"]
    if t := report.table:
        lines += ["", "## Key figures" if english else "## 주요 수치", ""]
        lines.append(f"| | {' | '.join(map(cell, t.columns))} |")
        lines.append("|---" * (len(t.columns) + 1) + "|")
        for row in t.rows:
            kind = ", ".join(_ENGLISH.get(x, x) if english else x for x in (row.basis, row.measure) if x)
            name = cell(f"{row.label} ({kind})" if kind else row.label)
            lines.append(f"| {name} | {' | '.join(f'{c.value} [{c.id}]' if c else '-' for c in row.cells)} |")
    for section in report.sections:
        lines += ["", *([f"## {section.heading}", ""] if section.heading else [])]
        lines += [f"- {_cited(s)}" for s in section.sentences]
    if report.missing:
        lines += [
            "",
            "## Not found" if english else "## 찾지 못한 내용",
            "",
            *(f"- {m}" for m in report.missing),
        ]
    if report.removed:
        n = report.removed
        lines += [
            "",
            f"({n} part(s) removed: they could not be traced to a tool result.)"
            if english
            else f"(출처에서 확인되지 않는 부분 {n}개를 뺐습니다.)",
        ]
    return "\n".join(lines)


def _cited(s: Sentence) -> str:
    ids = " ".join(f"[{i}]" for i in s.ids)
    body = s.text.rstrip()
    end = body[-1] if body[-1:] in (".", "!", "?") else ""
    return f"{body.removesuffix(end)} {ids}{end}"


@dataclass(frozen=True)
class Written:
    report: Report | None  # None: no report could be written
    cut: tuple[str, ...] = ()
    replies: tuple[AIMessage, ...] = ()  # the calls made, for their cost
    stop: str | None = None  # why there is no report


def write(
    writer: Any,
    *,
    question: str,
    earlier: Sequence[AnyMessage],
    notes: str,
    evidence: Sequence[str],
    registry: Registry,
    english: bool,
    language_note: str = "",
) -> Written:
    """The report from the research's tool results: one call, and one repair if the check fails. `writer`
    is the model with `with_structured_output(Draft, method="json_schema", include_raw=True)`."""
    results = "Research results:\n\n" + "\n\n".join(evidence)
    messages: list[AnyMessage] = [
        SystemMessage("\n\n".join(x for x in (PROMPT, language_note) if x)),
        *earlier,
        HumanMessage(
            [
                # cached, so the repair call doesn't pay for the evidence again
                {"type": "text", "text": results, "cache_control": {"type": "ephemeral"}},
                {"type": "text", "text": f"Research notes:\n{notes}\n\nThe request:\n{question}"},
            ]
        ),
    ]
    asked = [m.text for m in earlier if isinstance(m, HumanMessage)]
    draft, reply, stop = _call(writer, messages)
    replies = [reply] if reply else []
    if draft is None:
        return Written(None, replies=tuple(replies), stop=stop)
    report, problems, cut = settle(draft, registry, question=question, english=english, earlier=asked)
    if problems:
        log.info("lean_report_repair", extra={"fields": {"parts": len(problems)}})
        again = HumanMessage(REPAIR_NOTE.format(problems="\n".join(problems)))
        second, reply, _ = _call(writer, [*messages, AIMessage(draft.model_dump_json()), again])
        replies += [reply] if reply else []
        if second is not None:
            report, _, cut = settle(second, registry, question=question, english=english, earlier=asked)
    return Written(report, tuple(cut), tuple(replies))


def _call(writer: Any, messages: list[AnyMessage]) -> tuple[Draft | None, AIMessage | None, str | None]:
    try:
        out = writer.invoke(messages)
    except anthropic.APIError as e:
        log.error("lean_report_error", extra={"fields": {"error": type(e).__name__}})
        return None, None, "model_error"
    raw, reason = out["raw"], out["raw"].response_metadata.get("stop_reason")
    if reason in ("max_tokens", "refusal") or out["parsed"] is None:
        log.warning("lean_report_unread", extra={"fields": {"stop_reason": reason}})
        return None, raw, reason if reason in ("max_tokens", "refusal") else "model_error"
    return out["parsed"], raw, None
