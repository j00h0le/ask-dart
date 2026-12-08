"""The lean agent's tools, retrieval (task L.1) and figures (task L.2): plain methods the agent calls by
name, each returning text for the model with a citable id on every item, and recording each item in
one registry (what the number check and the citations read later).

Filters are hints, never walls: a filtered search that finds nothing runs again on the company alone
and says so. Company names resolve in code (the 30 covered companies); periods are not policed, each
result shows its own. Filing text is wrapped as data so it cannot close its tag.

Each tool is defined once: its method here and its argument model below; `lean_tools` turns one
turn's bound methods into LangChain tools with those models as strict `args_schema` (task L.3a).
"""

from __future__ import annotations

import inspect
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any, Literal

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field

from backend.agent import financials as fin
from backend.agent import report_facts as rf
from backend.agent import sections
from backend.agent.calculate import (
    PERIOD,
    PERIOD_END,
    Calculation,
    CalculationError,
    Ledger,
    Operand,
    calculate,
)
from backend.agent.calculate import figure as calc_figure
from backend.agent.figure_map import map_figures
from backend.agent.generate import KIND_WORDS, show_amount
from backend.agent.resolve import resolve_company
from backend.lean import trace
from backend.lean.figures import (
    METRICS,
    Copied,
    Metric,
    evaluate,
    flow_kind,
    parse,
    read_copied,
    resolve_metric,
    subtraction,
)
from backend.search.keyword import Hit, SearchFilters
from backend.search.rerank import Reranker, rerank

POOL = 50  # chunks the hybrid search hands the reranker
TOP_K = 8  # passages a search returns
MAX_PASSAGE_CHARS = 1500  # of each passage's text
MAX_READ_CHUNKS = 20  # chunks one read_section returns
EVENT_REPORT = "주요사항보고서"
REPORT_TYPES = {"Q1": "분기보고서", "H1": "반기보고서", "Q3": "분기보고서", "FY": "사업보고서"}
REPORT_TYPES |= {"Q2": "반기보고서", "Q4": "사업보고서", "H2": "사업보고서"}  # the report that ends with it
SEP = " > "  # between section titles, as the tools show and take them

# A chunk that only says its report leaves the section out ("분기보고서에는 본 항목을 기재하지 않습니다")
MAX_OMITTED_CHARS = 400
_OMITTED = re.compile(r"기재(?:를|하지)?\s*(?:않|생략|아니)")
_OMITTED_WHERE = re.compile(r"분기|반기|금번\s*보고서|작성\s*기준|실무\s*안내")

Search = Callable[[str, SearchFilters, int], Sequence[Hit]]


@dataclass(frozen=True)
class Source:
    """One citable item a tool returned."""

    id: str
    kind: Literal["passage", "figure", "fact", "calc"]
    company: str
    rcept_no: str
    report: str
    section: str  # section path, or the item's name for figures and facts
    text: str  # what the model was shown for it
    period: str | None = None  # e.g. 2025FY; None for an event filing
    basis: str | None = None  # 연결 | 별도, when stored
    value: str | None = None  # the one value it states, as shown; None for a passage or a text fact
    value_en: str | None = None  # the same value for an English report
    measure: str | None = None  # 3개월 | 누적 | 기말 잔액, for a statement figure or a calculation on them


@dataclass
class Registry:
    """Every item the tools returned, each id once, in the order found."""

    _items: dict[str, Source] = field(default_factory=dict)

    def add(self, source: Source) -> None:
        self._items.setdefault(source.id, source)

    def get(self, source_id: str) -> Source | None:
        return self._items.get(source_id)

    def ids(self) -> tuple[str, ...]:
        return tuple(self._items)


def as_data(tag: str, text: str) -> str:
    """Untrusted text inside `<tag>`, its `<` escaped so it cannot close the tag; `>` stays readable
    (section paths use it)."""
    return f"<{tag}>\n{text.replace('<', '&lt;')}\n</{tag}>"


def omitted(content: str) -> bool:
    text = content.strip()
    return len(text) <= MAX_OMITTED_CHARS and bool(_OMITTED.search(text) and _OMITTED_WHERE.search(text))


