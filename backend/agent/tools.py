"""Research tools (task 6b.6, SPEC §10.3 step 3): `search_filings`, `get_financials` and `calculate` for
the research loop, over what 6a built (`retrieve.search_filings`, `financials.get_financials`, the
`calculate` ledger); `get_report_facts` (task 6b.10e); the browsing tools `list_filings`,
`list_sections` and `read_section` (task 6b.12, over `sections`); and `get_table` (task 6b.13, over
`sections.table` and `tables`).

    from backend.agent.tools import TOOLS, ResearchTools, Scope
    research = ResearchTools(Scope.from_understanding(u), question=sub_question, search=..., reranker=...,
                             db=deps.db, base=deps.base, budgets=[budget])
    turn = call_tools(..., tools=TOOLS, ...).output
    conversation.add_results(research.run_all(turn.calls))   # one result per call, in order
    evidence = research.evidence(english=False)               # → generate, as 6a's gather builds it

Rules (ADR 0042; SPEC §10.3):
- **Scope from the resolved query form only.** A tool names companies and periods; code accepts only
  the ones the understand node resolved (`Scope`): a company by its exact DART name, corp code or stock
  code (no alias or nickname is resolved here), a search period from the form's periods or `events`
  for its event date range, a financials period from the asked periods. A basis the question wrote
  holds. Anything else is refused with the choices named, and nothing runs.
- **Every result carries source ids**: a passage's `rcept_no#chunk_index`, a figure's cell or DART-data
  id, a calculation's `calc:N` with its inputs' ids.
- **Filing text is data**: each result is wrapped with `as_data` (`<passages>`, `<figures>`,
  `<calculation>`), so stored text can't close its tag.
- **A size cap that keeps ids**: a result over `MAX_RESULT_CHARS` trims passage text first, sharing the
  room between passages; every id stays listed.
- **Refused, invalid, failed and empty calls** are answered as such (a failure without its internals,
  which go to the log), counted per tool in `counts` and logged (`tool_call`). A budget stop or a
  cancel (`LLMStop`) is not a tool result: it propagates and ends the loop.
- **The loop's calculations are its own working.** `calculate` runs on a ledger of the figures this
  loop's tools returned, so an invented id is refused; its `calc:N` ids never reach generate, which
  draws its own calculations from the same figures, so verify reruns everything an answer states.
- **Browsing stays in scope** (task 6b.12): `list_filings` names a scope company's filings on file (the
  eval's snapshot only) and marks those in scope; `list_sections` and `read_section` open only a filing
  of a scope company in a scope period, or an event filing in the scope's event dates (any of the
  company's filings when the scope names neither, unless every asked period is off file). A read keeps a
  basis the question wrote. A section read is a search result with `read` set and unscored passages, one
  source id per chunk, at most `MAX_READ_CHUNKS`, the rest named as unread; only what was read is
  evidence, and the evidence check grades it like fallback passages (`evidence.rules`, ADR 0075).
- **A table is read whole** (task 6b.13, ADR 0042): `get_table` takes the source id of any passage of a
  table, opens its filing as the browsing tools do, and reads every piece in order, at most
  `tables.MAX_TABLE_PIECES`, the rest named as unread. The model sees the head (caption, unit, header
  rows) once; the evidence gets each piece whole, one source id each, as a read (`read` = the table's
  section path). `table_render` (`TableRender`) picks what both see: `plain`, the stored table;
  `labelled`, each value beside its row and column labels (`tables.labelled`); `off`, no `get_table`
  (`toolset`), for the keep reads (ADR 0060 decision 8). While it is on, a search or section passage
  that is one piece of a split table says so in its heading (`table piece k of n`), from one grouped
  lookup per result (`sections.table_pieces`); a failed lookup leaves the marks out, never the passages.
- **Searches use the agent's cutoffs** (`rerank.MODE_CUTOFFS["agent"]`, task 6b.7).
- **Citations stay code's**: `evidence()` hands everything the tools returned to 6a's `gather`, so
  generate's repair of near-miss ids, its drop of unknown ones and their logged counts apply unchanged.
"""

from __future__ import annotations

import itertools
import logging
import re
import time
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any, Literal

from backend.agent import sections, tables
from backend.agent.calculate import MAX_INPUTS, Calculation, CalculationError, Ledger, Op
from backend.agent.calculate import figure as calc_figure
from backend.agent.financials import (
    ACCOUNTS,
    MAX_ACCOUNTS,
    MAX_COMPANIES,
    MAX_PERIODS,
    Figure,
    FinancialsResult,
    Missing,
)
from backend.agent.financials import get_financials as real_get_financials
from backend.agent.generate import KIND_WORDS, MAX_PASSAGE_CHARS, Drop, Evidence, gather, show_amount
from backend.agent.report_facts import ITEMS, LABELS, ItemName, ReportFact, latest_filings, ordered
from backend.agent.report_facts import fetch as real_get_report_facts
from backend.agent.report_facts import line as fact_line
from backend.agent.report_facts import operand as fact_operand
from backend.agent.resolve import Company, _en_period, _ko_period, english_name
from backend.agent.retrieve import Passage, Retrieval, SearchResult, Target, search_filings
from backend.agent.sections import Filing
from backend.agent.understand import Understanding
from backend.ingest.dart_client import DS005_ENDPOINTS
from backend.llm.call import Budget, LLMStop, StrictOutput
from backend.llm.prompts import as_data
from backend.llm.tools import Tool, ToolCall, ToolResult, ToolSet
from backend.search.keyword import SearchFilters
from backend.search.multi_query import Search
from backend.search.rerank import Reranker, cutoff_for

log = logging.getLogger("tools")

