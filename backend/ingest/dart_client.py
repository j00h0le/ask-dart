"""Small client for the DART OpenAPI (opendart.fss.or.kr).

Everything that can be downloaded once is cached under data/raw/, so repeated
runs don't spend any of the 20,000-calls-per-day limit.
"""

from __future__ import annotations

import json
import os
import re
import zipfile
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import httpx
from dotenv import load_dotenv
from lxml import etree

from backend.ingest.corpus import ANNUAL_REPORTS, event_window_start, select_corpus_filings

BASE_URL = "https://opendart.fss.or.kr/api"
REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = REPO_ROOT / "data" / "raw"

# DART status codes we explain in plain language (full list in the API docs).
STATUS_MESSAGES = {
    "010": "API key is not registered. Check DART_API_KEY in .env.",
    "011": "API key is not usable (expired or disabled).",
    "012": "This IP address is not allowed for the key.",
    "013": "No data found for this request.",
    "020": "Daily call limit (20,000) reached. Try again after midnight KST.",
    "100": "A request field is invalid.",
    "800": "DART is under maintenance.",
    "900": "Unknown DART error.",
}


class DartError(RuntimeError):
    def __init__(self, status: str, message: str = ""):
        self.status = status
        super().__init__(f"DART error {status}: {STATUS_MESSAGES.get(status, message)}")


class DartHttpError(RuntimeError):
    """A request to DART failed (HTTP status or connection). Its message never holds the
    URL: the API key travels in the query string, and failures are logged."""


@dataclass
class Company:
    corp_code: str  # DART's own 8-digit ID
    corp_name: str
    stock_code: str  # 6-digit KRX code; blank for unlisted companies


@dataclass
class Filing:
    """A regular report (fiscal_year and period set) or a 주요사항보고서 (event_type set), ADR 0019."""

    rcept_no: str  # DART receipt number, unique per filing
    report_name: str  # as DART names it, e.g. "사업보고서 (2024.12)" or "[기재정정]반기보고서 (2026.06)"
    filing_date: str  # YYYY-MM-DD, when it was submitted (a correction's date, for corrected reports)
    fiscal_year: int | None  # regular reports: the year the report covers (kept separate from filing date)
    corp_code: str
    corp_name: str
    report_type: str  # 사업보고서 | 반기보고서 | 분기보고서 | 주요사항보고서
    period: str | None  # regular reports: Q1 | H1 | Q3 | FY
    event_type: str | None = None  # 주요사항보고서: the event in the name, e.g. "자기주식취득결정"


# Regular reports (pblntf_ty A) and the period each may cover, by the month in the report name.
# These labels assume a December year-end, which every corpus company has (ADR 0013).
REPORT_PERIODS = {
    "사업보고서": {12: "FY"},
    "반기보고서": {6: "H1"},
    "분기보고서": {3: "Q1", 9: "Q3"},
}
PERIOD_RE = re.compile(r"\((\d{4})\.(\d{2})\)")

# reprt_code for the structured financials of each period's report.
REPRT_CODES = {"Q1": "11013", "H1": "11012", "Q3": "11014", "FY": "11011"}
# The report-fact endpoints ADR 0068 reads (task 6b.10d; detail pages in research/findings/dart-api.md).
DS002_ENDPOINTS = frozenset(
    {
        "empSttus",
        "hyslrSttus",
        "alotMatter",
        "stockTotqySttus",
        "tesstkAcqsDspsSttus",
        "accnutAdtorNmNdAdtOpinion",
    }
)
DS005_ENDPOINTS = frozenset(
    {"tsstkAqDecsn", "tsstkAqTrctrCnsDecsn", "piicDecsn", "tsstkDpDecsn", "tsstkAqTrctrCcDecsn", "cmpMgDecsn"}
)


_CORP_CODE = re.compile(r"[0-9A-Za-z_-]+")  # no path separators or dots in a cache file name