def _period(fiscal_year: int | None, period: str | None) -> str | None:
    return f"{fiscal_year}{period}" if fiscal_year and period else None


def period_order(period: str) -> tuple[int, int]:
    """A period label's place in time, by the quarter it ends in."""
    m = PERIOD.match(period.strip())
    return (int(m.group(1)), PERIOD_END[m.group(2)]) if m else (0, 0)


def _fact_period(f: rf.ReportFact) -> str:
    return _period(f.fiscal_year, f.period) or ""


def _on_file(period: str) -> str:
    return f" · latest report on file: {period}" if period else ""


def _year_range(year: int) -> tuple[date, date]:
    return date(year, 1, 1), date(year, 12, 31)


@dataclass
class Toolbox:
    """One conversation turn's tools. `db` lends connections (`store.open_pool()`); `base` narrows
    every read (the eval's corpus snapshot)."""

    db: Any
    search: Search
    reranker: Reranker
    browse: Any = sections  # filings, sections, reads (`backend.agent.sections`)
    facts: Callable[..., list[rf.ReportFact]] = rf.fetch
    base: SearchFilters | None = None
    load_rows: fin.Loader = fin.load_rows  # `financials` rows (fakes in tests)
    cite: fin.Citer = map_figures  # figure → statement cell
    registry: Registry = field(default_factory=Registry)
    ledger: Ledger = field(default_factory=Ledger)  # figures and facts shown, and calc:N results
    on_search: Callable[[trace.SearchTrace], None] = trace.stream  # told each time a search moves on
    _searches: int = 0
    _results: dict[str, Operand] = field(default_factory=dict)  # expression results, expr:N
    _accounts: dict[str, tuple[str, str]] = field(default_factory=dict)  # figure id: (corp_code, account)
    _derived: dict[str, Calculation] = field(default_factory=dict)  # derived periods, once each

    # ---- search_filings

    def search_filings(
        self,
        query: str,
        company: str | None = None,
        year: int | None = None,
        report_type: str | None = None,
        section: str | None = None,
    ) -> str:
        """Hybrid search (meaning + keywords, RRF), reranked against `query`; the top passages."""
        query = query.strip()
        corp_codes: tuple[str, ...] = ()
        within: dict[str, str] = {}  # the filters, as the trace shows them
        if company:
            found = self._company(company)
            if isinstance(found, str):
                return as_data("passages", found)
            corp_codes = (found[0],)
            within = {"company": found[1]}
        filters = replace(self._base(), corp_codes=corp_codes)
        wanted = replace(filters)
        if report_type:
            wanted = replace(wanted, report_types=(report_type,))
        if year and report_type == EVENT_REPORT:
            wanted = replace(wanted, filed_from=_year_range(year)[0], filed_to=_year_range(year)[1])
        elif year:
            wanted = replace(wanted, fiscal_years=(year,))
        if section:
            wanted = replace(wanted, section_prefix=tuple(t.strip() for t in section.split(SEP)))
        hints = {
            k: str(v) for k, v in (("year", year), ("report_type", report_type), ("section", section)) if v
        }
        hits, seen = self._candidates(query, wanted, within | hints)
        head = ""
        if not hits and wanted != filters:
            asked = ", ".join(f"{k}={v}" for k, v in hints.items())
            head = f"nothing matched {asked}; results without those filters:\n\n"
            hits, seen = self._candidates(query, filters, within, widened=True)
        if not hits:
            return as_data("passages", "No passages found. Try other terms, or another tool.")
        ranked = rerank(query, hits, TOP_K, reranker=self.reranker)
        self.on_search(trace.reranked(seen, ranked, SEP))
        note = " (reranker unavailable: search order)" if ranked.fallback else ""
        blocks = [self._passage(r.hit) for r in ranked.hits]
        return as_data("passages", f"{head}{len(blocks)} passages{note}\n\n" + "\n\n".join(blocks))

    def _candidates(
        self, query: str, filters: SearchFilters, within: dict[str, str], widened: bool = False
    ) -> tuple[list[Hit], trace.SearchTrace]:
        """The pool for the reranker, and the search's trace so far."""
        self._searches += 1
        seen = trace.started(
            self._searches, query, within, widened, pool=POOL, top_k=TOP_K, reranker=self.reranker.id
        )
        self.on_search(seen)
        try:
            hits = self.search(query, filters, POOL)
        except Exception:
            self.on_search(trace.broken(seen))
            raise
        seen = trace.searched(seen, hits)
        self.on_search(seen)
        return list(hits), seen

    # ---- read_section

    def read_section(self, filing: str, section: str) -> str:
        """A filing's section (and its subsections) in order; the contents when `section` is blank or
        not found."""
        filing = filing.strip()
        allowed = self._base().rcept_nos
        with self.db.connection() as conn:
            f = self.browse.filing(conn, filing) if not allowed or filing in allowed else None
            if f is None:
                return as_data("section", f"Filing {filing} is not on file. Search finds filing ids.")
            path = tuple(t.strip() for t in section.split(SEP) if t.strip())
            got = self.browse.read(conn, filing, path, MAX_READ_CHUNKS) if path else None
            if got is None or not got.hits:
                rows = self.browse.sections(conn, filing)
                head = f"No section '{section}' in {filing}. " if path else ""
                lines = [f"{SEP.join(r.path)} ({r.chunks} chunks)" for r in rows if r.path]
                return as_data("section", f"{head}Contents of {f.report_name}:\n" + "\n".join(lines))
        blocks = [self._passage(h) for h in got.hits]
        head = f"{f.report_name} · {SEP.join(path)}: {len(got.hits)} of {got.total} chunks"
        return as_data("section", head + "\n\n" + "\n\n".join(blocks))

    # ---- get_report_facts

    def get_report_facts(self, company: str, item: str, period: str | None = None) -> str:
        """DART's structured report data for one item: a report period (e.g. 2025FY, none: the latest
        report) or, for an event item, a year (none: every filing)."""
        code = rf.ITEMS.get(item.strip())
        if code is None:
            return as_data("facts", f"Unknown item '{item}'. Items: {', '.join(rf.ITEMS)}.")
        found = self._company(company)
        if isinstance(found, str):
            return as_data("facts", found)
        corp_code, name = found
        period = period.strip() if period else None
        periods: tuple[str, ...] = ()
        date_range = None
        if code in rf.DS005_ENDPOINTS:
            if period and period[:4].isdigit():
                date_range = _year_range(int(period[:4]))
        elif period:
            periods = (period,)
        with self.db.connection() as conn:
            facts = self.facts(
                conn,
                corp_code,
                code,
                periods=periods,
                date_range=date_range,
                rcept_nos=self._base().rcept_nos,
            )
            newest = self._latest(conn, corp_code)
        stored = "" if code in rf.DS005_ENDPOINTS else ", ".join(sorted({_fact_period(f) for f in facts}))
        head = f"{name} {item} ({period or stored or 'latest'}): {len(facts)} facts{_on_file(newest)}"
        if not facts:
            return as_data("facts", f"{head}\nNo stored facts for this item; try search_filings.")
        note = ""
        if not period and stored and newest and newest not in stored:
            # quarterly reports leave many items out of DART's structured data
            note = (
                f"\nThese facts are older than the latest report ({newest}), which may state the item in its "
                f'text: search_filings(query="{item}", company="{name}", year={newest[:4]}, '
                f'report_type="{REPORT_TYPES[newest[4:]]}")'
            )
        if code == "empSttus":
            # DART's data has 1인평균 급여액 by segment and sex only; the report's table prints the total. It
            # isn't pay over year-end headcount (NC 2025: 109백만원 that way, 117백만원 printed)
            at = max((_fact_period(f) for f in facts), key=period_order)
            note += (
                "\nThe company-wide average pay (1인평균 급여액) is not in these facts; the report's "
                "employee table prints it in its total row. If it is asked for, read it there and never "
                'divide total pay by headcount: search_filings(query="직원 현황 1인평균 급여액 합계", '
                f'company="{name}", year={at[:4]}, report_type="{REPORT_TYPES[at[4:]]}")'
                "\nThe headcount covers the company alone, without subsidiaries. For sales or profit per "
                "employee, divide the 별도 figure by the headcount's [id] in calculate_metric."
            )
        facts = rf.ordered(facts)
        latest = rf.latest_filings(facts)
        lines = []
        for f in facts:
            line = rf.line(f, name, latest=f.rcept_no in latest)
            lines.append(line)
            self.registry.add(
                Source(
                    f.source_id,
                    "fact",
                    name,
                    f.rcept_no,
                    f.report_name,
                    f.label,
                    line,
                    f.value_period,
                    value=rf.show_value(f) if f.value is not None else None,
                    value_en=rf.show_value(f, english=True) if f.value is not None else None,
                )
            )
            if (op := rf.operand(f, name)) is not None and op.id not in self.ledger:
                self.ledger.add(op)  # calculate_metric may use it in an expression
        return as_data("facts", "\n".join([head, *lines])) + note

    # ---- get_financials

    def get_financials(
        self,
        company: str,
        accounts: Sequence[str] | str,
        periods: Sequence[str] | str,
        basis: str | None = None,
    ) -> str:
        """DART's structured statement figures: everyday account words (매출, 판관비, operating profit)
        mapped through the account catalog, for each period (2025FY, 2026Q3, 2025Q4, 2026H1), on one
        basis (연결 by default, or 별도)."""
        words = [accounts] if isinstance(accounts, str) else list(accounts)
        labels = [periods] if isinstance(periods, str) else list(periods)
        found = self._company(company)
        if isinstance(found, str):
            return as_data("figures", found)
        corp_code, name = found
        notes = [self._mapping(w) for w in words]
        try:
            with self.db.connection() as conn:
                result = fin.get_financials(
                    conn,
                    [corp_code],
                    [p.strip() for p in labels],
                    [w.strip() for w in words],
                    basis,
                    load=self._rows,
                    cite=self.cite,
                )
                newest = self._latest(conn, corp_code)
        except (ValueError, CalculationError) as e:
            return as_data("figures", f"Can't fetch: {e}")
        lines = [n for n in notes if n]
        lines += [self._enter(f, name)[1] for f in result.figures]
        for m in result.missing:
            label = fin.ACCOUNTS[m.account].label if m.account in fin.ACCOUNTS else m.account
            lines.append(f"missing: {m.period} {label}: {m.detail}")
        head = f"{name} figures ({basis or fin.DEFAULT_BASIS}): {len(result.figures)}{_on_file(newest)}"
        note = ""
        if newest and all(period_order(p) < period_order(newest) for p in labels):
            note = (
                f"\nThe latest report is {newest}, newer than these periods: unless the question names a "
                f"period, fetch {newest} and answer from it."
            )
        if unstored := [m.period for m in result.missing if m.reason == "basis_not_stored"]:
            at = max(unstored, key=period_order)  # DART's stored figures are 연결 only (ADR 0023)
            asked = basis or fin.DEFAULT_BASIS
            note += (
                f"\nThe report's own {asked} statements print these: "
                f'search_filings(query="{asked} 재무제표 {" ".join(words)}", company="{name}", '
                f'year={at[:4]}, report_type="{REPORT_TYPES[at[4:]]}"), then use the number with its id.'
            )
        return as_data("figures", "\n".join([head, *lines])) + note

    # ---- calculate_metric

    def calculate_metric(
        self,
        metric: str | None = None,
        company: str | None = None,
        period: str | None = None,
        account: str | None = None,
        compare_to: str | None = None,
        expression: str | None = None,
        basis: str | None = None,
        ytd: bool = False,
    ) -> str:
        """A metric from the formula library (operating margin, debt ratio, growth, cagr, ...) or an
        expression (`+ - * /` over account words, `[ids]` and numbers copied as `number[id]`), in
        code, on inputs of one period, kind and basis. Returns the result, its formula and each input with
        its id."""
        if bool(metric and metric.strip()) == bool(expression and expression.strip()):
            return as_data("calculation", "Give one of metric or expression.")
        try:
            if metric:
                m = resolve_metric(metric)
                if m is None:
                    names = ", ".join(x.key for x in METRICS)
                    return as_data(
                        "calculation",
                        f"Unknown metric '{metric}'. Metrics: {names}; or pass an expression "
                        "(e.g. '영업이익 / 매출액').",
                    )
                calc, label, name = self._metric(m, company, period, account, compare_to, basis, ytd)
            else:
                calc, label, name = self._expression(expression or "", company, period, basis, ytd)
        except (ValueError, ArithmeticError) as e:  # CalculationError is a ValueError
            return as_data("calculation", f"Can't calculate: {e or type(e).__name__}")
        return as_data("calculation", self._show_calc(calc, label, name))

    def _metric(
        self,
        m: Metric,
        company: str | None,
        period: str | None,
        account: str | None,
        compare_to: str | None,
        basis: str | None,
        ytd: bool,
    ) -> tuple[Calculation, str, str]:
        corp_code, name = self._need(company, period)
        assert period is not None
        if m.op == "ratio":
            num, den = (fin.ACCOUNTS[a].label for a in m.accounts)
            got = self._fetch(corp_code, name, [period], [num, den], basis, ytd)
            calc = self.ledger.calculate("ratio", [got[(num, period)], got[(den, period)]])
            return calc, f"{period} {m.label}", name
        if not account or not account.strip():
            raise ValueError(f"{m.key} needs an account (e.g. 매출액)")
        if compare_to is None:
            if m.op == "cagr":
                raise ValueError("cagr needs compare_to: the start period (e.g. 2022FY)")
            compare_to = f"{int(period[:4]) - 1}{period[4:]}"
        got = self._fetch(corp_code, name, [compare_to, period], [account], basis, ytd)
        calc = self.ledger.calculate(m.op, [got[(account, compare_to)], got[(account, period)]])
        label = fin.resolve_account(account).label
        return calc, f"{compare_to}→{period} {label} {m.label}", name

    def _expression(
        self, expression: str, company: str | None, period: str | None, basis: str | None, ytd: bool
    ) -> tuple[Calculation, str, str]:
        parsed = parse(expression)
        operands: dict[str, Operand] = {}
        name = ""
        if parsed.accounts:
            corp_code, name = self._need(company, period)
            assert period is not None
            got = self._fetch(corp_code, name, [period], list(parsed.accounts), basis, ytd)
            operands.update({a: self._operand(got[(a, period)]) for a in parsed.accounts})
        unknown = [i for i in parsed.ids if self._find(i) is None]
        if unknown:
            raise ValueError(f"unknown id {unknown[0]!r}: use ids the tools returned")
        operands.update({f"[{i}]": self._operand(i) for i in parsed.ids})
        pair = subtraction(parsed)
        if pair and self._one_figure_in_two_periods(*pair):
            calc = calculate("difference", [self._operand(i) for i in pair])
        else:
            calc = evaluate(parsed, operands, {c: self._copied(c) for c in parsed.copied})
        rid = f"expr:{len(self._results) + 1}"
        calc = Calculation(**{**calc.__dict__, "id": rid})
        self._results[rid] = calc.operand()
        return calc, period or "", name

    def _one_figure_in_two_periods(self, first: str, second: str) -> bool:
        """The same company's same account, or a result from the same accounts (a margin). By the account
        it was fetched as: reports rename theirs (매출액, then 영업수익)."""
        a, b = self._operand(first), self._operand(second)
        if not (a.period and b.period) or a.period == b.period:
            return False
        of_a, of_b = (tuple(dict.fromkeys(self._accounts.get(s) for s in o.sources)) for o in (a, b))
        return None not in of_a and of_a == of_b

    def _copied(self, c: Copied) -> Operand:
        """A number copied from a passage, checked against the text the model was shown."""
        source = self.registry.get(c.id)
        if source is None:
            raise ValueError(f"unknown id {c.id!r}: use ids the tools returned")
        if self._find(c.id) is not None:
            raise ValueError(f"{c.text}[{c.id}]: that id is one exact figure, write [{c.id}] alone")
        value, unit = read_copied(c, source.text)
        # no period or kind: a table prints several periods side by side
        return calc_figure(
            c.id, value, unit, f"{'-' if value < 0 else ''}{c.number}{unit}", basis=source.basis
        )

    # ---- figures, shared

    def _rows(self, conn: Any, corp_codes: Sequence[str], years: Sequence[int]) -> list[fin.FinancialRow]:
        rows = self.load_rows(conn, corp_codes, years)
        allowed = self._base().rcept_nos
        return [r for r in rows if r.rcept_no in allowed] if allowed else rows

    def _mapping(self, word: str) -> str:
        """How an account word was read, said when it isn't the catalog's own name."""
        w = word.strip()
        if w and resolve_metric(w) and not fin.resolve_account(w).ids:
            return f"'{w}' is a metric, not an account: use calculate_metric"
        try:
            a = fin.resolve_account(w)
        except ValueError:
            return ""
        if not a.ids:
            return f"'{w}' is not a standard account: matched by its own name in the statements"
        return "" if w in (a.label, a.key) else f"'{w}' → {a.label}"

    def _need(self, company: str | None, period: str | None) -> tuple[str, str]:
        if not company or not period:
            raise ValueError("a metric over accounts needs company and period")
        found = self._company(company)
        if isinstance(found, str):
            raise ValueError(found)
        flow_kind(period.strip())  # a period label, or refused
        return found

    def _fetch(
        self,
        corp_code: str,
        name: str,
        periods: list[str],
        words: list[str],
        basis: str | None,
        ytd: bool,
    ) -> dict[tuple[str, str], str]:
        """Each (word, period)'s ledger id, of the kind the period's metric takes: a balance, or the
        flow `flow_kind` names. Anything missing is refused with the reason."""
        with self.db.connection() as conn:
            result = fin.get_financials(
                conn, [corp_code], periods, words, basis, load=self._rows, cite=self.cite
            )
        if result.missing:
            m = result.missing[0]
            label = fin.ACCOUNTS[m.account].label if m.account in fin.ACCOUNTS else m.account
            raise ValueError(f"{name} {m.period} {label}: {m.detail}")
        got: dict[tuple[str, str], str] = {}
        for word in words:
            key = fin.resolve_account(word).key
            for p in periods:
                wanted = flow_kind(p, ytd)
                figs = [f for f in result.figures if f.account == key and f.period == p]
                pick = next((f for f in figs if f.kind in (wanted, "balance")), None)
                if pick is None:
                    raise ValueError(f"no {KIND_WORDS.get(wanted, wanted)} figure for {word} in {p}")
                got[(word, p)] = self._enter(pick, name)[0]
        return got

    def _enter(self, f: fin.Figure, company: str) -> tuple[str, str]:
        """A figure into the ledger and the registry: (its id, its line). A derived period (Q4, Q2, H2)
        is worked out on the ledger from its two cited inputs and gets a calc id."""
        unit = "원/주" if f.per_share else "원"
        what = f"{f.period} · {f.account_name} ({f.basis}) · {KIND_WORDS[f.kind]}"

        shown = {
            "value": show_amount(f.value, unit),
            "value_en": show_amount(f.value, unit, english=True),
            "measure": KIND_WORDS[f.kind],
        }

        def line_of(fid: str, tail: str = "") -> str:
            return f"[{fid}] {what} · {shown['value']}{tail}"

        if f.citation is not None:
            fid = f.source_id or ""
            label = f"{company} {f.period} {f.account_name}"
            # strict: an id already held with another value is refused, never silently reused
            self.ledger.add(calc_figure(fid, f.value, unit, label, f.period, kind=f.kind, basis=f.basis))
            self._accounts.setdefault(fid, (f.corp_code, f.account))
            line = line_of(fid)
            self.registry.add(
                Source(
                    fid,
                    "figure",
                    company,
                    f.citation.rcept_no,
                    "",
                    f.account_name,
                    line,
                    f.period,
                    f.basis,
                    **shown,
                )
            )
            return fid, line
        end, prev = (self._enter(i, company)[0] for i in f.inputs)
        key = f"{f.corp_code}|{f.period}|{f.account}|{f.basis}"
        if key not in self._derived:
            self._derived[key] = self.ledger.derive(f.period, end, prev)
        calc = self._derived[key]
        assert calc.id
        line = line_of(calc.id, f" | {calc.op}: [{end}] − [{prev}]")
        self.registry.add(
            Source(calc.id, "calc", company, "", "", f.account_name, line, f.period, f.basis, **shown)
        )
        return calc.id, line

    def _find(self, source_id: str) -> Operand | None:
        if source_id in self._results:
            return self._results[source_id]
        return self.ledger.get(source_id) if source_id in self.ledger else None

    def _operand(self, source_id: str) -> Operand:
        found = self._find(source_id)
        assert found is not None
        return found

    def _show_calc(self, calc: Calculation, label: str, company: str) -> str:
        assert calc.id
        title = " ".join(x for x in (company, label) if x)
        basis = f" ({calc.basis})" if calc.basis else ""
        value = show_amount(calc.rounded(2), calc.unit)
        head = f"[{calc.id}] {title}{basis} = {value}"
        lines = [head, f"formula: {calc.formula}", "inputs:"]
        for i in dict.fromkeys(calc.input_ids):
            src = self.registry.get(i)
            if src and src.kind == "passage":  # never its text: the number check trusts a calc's every number
                lines.append(f"[{i}] the numbers copied from it are in the formula")
            else:
                lines.append(src.text if src else f"[{i}] {self._operand(i).label}")
        text = "\n".join(lines)
        measure = KIND_WORDS.get(calc.kind) if calc.kind else None
        self.registry.add(
            Source(
                calc.id,
                "calc",
                company,
                "",
                "",
                label,
                text,
                calc.period,
                calc.basis,
                value=value,
                value_en=show_amount(calc.rounded(2), calc.unit, english=True),
                measure=measure,
            )
        )
        return text

    # ---- shared

    def _base(self) -> SearchFilters:
        return self.base or SearchFilters()

    def _company(self, mention: str) -> tuple[str, str] | str:
        """(corp code, name), or a sentence for the model when the name isn't one company of the 30."""
        match = resolve_company(mention)
        if match.status == "covered":
            return match.companies[0].corp_code, match.companies[0].name
        if match.status == "ambiguous":
            names = ", ".join(c.name for c in match.companies)
            return f"'{mention}' could be several companies: {names}. Name one."
        return f"'{mention}' is not one of the 30 covered companies."

    def _latest(self, conn: Any, corp_code: str) -> str:
        """The period of the company's latest regular report ("" with none), for a tool's head line: the
        model can't know what is filed. By period, not filing date: a correction of an old report is
        filed late."""
        reports = [
            f
            for f in self.browse.filings(conn, corp_code, self._base().rcept_nos)
            if f.fiscal_year and f.period
        ]
        if not reports:
            return ""
        f = max(reports, key=lambda f: (f.fiscal_year, PERIOD_END[f.period]))
        return f.period_key or ""

    def _passage(self, h: Hit) -> str:
        sid = f"{h.rcept_no}#{h.chunk_index}"
        path = SEP.join(h.section_path)
        period = _period(h.fiscal_year, h.period)
        basis = h.basis if h.basis in ("연결", "별도") else None
        heading = " · ".join(p for p in (h.company, h.report_name, period, path, basis) if p)
        text = h.content[:MAX_PASSAGE_CHARS]
        self.registry.add(
            Source(sid, "passage", h.company, h.rcept_no, h.report_name, path, text, period, basis)
        )
        block = f"[{sid}] {heading}\n{text}"
        if omitted(h.content):
            block += self._elsewhere(h)
        return block

    def _elsewhere(self, h: Hit) -> str:
        """Where a section this report leaves out is stated: the latest earlier regular report that has it
        (a 반기보고서 may leave out what a 분기보고서 does)."""
        path = h.section_path
        with self.db.connection() as conn:
            for f in self.browse.filings(conn, h.corp_code, self._base().rcept_nos):
                if not f.period_key or f.rcept_no >= h.rcept_no:
                    continue
                got = self.browse.read(conn, f.rcept_no, path, MAX_READ_CHUNKS)
                if any(not omitted(x.content) for x in got.hits):
                    return (
                        f"\n(This report leaves this section out; {f.report_name} has it: "
                        f'read_section(filing="{f.rcept_no}", section="{SEP.join(path)}"))'
                    )
        return "\n(This report leaves this section out.)"