TableRender = Literal["off", "plain", "labelled"]  # get_table's render; off: no get_table (task 6b.13)
# off by default: both indicative reads failed (ADR 0077); the switch stays for the binding read
TABLE_RENDER: TableRender = "off"

MAX_RESULT_CHARS = 6000  # of one tool result, before the data tags
MAX_QUERIES = 3  # report-term queries per search (the understand node writes 1-3 too)
MAX_QUERY_CHARS = 200
MAX_ACCOUNT_CHARS = 80
EVENTS = "events"  # the search period for the form's event date range
TRIMMED = "…(trimmed)"
MAX_READ_CHUNKS = 10  # chunks one read_section call reads (task 6b.12); the rest are named as unread
UNREAD = "read a subsection (list_sections) or search_filings"
# a section a regular report leaves out, saying so (분기보고서 skip 제재 현황): read from an earlier report
MAX_OMITTED_CHARS = 400  # a chunk only this long can be no more than that note
MAX_BACKFILLS = 2  # left-out sections one call reads from an earlier report
MAX_BACKFILL_REPORTS = 3  # earlier regular reports tried for each
_OMITTED = re.compile(r"기재(?:를|하지)?\s*(?:않|생략|아니)")
_OMITTED_WHERE = re.compile(r"분기|반기|금번\s*보고서|작성\s*기준|실무\s*안내")
MAX_SECTION_DEPTH = 4  # titles in a section path (the stored paths go 3 deep)
FACTS_TRIMMED = TRIMMED + " {n} more facts not shown (the end of this list); search_filings for them"
Outcome = Literal["ok", "empty", "refused", "invalid", "failed"]


class ToolRefused(ValueError):
    """A call code won't run: out of scope or out of bounds. Its message goes back to the model."""


# ---------------------------------------------------------------- the tools the model sees


class SearchFilingsInput(StrictOutput):
    queries: list[str]
    company: str
    period: str | None


class GetFinancialsInput(StrictOutput):
    companies: list[str]
    periods: list[str]
    accounts: list[str]
    basis: Literal["연결", "별도"] | None


class GetReportFactsInput(StrictOutput):
    item: ItemName
    company: str
    period: str | None


class ListFilingsInput(StrictOutput):
    company: str


class ListSectionsInput(StrictOutput):
    filing: str  # a receipt number list_filings showed


class ReadSectionInput(StrictOutput):
    filing: str
    section: list[str]  # the section's titles from the top, as list_sections shows them


class GetTableInput(StrictOutput):
    passage: str  # the source id of any passage of the table, e.g. 20260310000001#12


class CalculateInput(StrictOutput):
    op: Op
    inputs: list[str]
    years: int | None


TOOLS = ToolSet(
    (
        Tool(
            "search_filings",
            "Search one company's filings for passages that answer the question. Give 1-3 short queries "
            "in the filings' own Korean terms (e.g. 연구개발비용, 자기주식 취득 결정), the company "
            "exactly as listed in the scope, and one scope period (e.g. 2025FY), 'events' for the "
            "scope's event filings, or null only when the scope lists no period. Passages are "
            "reranked against the question; each comes with its source id, which is what you cite.",
            SearchFilingsInput,
        ),
        Tool(
            "get_financials",
            "DART's structured statement figures (매출액, 영업이익, 당기순이익, 자산총계, ...) for several "
            "scope companies, asked periods and accounts in one call. basis: null for the scope's basis "
            "(연결 when the question named none). Each figure comes with its source id; a figure that "
            "isn't there comes back as missing with the reason. Prefer it to passages for these figures.",
            GetFinancialsInput,
        ),
        Tool(
            "get_report_facts",
            "DART's own data from the filings, one fact per source id: 직원 현황 (headcount by division "
            "and sex, the company total when code could add it, tenure, pay), 최대주주 현황 (stakes in "
            "주 and %), 배당 (per share, totals, payout and yield, this year and the two before), 주식의 "
            "총수, 자기주식 취득 및 처분, 회계감사인 (auditor, opinion, key audit matters) for one scope "
            "period (null only when the scope lists none: the latest report); and the event decisions "
            "(자기주식 취득 결정, 자기주식취득 신탁계약 체결 결정, 자기주식취득 신탁계약 해지 결정, "
            "자기주식 처분 결정, 유상증자 결정, 회사합병 결정) with period 'events', newest decision first, "
            "the latest marked. Prefer it to passages for these items.",
            GetReportFactsInput,
        ),
        Tool(
            "list_filings",
            "The filings on file for one scope company, newest first: each with its receipt number, date, "
            "report name and period (e.g. 2025FY) or event type, those in this question's scope marked, "
            "and the asked periods with no filing on file. Use it to say what isn't covered, or to find "
            "an event filing by date and type.",
            ListFilingsInput,
        ),
        Tool(
            "list_sections",
            "One filing's contents (by the receipt number list_filings showed): the report's standard "
            "sections (I. 회사의 개요 ... XII. 상세표) and their subsections, each with its chunk count. "
            "The filing must be in this question's scope.",
            ListSectionsInput,
        ),
        Tool(
            "read_section",
            "Read one section of a filing in order, with its subsections: give the receipt number and "
            "the section's titles "
            'from the top exactly as list_sections shows them (e.g. ["II. 사업의 내용", "6. 주요계약 및 '
            f'연구개발활동"]). Up to {MAX_READ_CHUNKS} chunks, each with its source id, which is what you '
            "cite; a longer section names how many were left unread: read a subsection then. Use it when "
            "a search found the right section but not the whole answer.",
            ReadSectionInput,
        ),
        Tool(
            "get_table",
            "One whole table from the source id of any passage that is part of it (e.g. "
            "20260310000001#12): every piece of a table the filing split in order, with its caption, "
            "unit, header rows and section, each piece with its source id, which is what you cite. Up to "
            f"{tables.MAX_TABLE_PIECES} pieces. Use it when a passage shows only part of a table you need "
            "(its other rows, years or columns).",
            GetTableInput,
        ),
        Tool(
            "calculate",
            "A sum, difference (first − second), ratio (first / second × 100), percent_change (base, "
            "then new), cagr (start, then end; years = whole years between) or q4 (FY, then Q3) over "
            "figure ids get_financials returned (or calc ids from earlier calculations). Never do "
            "arithmetic yourself.",
            CalculateInput,
        ),
    )
)


