"""Spike: does DART serve XBRL for our regular filings, and does it include the notes?

Not part of the app. Run against the local stack (it reads the stored filings):

    uv run python -m research.spikes.xbrl_coverage

For every regular filing (사업·반기·분기보고서; event reports have no XBRL) it calls OpenDART's
`fnlttXbrl.xml` once, caches the ZIP in data/raw/xbrl/<rcept_no>.zip (git-ignored; never
re-downloaded), and records: whether a ZIP came back, its size, the number of numeric facts, and the
number of presentation sections. Statement-only files have 8 sections; files with notes have 50-90.
More than 12 counts as "with notes" (banks use different section codes, so sections are counted
rather than matched by code). Results go to xbrl_coverage_results.tsv beside this file.

Docs checked 2026-11-26: https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS003&apiId=2019019
  (GET /api/fnlttXbrl.xml, crtfc_key + rcept_no + reprt_code; 사업 11011, 반기 11012, 1분기 11013,
  3분기 11014; a ZIP on success, a status message otherwise)
"""

from __future__ import annotations

import time
import zipfile
from pathlib import Path

import httpx
from lxml import etree

from backend.ingest import store
from backend.ingest.dart_client import REPO_ROOT, get_api_key

URL = "https://opendart.fss.or.kr/api/fnlttXbrl.xml"
REPORT_CODES = {"FY": "11011", "H1": "11012", "Q1": "11013", "Q3": "11014"}
CACHE = REPO_ROOT / "data" / "raw" / "xbrl"
RESULTS = Path(__file__).with_name("xbrl_coverage_results.tsv")
NOTES_MIN_SECTIONS = 13
PARSER = etree.XMLParser(huge_tree=True, resolve_entities=False, no_network=True)
PRESENTATION = "{http://www.xbrl.org/2003/linkbase}presentationLink"
ROLE = "{http://www.w3.org/1999/xlink}role"


def fetch(rcept_no: str, period: str, key: str) -> Path | str:
    """The cached ZIP, downloading it once; or DART's message when it sends no ZIP."""
    path = CACHE / f"{rcept_no}.zip"
    if path.exists():
        return path
    response = httpx.get(
        URL, params={"crtfc_key": key, "rcept_no": rcept_no, "reprt_code": REPORT_CODES[period]}, timeout=90
    )
    if not response.content.startswith(b"PK"):
        return response.text[:150].strip()
    path.write_bytes(response.content)
    time.sleep(0.3)  # polite pace
    return path


def summarise(path: Path) -> tuple[int, int]:
    """(numeric facts, presentation sections) in one XBRL ZIP."""
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        instance = z.read(next(n for n in names if n.endswith(".xbrl")))
        presentation = etree.fromstring(z.read(next(n for n in names if n.endswith("_pre.xml"))), PARSER)
    sections = len({link.get(ROLE) for link in presentation.iter(PRESENTATION)})
    return instance.count(b"unitRef="), sections


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    key = get_api_key()
    with store.connect() as conn:
        filings = conn.execute(
            "select company, rcept_no, fiscal_year, period from public.filings"
            " where period is not null order by company, fiscal_year, period"
        ).fetchall()
    lines = ["company\trcept_no\tperiod\tstatus\tmb\tnumeric_facts\tsections\twith_notes"]
    for company, rcept_no, year, period in filings:
        got = fetch(rcept_no, period, key)
        if isinstance(got, str):
            lines.append(f"{company}\t{rcept_no}\t{year}{period}\tno_zip: {got}\t\t\t\t")
            continue
        facts, sections = summarise(got)
        mb = got.stat().st_size / 1e6
        with_notes = sections >= NOTES_MIN_SECTIONS
        lines.append(
            f"{company}\t{rcept_no}\t{year}{period}\tok\t{mb:.1f}\t{facts}\t{sections}\t{with_notes}"
        )
    RESULTS.write_text("\n".join(lines) + "\n", encoding="utf-8")
    rows = [line.split("\t") for line in lines[1:]]
    served = sum(r[3] == "ok" for r in rows)
    notes = sum(r[7] == "True" for r in rows)
    print(f"{len(rows)} filings: XBRL served {served}, with notes {notes}, statements only {served - notes}")


if __name__ == "__main__":
    main()