# ---------------------------------------------------------------- the tools the model sees (task L.3a)
# Each model's docstring is the tool's description, its fields the arguments. `extra="forbid"`: a
# misspelled argument is an error the model reads, never a silent default.


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchFilingsArgs(_Strict):
    """Search the filings by meaning and keywords; returns the best passages, each with a citable id.
    The filters are hints: a filtered search that finds nothing runs again more widely and says so."""

    query: str = Field(description="What to find, in the words a filing would use")
    company: str | None = Field(None, description="Company name, e.g. 삼성전자")
    year: int | None = Field(None, description="Fiscal year, e.g. 2025")
    report_type: str | None = Field(None, description="사업보고서, 반기보고서, 분기보고서 or 주요사항보고서")
    section: str | None = Field(None, description="Section title words, e.g. 사업의 내용")


class ReadSectionArgs(_Strict):
    """Read one section of a filing in order; with a blank or unknown section, list the contents."""

    filing: str = Field(description="The filing id (rcept_no) a search result showed")
    section: str = Field(description="Section path as shown, titles joined by ' > '; blank for contents")


class GetReportFactsArgs(_Strict):
    """DART's structured report data for one item (직원 현황, 최대주주 현황, 배당, 주식의 총수, 자기주식,
    회계감사인, and event decisions such as 유상증자 결정)."""

    company: str = Field(description="Company name")
    item: str = Field(description="The item's name, e.g. 직원 현황")
    period: str | None = Field(None, description="Report period such as 2025FY, or a year for an event item")