def _corp(corp_code: str) -> str:
    """A corp_code, checked before it becomes part of a cache path."""
    if not _CORP_CODE.fullmatch(corp_code):
        raise ValueError(f"not a DART corp_code: {corp_code!r}")
    return corp_code


def parse_filing(item: dict) -> Filing | None:
    """One `list.json` entry → Filing, or None if it isn't a 사업/반기/분기보고서.

    DART ignores `pblntf_detail_ty`, so the report type comes from the name (ADR 0005, 0013).
    A name prefix like "[기재정정]" marks a corrected report; it covers the same period.
    Raises ValueError when the period in the name doesn't fit the report type.
    """
    name = item["report_nm"].strip()
    report_type = next((t for t in REPORT_PERIODS if t in name), None)
    if report_type is None:
        return None
    m = PERIOD_RE.search(name)
    period = REPORT_PERIODS[report_type].get(int(m.group(2))) if m else None
    if period is None:
        raise ValueError(f"{name!r}: period doesn't fit a {report_type} with a December year-end")
    d = item["rcept_dt"]
    return Filing(
        rcept_no=item["rcept_no"],
        report_name=name,
        filing_date=f"{d[:4]}-{d[4:6]}-{d[6:]}",
        fiscal_year=int(m.group(1)),
        corp_code=item["corp_code"],
        corp_name=item["corp_name"],
        report_type=report_type,
        period=period,
    )


EVENT_REPORT = "주요사항보고서"
EVENT_NAME_RE = re.compile(r"주요사항보고서\s*\((.+)\)\s*$")
# "[기재정정]", "[첨부정정]" (and "[첨부추가]" on earlier versions) mark a re-filed version of the
# same event. Other prefixes, like "[연장결정]" (a buyback trust extended), are decisions of their own.
CORRECTION_PREFIX_RE = re.compile(r"^(\[(?:[^\]]*정정|첨부추가)\]\s*)+")


def event_label(report_name: str) -> str:
    """The report name without correction prefixes: "주요사항보고서(자기주식취득결정)"."""
    return CORRECTION_PREFIX_RE.sub("", report_name.strip())


def parse_event_filing(item: dict) -> Filing | None:
    """One type-B `list.json` entry → Filing with its event type, or None if it isn't a
    주요사항보고서 (ADR 0019: filtered by name in our code, as for regular reports)."""
    name = item["report_nm"].strip()
    m = EVENT_NAME_RE.search(name)
    if m is None:
        return None
    d = item["rcept_dt"]
    return Filing(
        rcept_no=item["rcept_no"],
        report_name=name,
        filing_date=f"{d[:4]}-{d[4:6]}-{d[6:]}",
        fiscal_year=None,
        corp_code=item["corp_code"],
        corp_name=item["corp_name"],
        report_type=EVENT_REPORT,
        period=None,
        event_type=m.group(1).strip(),
    )


def get_api_key() -> str:
    load_dotenv(REPO_ROOT / ".env")
    key = os.getenv("DART_API_KEY", "").strip()
    if not key:
        raise SystemExit(
            "DART_API_KEY is missing.\n"
            "1. Get a free key at https://opendart.fss.or.kr (인증키 신청)\n"
            "2. Copy .env.example to .env\n"
            "3. Paste the key after DART_API_KEY="
        )
    return key


