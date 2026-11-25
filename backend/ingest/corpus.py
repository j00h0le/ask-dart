"""The corpus: which companies and which of their filings we index (ADR 0012, 0013, 0018).

Change the company list here; nothing else needs editing.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from backend.ingest.dart_client import Filing


@dataclass(frozen=True)
class CorpusCompany:
    stock_code: str  # 6-digit KRX code; DART lookups go by this, never by name (ADR 0005)
    name: str


COMPANIES: tuple[CorpusCompany, ...] = (
    # 10 large companies (ADR 0012)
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
    # 20 mid-caps (ADR 0018, task 2.8): peers of the 10 above...
    CorpusCompany("042700", "한미반도체"),
    CorpusCompany("011210", "현대위아"),
    CorpusCompany("247540", "에코프로비엠"),
    CorpusCompany("004000", "롯데정밀화학"),
    CorpusCompany("001430", "세아베스틸지주"),
    CorpusCompany("036570", "NC"),  # DART's name; formerly 엔씨소프트
    CorpusCompany("145020", "휴젤"),
    CorpusCompany("175330", "JB금융지주"),
    # ...and industries the 10 don't cover
    CorpusCompany("020000", "한섬"),
    CorpusCompany("003230", "삼양식품"),
    CorpusCompany("278470", "에이피알"),
    CorpusCompany("079160", "CJ CGV"),
    CorpusCompany("035900", "JYP Ent."),
    CorpusCompany("352820", "하이브"),
    CorpusCompany("089590", "제주항공"),
    CorpusCompany("375500", "DL이앤씨"),
    CorpusCompany("069960", "현대백화점"),
    CorpusCompany("079550", "LIG디펜스앤에어로스페이스"),  # formerly LIG넥스원
    CorpusCompany("214150", "클래시스"),
    CorpusCompany("141080", "리가켐바이오"),
)

# The eval's frozen corpus (SPEC §12.1, task 3.3). Ingest never prunes a filing listed there, so
# the eval keeps its filings after they roll out of the live corpus.
EVAL_SNAPSHOT = Path(__file__).resolve().parents[2] / "evals" / "corpus_snapshot.json"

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


def event_window_start(regular: list[Filing]) -> date:
    """1 January of the oldest annual report's fiscal year: 주요사항보고서 filed from then on
    are in the corpus, so the window rolls forward with the annual reports (ADR 0019)."""
    years = [f.fiscal_year for f in regular if f.period == "FY"]
    if not years:
        raise LookupError("No 사업보고서 among the filings")
    return date(min(years), 1, 1)


def snapshot_receipts(path: Path = EVAL_SNAPSHOT) -> frozenset[str]:
    """Receipt numbers in the eval's corpus snapshot; empty when there is no snapshot file."""
    if not path.exists():
        return frozenset()
    return frozenset(f["rcept_no"] for f in json.loads(path.read_text(encoding="utf-8"))["filings"])
