"""Small client for the DART OpenAPI (opendart.fss.or.kr).

Everything that can be downloaded once is cached under data/raw/, so repeated
runs don't spend any of the 20,000-calls-per-day limit.
"""

from __future__ import annotations

import os
import re
import zipfile
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import httpx
from dotenv import load_dotenv
from lxml import etree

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
    report_name: str  # e.g. "사업보고서 (2024.12)"
    filing_date: str  # YYYY-MM-DD, when it was submitted
    fiscal_year: int | None  # the year the report covers (kept separate from filing date)
    corp_code: str
    corp_name: str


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
    def latest_annual_report(self, corp_code: str, years_back: int = 3) -> Filing:
        """Most recent final (post-correction) 사업보고서 for one company."""
        today = date.today()
        data = self._get(
            "/list.json",
            corp_code=corp_code,
            bgn_de=(today - timedelta(days=365 * years_back)).strftime("%Y%m%d"),
            end_de=today.strftime("%Y%m%d"),
            pblntf_ty="A",  # periodic reports
            pblntf_detail_ty="A001",  # 사업보고서 (annual report)
            last_reprt_at="Y",  # only the final version if it was corrected
            page_count=100,
        ).json()
        if data.get("status") != "000":
            raise DartError(data.get("status", "900"), data.get("message", ""))
        # DART ignores pblntf_detail_ty here and also returns 분기/반기보고서
        # (quarterly/half-year), so keep only annual reports ourselves.
        items = [x for x in data["list"] if "사업보고서" in x["report_nm"]]
        if not items:
            raise LookupError(f"No 사업보고서 for corp_code {corp_code} in the last {years_back} years")
        items.sort(key=lambda x: x["rcept_dt"], reverse=True)
        top = items[0]
        m = re.search(r"\((\d{4})\.\d{2}\)", top["report_nm"])
        d = top["rcept_dt"]
        return Filing(
            rcept_no=top["rcept_no"],
            report_name=top["report_nm"].strip(),
            filing_date=f"{d[:4]}-{d[4:6]}-{d[6:]}",
            fiscal_year=int(m.group(1)) if m else None,
            corp_code=top["corp_code"],
            corp_name=top["corp_name"],
        )

    def download_filing(self, rcept_no: str) -> Path:
        """The original document: a ZIP of XML files (cached)."""
        return self._download_zip("/document.xml", self.raw_dir / f"{rcept_no}.zip", rcept_no=rcept_no)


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