class GetFinancialsArgs(_Strict):
    """Statement figures from DART's structured financials for everyday account words and periods."""

    company: str = Field(description="Company name")
    accounts: list[str] = Field(description="Account words, e.g. ['매출액', '영업이익']")
    periods: list[str] = Field(description="Periods such as 2025FY, 2026Q3, 2026H1")
    basis: str | None = Field(None, description="연결 (default) or 별도")


class CalculateMetricArgs(_Strict):
    """Calculate in code: a named metric (operating margin, debt ratio, growth, cagr, ...) or an
    expression over account words, [ids] of figures, and numbers copied from a passage with its id.
    Give exactly one of metric or expression."""

    metric: str | None = Field(None, description="Metric name, e.g. operating_margin, growth")
    company: str | None = Field(None, description="Company name")
    period: str | None = Field(None, description="Period such as 2025FY")
    account: str | None = Field(None, description="The account a growth or cagr metric is about")
    compare_to: str | None = Field(None, description="The earlier period for growth or cagr")
    expression: str | None = Field(
        None,
        description="e.g. '영업이익 / 매출액' or '[f3] - [f7]' (one figure in two years, or two margins: "
        "the change); a number only a passage shows is copied as "
        "printed with the passage's id, e.g. a change: '(1,200[p1] - 1,000[p1]) / 1,000[p1]'",
    )
    basis: str | None = Field(None, description="연결 (default) or 별도")
    ytd: bool = Field(False, description="Use year-to-date figures for a quarter")


ARGS: dict[str, type[_Strict]] = {
    "search_filings": SearchFilingsArgs,
    "read_section": ReadSectionArgs,
    "get_report_facts": GetReportFactsArgs,
    "get_financials": GetFinancialsArgs,
    "calculate_metric": CalculateMetricArgs,
}


def lean_tools(toolbox: Any) -> list[StructuredTool]:
    """The five tools for one turn, from `toolbox`'s bound methods (a `Toolbox`, or a fake with the
    same methods). Every field reaches the method, unset ones at the model's default, which matches
    the method's own (a test holds them equal). Errors are left to the agent's standard tool error
    handling."""
    return [
        StructuredTool.from_function(
            func=getattr(toolbox, name),
            name=name,
            description=inspect.cleandoc(args.__doc__ or name),
            args_schema=args,
        )
        for name, args in ARGS.items()
    ]
