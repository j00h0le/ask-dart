"""The lean agent's retrieval tools (task L.1): plain methods the agent calls by name, each returning
text for the model with a citable id on every item, and recording each item in one registry (what the
number check and the citations read later).

Filters are hints, never walls: a filtered search that finds nothing runs again on the company alone
and says so. Company names resolve in code (the 30 covered companies); periods are not policed, each
result shows its own. Filing text is wrapped as data so it cannot close its tag.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any, Literal

from backend.agent import report_facts as rf
from backend.agent import sections
from backend.agent.resolve import resolve_company
from backend.search.keyword import Hit, SearchFilters
from backend.search.rerank import Reranker, rerank

POOL = 50  # chunks the hybrid search hands the reranker
TOP_K = 8  # passages a search returns
MAX_PASSAGE_CHARS = 1500  # of each passage's text
MAX_READ_CHUNKS = 20  # chunks one read_section returns
EVENT_REPORT = "주요사항보고서"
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
    registry: Registry = field(default_factory=Registry)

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
        if company:
            found = self._company(company)
            if isinstance(found, str):
                return as_data("passages", found)
            corp_codes = (found[0],)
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
        hits = list(self.search(query, wanted, POOL))
        head = ""
        if not hits and wanted != filters:
            asked = ", ".join(
                f"{k}={v}"
                for k, v in (("year", year), ("report_type", report_type), ("section", section))
                if v
            )
            head = f"nothing matched {asked}; results without those filters:\n\n"
            hits = list(self.search(query, filters, POOL))
        if not hits:
            return as_data("passages", "No passages found. Try other terms, or another tool.")
        ranked = rerank(query, hits, TOP_K, reranker=self.reranker)
        note = " (reranker unavailable: search order)" if ranked.fallback else ""
        blocks = [self._passage(r.hit) for r in ranked.hits]
        return as_data("passages", f"{head}{len(blocks)} passages{note}\n\n" + "\n\n".join(blocks))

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
        head = f"{name} {item} ({period or 'latest'}): {len(facts)} facts"
        if not facts:
            return as_data("facts", f"{head}\nNo stored facts for this item; try search_filings.")
        facts = rf.ordered(facts)
        latest = rf.latest_filings(facts)
        lines = []
        for f in facts:
            line = rf.line(f, name, latest=f.rcept_no in latest)
            lines.append(line)
            self.registry.add(
                Source(f.source_id, "fact", name, f.rcept_no, f.report_name, f.label, line, f.value_period)
            )
        return as_data("facts", "\n".join([head, *lines]))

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
        """Where a section this report leaves out is stated: the latest earlier regular report."""
        with self.db.connection() as conn:
            on_file = self.browse.filings(conn, h.corp_code, self._base().rcept_nos)
        earlier = [f for f in on_file if f.period_key and f.rcept_no < h.rcept_no]
        if not earlier:
            return "\n(This report leaves this section out.)"
        f, path = earlier[0], SEP.join(h.section_path)
        return (
            f"\n(This report leaves this section out; {f.report_name} has it: "
            f'read_section(filing="{f.rcept_no}", section="{path}"))'
        )
