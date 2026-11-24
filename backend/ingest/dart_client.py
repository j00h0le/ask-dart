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
from datetime import date
from pathlib import Path

import httpx
from dotenv import load_dotenv
from lxml import etree

from backend.ingest.corpus import ANNUAL_REPORTS, select_corpus_filings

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


@dataclass
class Company:
    corp_code: str  # DART's own 8-digit ID
    corp_name: str
    stock_code: str  # 6-digit KRX code; blank for unlisted companies


@dataclass
class Filing:
    rcept_no: str  # DART receipt number, unique per filing
    report_name: str  # as DART names it, e.g. "사업보고서 (2024.12)" or "[기재정정]반기보고서 (2026.06)"
    filing_date: str  # YYYY-MM-DD, when it was submitted (a correction's date, for corrected reports)
    fiscal_year: int  # the year the report covers (kept separate from filing date)
    corp_code: str
    corp_name: str
    report_type: str  # 사업보고서 | 반기보고서 | 분기보고서
    period: str  # Q1 | H1 | Q3 | FY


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
        resp = self.http.get(path, params={"crtfc_key": self.api_key, **params})
        resp.raise_for_status()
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
    def regular_reports(self, corp_code: str, since: date) -> list[Filing]:
        """Every final 사업/반기/분기보고서 one company filed since `since`.

        Docs: https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019001
        (`last_reprt_at=Y` keeps only the final version of a corrected report;
        at most 100 results per page).
        """
        filings: list[Filing] = []
        page = 1
        while True:
            data = self._get(
                "/list.json",
                corp_code=corp_code,
                bgn_de=since.strftime("%Y%m%d"),
                end_de=date.today().strftime("%Y%m%d"),
                pblntf_ty="A",  # regular reports; DART ignores pblntf_detail_ty, so we filter by name
                last_reprt_at="Y",
                page_no=page,
                page_count=100,
            ).json()
            if data.get("status") == "013":  # no filings in the window
                return filings
            if data.get("status") != "000":
                raise DartError(data.get("status", "900"), data.get("message", ""))
            filings += [f for f in (parse_filing(x) for x in data["list"]) if f is not None]
            if page >= int(data.get("total_page", 1)):
                return filings
            page += 1

    def corpus_filings(self, corp_code: str) -> list[Filing]:
        """One company's corpus filings (ADR 0013): the latest annual reports plus later
        quarterly and half-year reports. The window reaches back far enough to hold
        ANNUAL_REPORTS annual reports, with a year of margin."""
        since = date(date.today().year - ANNUAL_REPORTS - 1, 1, 1)
        return select_corpus_filings(self.regular_reports(corp_code, since))

    def latest_annual_report(self, corp_code: str) -> Filing:
        """Most recent final 사업보고서 for one company (by fiscal year, not filing date)."""
        return self.corpus_filings(corp_code)[0]

    def financial_statements(self, corp_code: str, fiscal_year: int, period: str, fs_div: str) -> list[dict]:
        """Full financial statements of one report (`fs_div`: CFS consolidated, OFS separate).

        Docs: https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS003&apiId=2019020
        Amounts are strings in won ("" when blank). Cached per request, "no data" included;
        an error is raised and not cached.
        """
        reprt_code = REPRT_CODES[period]
        path = self.raw_dir / "financials" / f"{corp_code}_{fiscal_year}_{reprt_code}_{fs_div}.json"
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
        else:
            data = self._get(
                "/fnlttSinglAcntAll.json",
                corp_code=corp_code,
                bsns_year=str(fiscal_year),
                reprt_code=reprt_code,
                fs_div=fs_div,
            ).json()
            if data.get("status") not in ("000", "013"):
                raise DartError(data.get("status", "900"), data.get("message", ""))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return data.get("list", [])

    def download_filing(self, rcept_no: str) -> Path:
        """The original document: a ZIP of XML files (cached)."""
        return self._download_zip("/document.xml", self.raw_dir / f"{rcept_no}.zip", rcept_no=rcept_no)

    def download_document(self, filing: Filing) -> tuple[Filing, Path]:
        """A filing's document ZIP, and the version it came from.

        A final version can have no document: DART answers 014 (no file) for some
        "[첨부정정]" filings, which only correct the attachments (task 2.8: 제주항공 FY2025).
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