def toolset(render: TableRender) -> ToolSet:
    """The research loop's tools: every tool, without `get_table` when it is off."""
    return TOOLS if render != "off" else ToolSet(t for t in TOOLS.tools if t.name != "get_table")


# ---------------------------------------------------------------- scope


@dataclass(frozen=True)
class Scope:
    """What the tools may touch, from the understand node (or a planner's sub-question, narrower)."""

    companies: tuple[Company, ...]
    periods: tuple[str, ...]  # search periods: the form's, in the corpus
    asked: tuple[str, ...]  # financials periods: as asked, before any stand-in report
    date_range: tuple[date, date] | None = None  # event filings
    basis: str | None = None  # only a basis the question wrote
    missing: tuple[str, ...] = ()  # asked for, not in the corpus (`PeriodResolution.missing`)

    @classmethod
    def from_understanding(cls, u: Understanding) -> Scope:
        return cls(
            companies=u.companies,
            periods=u.periods.periods,
            asked=u.periods.asked or u.periods.periods,
            date_range=u.periods.date_range,
            basis=u.form.basis if u.form else None,
            missing=u.periods.missing,
        )

    @property
    def names(self) -> dict[str, str]:
        return {c.corp_code: c.name for c in self.companies}

    def company(self, text: str) -> Company:
        key = _key(text)
        for c in self.companies:
            if key in (_key(c.name), c.corp_code, c.stock_code):
                return c
        raise ToolRefused(
            f"{_echo(text)} is not in this question's scope; use one of: "
            + ", ".join(c.name for c in self.companies)
        )

    def search_periods(self) -> tuple[str, ...]:
        return self.periods + ((EVENTS,) if self.date_range else ())

    def narrow(
        self, company: Company, periods: Sequence[str], read_from: Mapping[str, str] | None = None
    ) -> Scope:
        """One planner target (task 6b.11): one company, some of this scope's search periods, and the
        financials periods asked for them (an asked period read from another report, `read_from`, goes
        with that report's period); the written basis stays the question's."""
        read = read_from or {}
        return replace(
            self,
            companies=(company,),
            periods=tuple(p for p in periods if p != EVENTS),
            asked=tuple(a for a in self.asked if a in periods or read.get(a) in periods),
            date_range=self.date_range if EVENTS in periods else None,
        )

    def label(self, *, english: bool) -> str:
        """The scope in a few words, written by code (companies, then periods): a sub-question's heading
        and a gap line's target (ADR 0064's rule: never model text)."""
        show = _en_period if english else _ko_period
        parts = [show(p) for p in self.periods or (() if self.date_range else self.asked)]
        if self.date_range:
            parts.append("event filings" if english else "주요사항보고서")
        names = ", ".join(english_name(c) if english else c.name for c in self.companies)
        return " ".join(p for p in (names, ", ".join(parts)) if p)

    def facts_target(self, item: str, period: str | None) -> tuple[tuple[str, ...], tuple[date, date] | None]:
        """A report-facts read's periods and event date range (ADR 0065's rules): a regular-report item
        takes one search period of this scope (none named only when the scope lists none: the latest
        report), an event item `events` for the scope's event range (none named only when the scope
        lists neither periods nor a range: every event filing)."""
        period = period.strip() if period else None
        if item in DS005_ENDPOINTS:
            if self.date_range is None:
                if not self.periods:
                    if period is None:
                        return (), None
                    raise ToolRefused("this question names no period or event dates: use period null")
                raise ToolRefused(
                    f"this question's scope has no event filings; {LABELS[item]} is read with period "
                    f"'{EVENTS}' only when it asks about events"
                )
            if period != EVENTS:
                raise ToolRefused(f"{LABELS[item]} is an event filing: use period '{EVENTS}'")
            return (), self.date_range
        if period is None:
            if self.periods:
                raise ToolRefused(f"name a period; use one of: {', '.join(self.periods)}")
            return (), None
        if period not in self.periods:
            allowed = ", ".join(self.periods) if self.periods else "null (this question names no period)"
            raise ToolRefused(
                f"period {_echo(period)} is not in this question's scope; use one of: {allowed}"
            )
        return (period,), None

    def filing(self, f: Filing | None, rcept_no: str) -> tuple[Company, Target]:
        """A filing a browsing tool may open (task 6b.12): a scope company's, in a search period of this
        scope or, for an event filing, in its event date range (any of the company's filings when the
        scope lists neither); its search target, for citations and the sub-question's label."""
        if f is None:
            raise ToolRefused(
                f"no filing {_echo(rcept_no)} is on file; use a receipt number list_filings showed"
            )
        company = next((c for c in self.companies if c.corp_code == f.corp_code), None)
        if company is None:
            raise ToolRefused(
                f"filing {_echo(rcept_no)} is not in this question's scope: it is not a filing of "
                + ", ".join(c.name for c in self.companies)
            )
        if not self.periods and self.date_range is None:
            if self.missing:  # every period asked is off file: no filing answers it
                raise ToolRefused(
                    "the periods this question asks about are not on file: " + ", ".join(self.missing)
                )
            return company, Target(company, basis=self.basis)  # as this scope's searches are labelled
        if f.period_key is not None:
            if f.period_key not in self.periods:
                allowed = ", ".join(self.periods) or "none (this question asks about events)"
                raise ToolRefused(
                    f"filing {_echo(rcept_no)} is the {f.period_key} report, outside this question's "
                    f"periods: {allowed}"
                )
            return company, Target(company, period=f.period_key, basis=self.basis)
        if self.date_range is None or not self.date_range[0] <= f.filing_date <= self.date_range[1]:
            raise ToolRefused(
                f"filing {_echo(rcept_no)} is an event filing outside this question's event dates"
            )
        return company, Target(company, date_range=self.date_range, basis=self.basis)

    def target(self, company: Company, period: str | None) -> Target:
        choices = self.search_periods()
        if period is None:
            if choices:
                raise ToolRefused(f"name a period; use one of: {', '.join(choices)}")
            return Target(company, basis=self.basis)
        period = period.strip()
        if period not in choices:
            allowed = ", ".join(choices) if choices else "null (this question names no period)"
            raise ToolRefused(
                f"period {_echo(period)} is not in this question's scope; use one of: {allowed}"
            )
        if period == EVENTS:
            return Target(company, date_range=self.date_range, basis=self.basis)
        return Target(company, period=period, basis=self.basis)


