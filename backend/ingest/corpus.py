"""The corpus: which companies and which of their filings we index (ADR 0012, 0013).

Change the company list here; nothing else needs editing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from backend.ingest.dart_client import Filing


@dataclass(frozen=True)
class CorpusCompany:
    stock_code: str  # 6-digit KRX code; DART lookups go by this, never by name (ADR 0005)
    name: str


COMPANIES: tuple[CorpusCompany, ...] = (
    CorpusCompany("005930", "삼성전자"),
    CorpusCompany("000660", "SK하이닉스"),
    CorpusCompany("005380", "현대자동차"),
    CorpusCompany("373220", "LG에너지솔루션"),
    CorpusCompany("051910", "LG화학"),
    CorpusCompany("005490", "POSCO홀딩스"),
    CorpusCompany("035420", "NAVER"),
    CorpusCompany("035720", "카카오"),
    CorpusCompany("068270", "셀트리온"),
    CorpusCompany("105560", "KB금융"),
)

ANNUAL_REPORTS = 3  # the latest 사업보고서 per company
PERIOD_ORDER = {"Q1": 1, "H1": 2, "Q3": 3, "FY": 4}


def select_corpus_filings(filings: list[Filing], annual_reports: int = ANNUAL_REPORTS) -> list[Filing]:
    """One company's corpus: the latest annual reports plus the quarterly and half-year
    reports for any later year (ADR 0013's rolling rule).

    Chosen by the period a report covers, never by its filing date: a corrected report
    ([기재정정]) is re-filed months or years later and would otherwise look newest.
    Returns annual reports newest first, then the later quarterlies in period order.
    """
    seen: dict[tuple[int, str], Filing] = {}
    for f in filings:
        key = (f.fiscal_year, f.period)
        if key in seen:
            # last_reprt_at=Y should leave one final version per period; two means we'd index both.
            raise ValueError(
                f"Two filings for {f.fiscal_year} {f.period}: {seen[key].rcept_no}, {f.rcept_no}"
            )
        seen[key] = f

    annual = sorted((f for f in filings if f.period == "FY"), key=lambda f: f.fiscal_year, reverse=True)
    if not annual:
        raise LookupError("No 사업보고서 among the filings")
    latest_year = annual[0].fiscal_year
    later = sorted(
        (f for f in filings if f.period != "FY" and f.fiscal_year > latest_year),
        key=lambda f: (f.fiscal_year, PERIOD_ORDER[f.period]),
    )
    return annual[:annual_reports] + later
