"""Step 1 test script: fetch one company's latest 사업보고서 and turn it into
readable markdown sections.

Run:
    uv run python -m backend.ingest.step1_fetch_one            # Samsung Electronics
    uv run python -m backend.ingest.step1_fetch_one 000660     # any 6-digit stock code

Output:
    data/raw/corpCode.zip, data/raw/<rcept_no>.zip   (cached downloads)
    data/processed/<corp_code>_<rcept_no>.md         (readable report)
"""

from __future__ import annotations

import sys

from backend.ingest.dart_client import REPO_ROOT, DartClient, pick_main_document
from backend.ingest.dart_xml import parse_report

PROCESSED_DIR = REPO_ROOT / "data" / "processed"


def main(stock_code: str = "005930") -> None:
    client = DartClient()

    company = client.find_company_by_stock_code(stock_code)
    print(f"Company      : {company.corp_name} (stock {company.stock_code}, corp_code {company.corp_code})")

    filing = client.latest_annual_report(company.corp_code)
    print(f"Report       : {filing.report_name}  [rcept_no {filing.rcept_no}]")
    print(f"Fiscal year  : {filing.fiscal_year}")
    print(f"Filing date  : {filing.filing_date}")

    zip_path = client.download_filing(filing.rcept_no)
    name, xml_bytes, all_names = pick_main_document(zip_path, filing.rcept_no)
    print(f"ZIP files    : {len(all_names)} -> main report: {name}")
    for other in all_names:
        if other != name:
            print(f"               (skipped attachment: {other})")

    report = parse_report(xml_bytes)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    out_path = PROCESSED_DIR / f"{company.corp_code}_{filing.rcept_no}.md"
    header = (
        f"<!-- company={company.corp_name} corp_code={company.corp_code} "
        f"fiscal_year={filing.fiscal_year} filing_date={filing.filing_date} "
        f"report={filing.report_name} rcept_no={filing.rcept_no} -->\n\n"
    )
    out_path.write_text(header + report.markdown, encoding="utf-8")

    print(
        f"\nSections     : {len(report.sections)}   Tables: {report.table_count}   "
        f"Page breaks: {report.page_breaks}"
    )
    for s in report.sections:
        if s.level <= 2:
            indent = "  " * (s.level - 1)
            print(f"  {indent}{s.title}  ({s.chars:,} chars, {s.tables} tables)")

    first_table = next((b for b in report.markdown.split("\n\n") if b.startswith("| ")), None)
    if first_table:
        print("\nFirst table (preview):")
        print("\n".join(first_table.splitlines()[:6]))

    print(f"\nSaved        : {out_path.relative_to(REPO_ROOT)}")
    print(f"DART calls   : {client.calls_made} this run (cached files cost 0)")


if __name__ == "__main__":
    main(*sys.argv[1:2])