def _key(text: str) -> str:
    return unicodedata.normalize("NFKC", text).strip().casefold()


def _echo(text: str) -> str:
    """A model-written value repeated in an error, short and quoted."""
    return repr(text[:40])


# ---------------------------------------------------------------- results within the cap


def omitted(content: str) -> bool:
    """A chunk that only says its report leaves the section out, as a 분기보고서 does for 제재 현황
    ("분기보고서에는 본 항목을 기재하지 않습니다")."""
    text = content.strip()
    return len(text) <= MAX_OMITTED_CHARS and bool(_OMITTED.search(text) and _OMITTED_WHERE.search(text))


def fit(blocks: Sequence[tuple[str, str]], cap: int = MAX_RESULT_CHARS, sep: str = "\n\n") -> str:
    """Blocks of (head, body) joined within `cap`: every head kept (it holds the id), bodies trimmed
    first, the room left shared between the bodies still to come."""
    room = cap - sum(len(h) + 1 + len(sep) for h, _ in blocks)
    out = []
    for i, (head, body) in enumerate(blocks):
        share = max(room // (len(blocks) - i), 0)
        if len(body) > share:
            body = body[: max(share - len(TRIMMED), 0)] + TRIMMED
        room -= len(body)
        out.append(f"{head}\n{body}" if body else head)
    return sep.join(out)


def fit_lines(lines: Sequence[str], ids: Sequence[str], cap: int = MAX_RESULT_CHARS) -> str:
    """One line per item within `cap`; past it, the remaining items by id only."""
    kept: list[str] = []
    used = 0
    for n, line in enumerate(lines):
        rest = ids[n:]
        tail = f"{TRIMMED} {len(rest)} more, ids only: {', '.join(rest)}"
        if used + len(line) + 1 + len(tail) > cap and n < len(lines) - 1:
            return "\n".join([*kept, tail])
        kept.append(line)
        used += len(line) + 1
    return "\n".join(kept)


# ---------------------------------------------------------------- the runner


@dataclass
class ToolCounts:
    calls: int = 0
    ok: int = 0
    empty: int = 0
    refused: int = 0
    invalid: int = 0
    failed: int = 0


@dataclass(frozen=True)
class ResearchOutcome:
    """What agent mode's research step hands the graph (task 6b.7): the evidence generate reads, and the
    counts the eval records."""

    retrieval: Retrieval
    financials: FinancialsResult | None
    loops: int  # research loops run
    tool_calls: Mapping[str, ToolCounts]  # per tool, summed over the loops; a copy, never a live
    # counter: a reported partial outcome must not change after it is reported
    caps_hit: tuple[str, ...] = ()  # one entry per loop stopped by a cap in code: "turns", "time", ...
    best_effort: bool = False  # the best-effort step wrote up a loop that hit a cap
    gaps: tuple[str, ...] = ()  # what a capped loop didn't find (task 6b.8): generate states it as missing
    evidence: tuple[str, ...] = ()  # every evidence check, in order, "verdict:reason" (task 6b.9)
    retries: int = 0  # evidence retries, summed over the loops
    drops: tuple[Drop, ...] = ()  # passages the evidence check took out (stage "evidence")
    route: str = "simple"  # the router's: "simple" | "complex" (task 6b.11)
    planner: str = "simple"  # who wrote the sub-questions: "simple" (none) | "planner" | "template"
    # the complex route: each search result's sub-question label, aligned with `retrieval.results`
    # (generate reads each passage under its label); empty on the simple route
    labels: tuple[str, ...] = ()
    report_facts: tuple[ReportFact, ...] = ()  # what `get_report_facts` showed the loops (task 6b.10e)

    @property
    def calls(self) -> int:
        return sum(c.calls for c in self.tool_calls.values())


@dataclass
class ResearchTools:
    """One research loop's tools and what they returned. Not shared between loops (threads)."""

    scope: Scope
    question: str  # the loop's (sub-)question: what passages are reranked against
    search: Search
    reranker: Reranker
    db: Any  # lends connections: `store.open_pool()` or `store.OneConnection`
    base: SearchFilters | None = None  # narrows every search (the eval's corpus snapshot)
    budgets: Sequence[Budget] = ()
    get_financials: Callable[..., FinancialsResult] = real_get_financials
    get_report_facts: Callable[..., list[ReportFact]] = real_get_report_facts
    browse: Any = sections  # the browsing reads (`backend.agent.sections`), faked in tests
    table_render: TableRender = TABLE_RENDER
    counts: defaultdict[str, ToolCounts] = field(default_factory=lambda: defaultdict(ToolCounts))
    results: list[SearchResult] = field(default_factory=list)
    figures: list[Figure] = field(default_factory=list)
    missing: list[Missing] = field(default_factory=list)
    report_facts: list[ReportFact] = field(default_factory=list)  # the facts the model was shown
    ledger: Ledger = field(default_factory=Ledger)  # the loop's own working (see the module docstring)
    _derived: dict[tuple, str] = field(default_factory=dict)

    def run_all(self, calls: Sequence[ToolCall]) -> list[ToolResult]:
        """Every call of one turn answered, in order, valid or not."""
        return [self.run(c) for c in calls]

    def run(self, call: ToolCall) -> ToolResult:
        return self.run_one(call)[0]

    def refuse(self, call: ToolCall, why: str) -> ToolResult:
        """A call a cap in code won't run (task 6b.8): answered as refused, counted and logged."""
        self.count(call.name, "refused", 0.0, why)
        return ToolResult(call.id, f"{call.name}: {why}", is_error=True)

    def run_one(self, call: ToolCall) -> tuple[ToolResult, Outcome]:
        """One call answered, with its outcome (the research loop streams and traces it)."""
        start = time.perf_counter()
        outcome: Outcome
        if not call.valid:
            outcome, result = "invalid", ToolResult(call.id, call.error or "invalid input", is_error=True)
        else:
            try:
                content, empty = self._dispatch(call)
                outcome, result = ("empty" if empty else "ok"), ToolResult(call.id, content)
            except LLMStop:
                raise
            except (ToolRefused, CalculationError) as exc:
                outcome, result = "refused", ToolResult(call.id, f"{call.name}: {exc}", is_error=True)
            except Exception as exc:  # the loop goes on; the log keeps why
                log.warning(
                    "tool_failed",
                    extra={"fields": {"tool": call.name, "error": f"{type(exc).__name__}: {exc}"[:500]}},
                )
                text = f"{call.name} failed ({type(exc).__name__}); go on without it or try once more"
                outcome, result = "failed", ToolResult(call.id, text, is_error=True)
        self.count(call.name, outcome, (time.perf_counter() - start) * 1000, result.content)
        return result, outcome

    def count(self, name: str, outcome: Outcome, ms: float, content: str) -> None:
        """Count one answered call under its tool and log it."""
        counts = self.counts[name]
        counts.calls += 1
        setattr(counts, outcome, getattr(counts, outcome) + 1)
        log.info(
            "tool_call",
            extra={"fields": {"tool": name, "outcome": outcome, "ms": round(ms, 1), "chars": len(content)}},
        )

    def _dispatch(self, call: ToolCall) -> tuple[str, bool]:
        x = call.input
        if isinstance(x, SearchFilingsInput):
            return self._search(x)
        if isinstance(x, GetFinancialsInput):
            return self._financials(x)
        if isinstance(x, GetReportFactsInput):
            return self._report_facts(x)
        if isinstance(x, ListFilingsInput):
            return self._list_filings(x)
        if isinstance(x, ListSectionsInput):
            return self._list_sections(x)
        if isinstance(x, ReadSectionInput):
            return self._read_section(x)
        if isinstance(x, GetTableInput):
            return self._get_table(x)
        if isinstance(x, CalculateInput):
            return self._calculate(x)
        raise ToolRefused(f"no runner for {call.name!r}")  # a tool in TOOLS without one: a bug

    # ---- search_filings

    def _search(self, x: SearchFilingsInput) -> tuple[str, bool]:
        queries = [q.strip() for q in x.queries]
        if not 1 <= len(queries) <= MAX_QUERIES or not all(queries):
            raise ToolRefused(f"give 1-{MAX_QUERIES} non-empty queries")
        if any(len(q) > MAX_QUERY_CHARS for q in queries):
            raise ToolRefused(f"a query is at most {MAX_QUERY_CHARS} characters")
        target = self.scope.target(self.scope.company(x.company), x.period)
        result = search_filings(
            self.question,
            queries,
            target.filters(self.base),
            search=self.search,
            reranker=self.reranker,
            cutoff=cutoff_for(self.question, "agent"),
            budgets=self.budgets,
        )
        result = replace(result, target=target)
        self.results.append(result)
        extra = self._backfill([p.hit for p in result.passages], target.company, MAX_RESULT_CHARS // 2)
        text = self._passages_text(result, MAX_RESULT_CHARS - len(extra) - 2)
        return as_data("passages", f"{text}\n\n{extra}" if extra else text), not result.passages

    def _passages_text(self, r: SearchResult, cap: int = MAX_RESULT_CHARS) -> str:
        assert r.target is not None
        notes = []
        if r.fallback:
            notes.append("reranker unavailable: in search order, unscored")
        if r.vector_error:
            notes.append("keyword search only")
        head = f"{r.target.label()}: {len(r.passages)} passages" + (f" ({'; '.join(notes)})" if notes else "")
        if not r.passages:
            under = f"; {len(r.dropped)} under the score cutoff not shown" if r.dropped else ""
            return f"{head}\nNo passage cleared the score cutoff{under}. Try other terms or another tool."
        blocks = self._blocks(r.passages)
        return f"{head}\n\n{fit(blocks, cap - len(head) - 2)}"

    def _backfill(self, hits: Sequence[Any], company: Company, cap: int) -> str:
        """Sections a regular report leaves out, saying so (`omitted`: a 분기보고서 skips 제재 현황), read
        from the company's latest earlier regular report that states them; "" when none was left out.
        Code picks that report, so the scope's periods don't bind it; its passages carry its period. A
        failed read loses only this, never the result it adds to."""
        left = list(dict.fromkeys((h.rcept_no, tuple(h.section_path)) for h in hits if omitted(h.content)))
        if not left:
            return ""
        found: list[tuple[Filing, tuple[str, ...], tuple[Passage, ...]]] = []
        try:
            with self.db.connection() as conn:
                on_file = [
                    f for f in self.browse.filings(conn, company.corp_code, self._snapshot()) if f.period_key
                ]
                for rcept_no, path in left[:MAX_BACKFILLS]:
                    for f in [f for f in on_file if f.rcept_no < rcept_no][:MAX_BACKFILL_REPORTS]:
                        got = self.browse.read(conn, f.rcept_no, path, MAX_READ_CHUNKS, self.scope.basis)
                        kept = [h for h in got.hits if not omitted(h.content)]
                        if kept:
                            passages = tuple(
                                Passage(f"{h.rcept_no}#{h.chunk_index}", h, None, n, n, 0.0, ())
                                for n, h in enumerate(kept, start=1)
                            )
                            found.append((f, path, passages))
                            break
        except Exception as exc:
            log.warning("backfill_failed", extra={"fields": {"error": f"{type(exc).__name__}: {exc}"[:500]}})
            return ""
        parts = []
        for f, path, passages in found:
            self.results.append(
                SearchResult(
                    queries=(),
                    passages=passages,
                    dropped=(),
                    pool=len(passages),
                    fallback=False,
                    error=None,
                    retried=False,
                    model=None,
                    total_tokens=None,
                    search_ms=0.0,
                    rerank_ms=0.0,
                    target=Target(company, period=f.period_key, basis=self.scope.basis),
                    read=path,
                )
            )
            head = (
                f"{' › '.join(path)} is left out of the report above; from {f.report_name} ({f.rcept_no}), "
                "the latest earlier report that states it:"
            )
            room = cap // len(found) - len(head) - 4
            parts.append(f"{head}\n\n{fit(self._blocks(passages), room)}")
        return "\n\n".join(parts)

    def _blocks(self, passages: Sequence[Passage]) -> list[tuple[str, str]]:
        """Each passage's heading and text as the model sees it; a piece of a split table says so when
        `get_table` is on, so the model knows there is more of it (task 6b.13)."""
        marks = self._piece_marks([p.hit for p in passages]) if self.table_render != "off" else {}
        return [
            (f"[{p.source_id}] {p.hit.header}{marks.get(p.source_id, '')}", p.hit.content[:MAX_PASSAGE_CHARS])
            for p in passages
        ]

    def _piece_marks(self, hits: Sequence[Any]) -> dict[str, str]:
        keys = list(dict.fromkeys((h.rcept_no, h.table_no) for h in hits if h.table_no is not None))
        if not keys:
            return {}
        try:
            with self.db.connection() as conn:
                pieces = self.browse.table_pieces(conn, keys)
        except Exception as exc:  # a mark is a hint: the passages go out without it
            log.warning(
                "table_pieces_failed", extra={"fields": {"error": f"{type(exc).__name__}: {exc}"[:500]}}
            )
            return {}
        marks = {}
        for h in hits:
            indexes = pieces.get((h.rcept_no, h.table_no), ()) if h.table_no is not None else ()
            if len(indexes) > 1 and h.chunk_index in indexes:
                n = indexes.index(h.chunk_index) + 1
                marks[f"{h.rcept_no}#{h.chunk_index}"] = (
                    f" (table piece {n} of {len(indexes)}: get_table for the rest)"
                )
        return marks

    # ---- the browsing tools (task 6b.12)

    def _list_filings(self, x: ListFilingsInput) -> tuple[str, bool]:
        company = self.scope.company(x.company)
        with self.db.connection() as conn:
            on_file = self.browse.filings(conn, company.corp_code, self._snapshot())
        if not on_file:
            return as_data("filings", f"{company.name}: No filing on file."), True
        lines = [f"{company.name}: {len(on_file)} filings on file (newest first)"]
        for f in on_file:
            try:
                self.scope.filing(f, f.rcept_no)
                mark = " | in scope"
            except ToolRefused:
                mark = ""
            lines.append(sections.filing_line(f) + mark)
        if self.scope.missing:
            lines.append("Asked for, not on file: " + ", ".join(self.scope.missing))
        return as_data("filings", fit_lines(lines, [line.split(" | ")[0] for line in lines])), False

    def _open(self, rcept_no: str) -> tuple[Any, Target]:
        """The filing a browsing call names, checked against the scope and the eval's snapshot."""
        rcept_no = rcept_no.strip()
        snapshot = self._snapshot()
        with self.db.connection() as conn:
            f = self.browse.filing(conn, rcept_no) if not snapshot or rcept_no in snapshot else None
        _, target = self.scope.filing(f, rcept_no)
        return f, target

    def _snapshot(self) -> tuple[str, ...]:
        return self.base.rcept_nos if self.base else ()

    def _list_sections(self, x: ListSectionsInput) -> tuple[str, bool]:
        f, _ = self._open(x.filing)
        with self.db.connection() as conn:
            rows = self.browse.sections(conn, f.rcept_no)
        lines = sections.contents_lines(rows)
        head = f"{f.report_name} ({f.rcept_no}): contents"
        if not lines:
            return as_data("sections", f"{head}\nNo section stored."), True
        return as_data(
            "sections", f"{head}\n" + fit_lines(lines, lines, MAX_RESULT_CHARS - len(head) - 1)
        ), False

    def _read_section(self, x: ReadSectionInput) -> tuple[str, bool]:
        path = tuple(t.strip() for t in x.section)
        if not 1 <= len(path) <= MAX_SECTION_DEPTH or not all(path):
            raise ToolRefused(
                f"give the section's 1-{MAX_SECTION_DEPTH} titles from the top, as list_sections shows"
            )
        if any(len(t) > MAX_QUERY_CHARS for t in path):
            raise ToolRefused(f"a section title is at most {MAX_QUERY_CHARS} characters")
        f, target = self._open(x.filing)
        start = time.perf_counter()
        with self.db.connection() as conn:
            got = self.browse.read(conn, f.rcept_no, path, MAX_READ_CHUNKS, self.scope.basis)
        head = f"{f.report_name} · {' › '.join(path)}: {len(got.hits)} of {got.total} chunks"
        if not got.hits:
            return as_data(
                "section", f"{head}\nNo chunk under this section; check its titles with list_sections."
            ), True
        passages = tuple(
            Passage(f"{h.rcept_no}#{h.chunk_index}", h, None, n, n, 0.0, ())
            for n, h in enumerate(got.hits, start=1)
        )
        self.results.append(
            SearchResult(
                queries=(),
                passages=passages,
                dropped=(),
                pool=got.total,
                fallback=False,
                error=None,
                retried=False,
                model=None,
                total_tokens=None,
                search_ms=(time.perf_counter() - start) * 1000,
                rerank_ms=0.0,
                target=target,
                read=path,
            )
        )
        tail = ""
        if (rest := got.total - len(got.hits)) > 0:
            tail = f"\n{TRIMMED} {rest} more chunks not read: {UNREAD}"
        extra = self._backfill(got.hits, target.company, MAX_RESULT_CHARS // 2)
        extra = f"\n\n{extra}" if extra else ""
        body = fit(self._blocks(passages), MAX_RESULT_CHARS - len(head) - len(tail) - len(extra) - 2)
        return as_data("section", f"{head}\n\n{body}{tail}{extra}"), False

    def _get_table(self, x: GetTableInput) -> tuple[str, bool]:
        if self.table_render == "off":
            raise ToolRefused("not available in this run")
        rcept_no, _, index = x.passage.strip().partition("#")
        if not rcept_no or not index.isdigit():
            raise ToolRefused("give a passage's source id as shown, e.g. 20260310000001#12")
        f, target = self._open(rcept_no)
        start = time.perf_counter()
        with self.db.connection() as conn:
            got = self.browse.table(conn, f.rcept_no, int(index), tables.MAX_TABLE_PIECES, self.scope.basis)
        if not got.hits:
            return as_data(
                "table",
                f"{x.passage.strip()} is not part of a stored table (a text passage, or another basis).",
            ), True
        hits = got.hits
        if self.table_render == "labelled":
            hits = tuple(replace(h, content=tables.labelled(h.content)) for h in hits)
        path = tuple(hits[0].section_path)
        passages = tuple(
            Passage(f"{h.rcept_no}#{h.chunk_index}", h, None, n, n, 0.0, ())
            for n, h in enumerate(hits, start=1)
        )
        self.results.append(
            SearchResult(
                queries=(),
                passages=passages,
                dropped=(),
                pool=got.total,
                fallback=False,
                error=None,
                retried=False,
                model=None,
                total_tokens=None,
                search_ms=(time.perf_counter() - start) * 1000,
                rerank_ms=0.0,
                target=target,
                read=path,
            )
        )
        head = f"{f.report_name} · {' › '.join(path)} · table: {len(hits)} of {got.total} pieces"
        tail = ""
        if (rest := got.total - len(hits)) > 0:
            tail = f"\n{TRIMMED} {rest} more pieces not read: the table is longer than one call reads"
        texts = (
            tables.rejoin([h.content for h in hits]) if self.table_render == "plain" else _drop_captions(hits)
        )
        blocks = [
            (f"[{p.source_id}] {p.hit.header}" if n == 0 else f"[{p.source_id}] (continued)", text)
            for n, (p, text) in enumerate(zip(passages, texts, strict=True))
        ]
        body = fit(blocks, MAX_RESULT_CHARS - len(head) - len(tail) - 2)
        return as_data("table", f"{head}\n\n{body}{tail}"), False

    # ---- get_financials

    def _financials(self, x: GetFinancialsInput) -> tuple[str, bool]:
        _bounded(x.companies, "companies", MAX_COMPANIES)
        _bounded(x.periods, "periods", MAX_PERIODS)
        _bounded(x.accounts, "accounts", MAX_ACCOUNTS)
        if any(not a.strip() or len(a) > MAX_ACCOUNT_CHARS for a in x.accounts):
            raise ToolRefused(f"an account is a non-empty name of at most {MAX_ACCOUNT_CHARS} characters")
        companies = [self.scope.company(c) for c in x.companies]
        periods = [p.strip() for p in x.periods]
        if outside := [p for p in periods if p not in self.scope.asked]:
            allowed = ", ".join(self.scope.asked) or "none (this question names no period)"
            raise ToolRefused(f"period {_echo(outside[0])} is not in this question's scope; use: {allowed}")
        if self.scope.basis and x.basis not in (None, self.scope.basis):
            raise ToolRefused(
                f"the question asks for {self.scope.basis}; use basis null or {self.scope.basis}"
            )
        basis = x.basis or self.scope.basis
        with self.db.connection() as conn:
            result = self.get_financials(
                conn, [c.corp_code for c in companies], periods, [a.strip() for a in x.accounts], basis
            )
        self.figures += result.figures
        self.missing += result.missing
        names = self.scope.names
        lines, ids = [], []
        for f in result.figures:
            figure_id, line = self._figure_line(f, names.get(f.corp_code, f.corp_code))
            lines.append(line)
            ids.append(figure_id)
        for m in result.missing:
            account = ACCOUNTS[m.account].label if m.account in ACCOUNTS else m.account
            lines.append(f"missing: {names.get(m.corp_code, m.corp_code)} {m.period} {account}: {m.detail}")
            ids.append(f"missing {m.period}")
        return as_data("figures", fit_lines(lines, ids) or "(none)"), not result.figures

    def _ledger_figure(self, f: Figure, company: str) -> str:
        assert f.source_id is not None
        unit = "원/주" if f.per_share else "원"
        label = f"{company} {f.period} {f.account_name}"
        self.ledger.add(calc_figure(f.source_id, f.value, unit, label, f.period, kind=f.kind, basis=f.basis))
        return f.source_id

    def _figure_line(self, f: Figure, company: str) -> tuple[str, str]:
        unit = "원/주" if f.per_share else "원"
        tail = ""
        if f.citation is not None:
            figure_id = self._ledger_figure(f, company)
        else:  # derived (Q4, Q2, H2): worked out on the loop's ledger, its inputs cited
            end, prev = (self._ledger_figure(i, company) for i in f.inputs)
            key = (f.corp_code, f.period, f.account, f.basis)
            if key not in self._derived:
                calc = self.ledger.derive(f.period, end, prev)
                self._derived[key] = calc.id or ""
            figure_id = self._derived[key]
            tail = f" | {f.formula}: {end} − {prev}"
        line = (
            f"{figure_id} | {company} | {f.period} | {f.account_name} ({f.basis}) | "
            f"{KIND_WORDS[f.kind]} | {show_amount(f.value, unit)}{tail}"
        )
        return figure_id, line

    # ---- get_report_facts

    def _report_facts(self, x: GetReportFactsInput) -> tuple[str, bool]:
        item = ITEMS[x.item]
        company = self.scope.company(x.company)
        periods, date_range = self.scope.facts_target(item, x.period)
        rcept_nos = self.base.rcept_nos if self.base else ()
        with self.db.connection() as conn:
            found = self.get_report_facts(
                conn, company.corp_code, item, periods=periods, date_range=date_range, rcept_nos=rcept_nos
            )
        when = x.period or ("every event filing" if item in DS005_ENDPOINTS else "latest report")
        head = f"{company.name} {x.item} ({when}): {len(found)} facts"
        if not found:
            return as_data("facts", f"{head}\nno stored facts for this item; try search_filings."), True
        found = ordered(found)
        room, kept = (
            MAX_RESULT_CHARS - len(head) - 1 - len(FACTS_TRIMMED.format(n=len(found))),
            0,
        )
        for f in found:  # a line is never longer than with the latest mark, so the room holds
            ln = fact_line(f, company.name, latest=True)
            if len(ln) + 1 > room:
                break
            room -= len(ln) + 1
            kept += 1
        shown = found[:kept]
        latest = latest_filings(shown)  # among the facts shown: what generate sees too
        lines = [fact_line(f, company.name, latest=f.rcept_no in latest) for f in shown]
        for f in shown:  # the loop may calculate on them, as on get_financials figures
            if (op := fact_operand(f, company.name)) is not None and op.id not in self.ledger:
                self.ledger.add(op)
        self.report_facts += shown
        body = [head, *lines]
        if kept < len(found):
            body.append(FACTS_TRIMMED.format(n=len(found) - kept))
        return as_data("facts", "\n".join(body)), False

    # ---- calculate

    def _calculate(self, x: CalculateInput) -> tuple[str, bool]:
        ids = [i.strip() for i in x.inputs]
        if not 1 <= len(ids) <= MAX_INPUTS:
            raise ToolRefused(f"give 1-{MAX_INPUTS} input ids")
        calc: Calculation = self.ledger.calculate(x.op, ids, years=x.years)
        text = (
            f"{calc.id} | {calc.op}: {calc.expression} = {show_amount(calc.value, calc.unit)}\n"
            f"inputs: {', '.join(calc.input_ids)}"
        )
        return as_data("calculation", text[:MAX_RESULT_CHARS]), False

    # ---- what the loop found

    def collected(self) -> tuple[Retrieval, FinancialsResult]:
        """Every search result, and every figure and missing line once, in the order found. A missing
        line for an account outside the catalog is left out: as in pipeline mode (`graph.financial_accounts`),
        such a figure comes from the passages, not a 'not found' gap (the model still saw the line)."""
        figures = list(
            {(f.corp_code, f.period, f.account, f.basis, f.kind): f for f in self.figures}.values()
        )
        missing = list(dict.fromkeys(m for m in self.missing if m.account in ACCOUNTS))
        return Retrieval(tuple(self.results), ()), FinancialsResult(tuple(figures), tuple(missing))

    def evidence(
        self, *, english: bool, gaps: Sequence[str] = (), names: Mapping[str, str] | None = None
    ) -> Evidence:
        """What the tools returned, numbered by source id for generate (6a's `gather`)."""
        retrieval, financials = self.collected()
        return gather(
            retrieval,
            financials,
            names or self.scope.names,
            english=english,
            gaps=gaps,
            report_facts=self.unique_report_facts(),
        )

    def unique_report_facts(self) -> tuple[ReportFact, ...]:
        """Every fact the model was shown, each once, in the order found."""
        return tuple({f.source_id: f for f in self.report_facts}.values())


def _drop_captions(hits: Sequence[Any]) -> list[str]:
    """Labelled pieces in order, a later one without the caption lines it repeats from the piece before."""
    shown: list[str] = []
    before: list[str] = []
    for h in hits:
        lines = h.content.split("\n")
        head = list(itertools.takewhile(lambda line: not line.startswith("- "), lines))
        same = head and head == before
        shown.append("\n".join(lines[len(head) :]) if same else h.content)
        before = head
    return shown


def _bounded(items: Sequence[str], what: str, cap: int) -> None:
    if not 1 <= len(items) <= cap:
        raise ToolRefused(f"give 1-{cap} {what}")