class DartClient:
    def __init__(self, api_key: str | None = None, raw_dir: Path = RAW_DIR):
        self.api_key = api_key or get_api_key()
        self.raw_dir = raw_dir
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.http = httpx.Client(base_url=BASE_URL, timeout=60.0)
        self.calls_made = 0

    # ---- low-level ----------------------------------------------------
    def _get(self, path: str, **params) -> httpx.Response:
        self.calls_made += 1
        try:
            resp = self.http.get(path, params={"crtfc_key": self.api_key, **params})
            resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            # `from None`: httpx's own error names the full URL, key included.
            raise DartHttpError(f"DART {path} answered HTTP {exc.response.status_code}") from None
        except httpx.HTTPError as exc:
            raise DartHttpError(f"DART {path} request failed: {type(exc).__name__}") from None
        return resp

    def _download_zip(self, path: str, dest: Path, **params) -> Path:
        """Download a ZIP endpoint once; later calls reuse the file on disk."""
        if dest.exists():
            return dest
        resp = self._get(path, **params)
        if not resp.content.startswith(b"PK"):
            # On failure DART returns a small XML/JSON error instead of a ZIP.
            status = re.search(rb"<status>(\d+)</status>", resp.content) or re.search(
                rb'"status"\s*:\s*"(\d+)"', resp.content
            )
            raise DartError(status.group(1).decode() if status else "900", resp.text[:200])
        dest.write_bytes(resp.content)
        return dest

    # ---- company lookup ------------------------------------------------
    def find_company_by_stock_code(self, stock_code: str) -> Company:
        """Map a 6-digit stock code to DART's corp_code.

        We match on stock code, not name: unlisted companies can share a
        listed company's name.
        """
        zip_path = self._download_zip("/corpCode.xml", self.raw_dir / "corpCode.zip")
        with zipfile.ZipFile(zip_path) as zf:
            xml_bytes = zf.read(zf.namelist()[0])
        root = etree.fromstring(xml_bytes)
        for item in root.iter("list"):
            if (item.findtext("stock_code") or "").strip() == stock_code:
                return Company(
                    corp_code=item.findtext("corp_code").strip(),
                    corp_name=item.findtext("corp_name").strip(),
                    stock_code=stock_code,
                )
        raise LookupError(f"No listed company with stock code {stock_code}")

    # ---- filings -------------------------------------------------------
    def _final_filings(self, corp_code: str, since: date, pblntf_ty: str, parse) -> list[Filing]:
        """Every final filing of one disclosure type since `since`, kept if `parse` reads it.

        Docs: https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019001
        (`last_reprt_at=Y` keeps only the final version of a corrected report;
        at most 100 results per page). DART ignores `pblntf_detail_ty`, so we filter by name.
        """
        filings: list[Filing] = []
        page = 1
        while True:
            data = self._get(
                "/list.json",
                corp_code=corp_code,
                bgn_de=since.strftime("%Y%m%d"),
                end_de=date.today().strftime("%Y%m%d"),
                pblntf_ty=pblntf_ty,
                last_reprt_at="Y",
                page_no=page,
                page_count=100,
            ).json()
            if data.get("status") == "013":  # no filings in the window
                return filings
            if data.get("status") != "000":
                raise DartError(data.get("status", "900"), data.get("message", ""))
            filings += [f for f in (parse(x) for x in data["list"]) if f is not None]
            if page >= int(data.get("total_page", 1)):
                return filings
            page += 1

    def regular_reports(self, corp_code: str, since: date) -> list[Filing]:
        """Every final 사업/반기/분기보고서 one company filed since `since` (type A)."""
        return self._final_filings(corp_code, since, "A", parse_filing)

    def event_reports(self, corp_code: str, since: date) -> list[Filing]:
        """Every final 주요사항보고서 one company filed since `since` (type B, ADR 0019)."""
        return self._final_filings(corp_code, since, "B", parse_event_filing)

    def _annual_and_later(self, corp_code: str) -> list[Filing]:
        # The window reaches back far enough to hold ANNUAL_REPORTS annual reports, with a year of margin.
        since = date(date.today().year - ANNUAL_REPORTS - 1, 1, 1)
        return select_corpus_filings(self.regular_reports(corp_code, since))

    def corpus_filings(self, corp_code: str) -> list[Filing]:
        """One company's corpus filings: the latest annual reports, later quarterly and
        half-year reports (ADR 0013), then the 주요사항보고서 filed since 1 January of the
        oldest annual report's fiscal year (ADR 0019)."""
        regular = self._annual_and_later(corp_code)
        return regular + self.event_reports(corp_code, event_window_start(regular))

    def latest_annual_report(self, corp_code: str) -> Filing:
        """Most recent final 사업보고서 for one company (by fiscal year, not filing date)."""
        return self._annual_and_later(corp_code)[0]

    def financial_statements(
        self, corp_code: str, fiscal_year: int, period: str, fs_div: str, refresh: bool = False
    ) -> list[dict]:
        """Full financial statements of one report (`fs_div`: CFS consolidated, OFS separate).

        Docs: https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS003&apiId=2019020
        Amounts are strings in won ("" when blank). Cached per request, "no data" included;
        an error is raised and not cached. `refresh` asks DART again and replaces the cached
        answer (the cache is keyed by period, so a corrected report can find its original's).
        """
        reprt_code = REPRT_CODES[period]
        path = self.raw_dir / "financials" / f"{_corp(corp_code)}_{fiscal_year}_{reprt_code}_{fs_div}.json"
        return self._cached_list(
            path,
            "/fnlttSinglAcntAll.json",
            refresh=refresh,
            corp_code=corp_code,
            bsns_year=str(fiscal_year),
            reprt_code=reprt_code,
            fs_div=fs_div,
        )

    def report_items(
        self, endpoint: str, corp_code: str, fiscal_year: int, period: str, refresh: bool = False
    ) -> list[dict]:
        """One DS002 item (정기보고서 주요정보) of one regular report: DART's list rows, as given.

        Docs: https://opendart.fss.or.kr/guide/main.do?apiGrpCd=DS002 (each endpoint's detail page,
        read 2026-12-04; `research/findings/dart-api.md`). DART answers with its latest version of
        the report for that year and period; its `rcept_no` says which. Cached per request, "no
        data" included; an error is raised and not cached. `refresh` asks DART again and replaces the
        cached answer, for a correction filed after it was cached (task 6b.10d, ADR 0068, 0072).
        """
        if endpoint not in DS002_ENDPOINTS:
            raise ValueError(f"not a DS002 endpoint this project reads: {endpoint!r}")
        reprt_code = REPRT_CODES[period]
        path = (
            self.raw_dir / "report_facts" / endpoint / f"{_corp(corp_code)}_{fiscal_year}_{reprt_code}.json"
        )
        return self._cached_list(
            path,
            f"/{endpoint}.json",
            refresh=refresh,
            corp_code=corp_code,
            bsns_year=str(fiscal_year),
            reprt_code=reprt_code,
        )

    def event_items(self, endpoint: str, corp_code: str, begin: date, end: date) -> list[dict]:
        """One DS005 item (주요사항보고서 주요정보) for one company's filings first received in
        [begin, end]: DART's list rows, as given, each with its `rcept_no` and no base date.

        Docs: https://opendart.fss.or.kr/guide/main.do?apiGrpCd=DS005. Cached per company and range
        like `report_items` (task 6b.10d, ADR 0068).
        """
        if endpoint not in DS005_ENDPOINTS:
            raise ValueError(f"not a DS005 endpoint this project reads: {endpoint!r}")
        bgn, end_ = begin.strftime("%Y%m%d"), end.strftime("%Y%m%d")
        path = self.raw_dir / "report_facts" / endpoint / f"{_corp(corp_code)}_{bgn}_{end_}.json"
        return self._cached_list(path, f"/{endpoint}.json", corp_code=corp_code, bgn_de=bgn, end_de=end_)

    def _cached_list(self, path: Path, api: str, refresh: bool = False, **params) -> list[dict]:
        """DART's list for one request, cached on disk; "no data" (013) cached too, an error raised and
        not cached; `refresh` asks again and replaces the cached answer."""
        if path.exists() and not refresh:
            data = json.loads(path.read_text(encoding="utf-8"))
        else:
            data = self._get(api, **params).json()
            if data.get("status") not in ("000", "013"):
                raise DartError(data.get("status", "900"), data.get("message", ""))
            path.parent.mkdir(parents=True, exist_ok=True)
            partial = path.with_suffix(".part")  # a stop mid-write never leaves half a file in the cache
            partial.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            partial.replace(path)
        return data.get("list", [])

    def download_filing(self, rcept_no: str) -> Path:
        """The original document: a ZIP of XML files (cached)."""
        return self._download_zip("/document.xml", self.raw_dir / f"{rcept_no}.zip", rcept_no=rcept_no)

    def download_document(self, filing: Filing) -> tuple[Filing, Path]:
        """A filing's document ZIP, and the version it came from.

        A final version can have no document: DART answers 014 (no file) for some
        "[첨부정정]" filings, which only correct the attachments (task 2.8: 제주항공 FY2025;
        task 2.9: all 13 such 주요사항보고서).
        Then the newest earlier version of the same report that has a document is used,
        and returned in place of `filing`, so citations point at a real document.
        """
        try:
            return filing, self.download_filing(filing.rcept_no)
        except DartError as exc:
            if exc.status != "014":
                raise
            for earlier in self._earlier_versions(filing):
                try:
                    return earlier, self.download_filing(earlier.rcept_no)
                except DartError as again:
                    if again.status != "014":
                        raise
            raise

    def _earlier_versions(self, filing: Filing) -> list[Filing]:
        """Every earlier version of the same report, newest first (`last_reprt_at=N` lists them all)."""
        if filing.event_type is not None:
            return self._earlier_event_versions(filing)
        data = self._get(
            "/list.json",
            corp_code=filing.corp_code,
            bgn_de=f"{filing.fiscal_year}0101",
            end_de=filing.filing_date.replace("-", ""),
            pblntf_ty="A",
            last_reprt_at="N",
            page_count=100,
        ).json()
        if data.get("status") not in ("000", "013"):
            raise DartError(data.get("status", "900"), data.get("message", ""))
        same = (filing.report_type, filing.fiscal_year, filing.period)
        versions = [f for f in (parse_filing(x) for x in data.get("list", [])) if f is not None]
        earlier = [f for f in versions if f.rcept_no < filing.rcept_no]
        return sorted(
            (f for f in earlier if (f.report_type, f.fiscal_year, f.period) == same),
            key=lambda f: f.rcept_no,
            reverse=True,
        )

    def _earlier_event_versions(self, filing: Filing) -> list[Filing]:
        """Earlier versions of one event, newest first: same event type, filed within the year
        before, and marked 정 by DART (`rm`: a later correction exists). Events have no period
        to match, so the mark keeps out other events of the same type that were never corrected."""
        filed = date.fromisoformat(filing.filing_date)
        data = self._get(
            "/list.json",
            corp_code=filing.corp_code,
            bgn_de=(filed - timedelta(days=365)).strftime("%Y%m%d"),
            end_de=filed.strftime("%Y%m%d"),
            pblntf_ty="B",
            last_reprt_at="N",
            page_count=100,
        ).json()
        if data.get("status") not in ("000", "013"):
            raise DartError(data.get("status", "900"), data.get("message", ""))
        corrected = [
            x for x in data.get("list", []) if "정" in x.get("rm", "") and x["rcept_no"] < filing.rcept_no
        ]
        versions = [f for f in (parse_event_filing(x) for x in corrected) if f is not None]
        return sorted(
            (f for f in versions if f.event_type == filing.event_type), key=lambda f: f.rcept_no, reverse=True
        )


def pick_main_document(zip_path: Path, rcept_no: str) -> tuple[str, bytes, list[str]]:
    """Return (file name, bytes, all names) for the main report inside the ZIP.

    The ZIP usually holds the main report as `<rcept_no>.xml` and attachments
    (audit report etc.) as `<rcept_no>_<code>.xml`. Fall back to the largest
    XML file if the naming is different.
    """
    with zipfile.ZipFile(zip_path) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".xml")]
        exact = [n for n in names if Path(n).stem == rcept_no]
        chosen = exact[0] if exact else max(names, key=lambda n: zf.getinfo(n).file_size)
        return chosen, zf.read(chosen), names
