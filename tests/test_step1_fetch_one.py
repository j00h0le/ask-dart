"""The step 1 script end to end, with a fake DART client (no network)."""

import zipfile
from pathlib import Path

from backend.ingest import step1_fetch_one
from backend.ingest.dart_client import Company, Filing

FIXTURE = Path(__file__).parent / "fixtures" / "report_small.xml"
RCEPT = "20260310002820"


class FakeClient:
    calls_made = 0

    def __init__(self, zip_path: Path):
        self.zip_path = zip_path

    def find_company_by_stock_code(self, stock_code):
        return Company(corp_code="00126380", corp_name="테스트전자", stock_code=stock_code)

    def latest_annual_report(self, corp_code):
        return Filing(
            RCEPT, "사업보고서 (2025.12)", "2026-03-10", 2025, corp_code, "테스트전자", "사업보고서", "FY"
        )

    def download_filing(self, rcept_no):
        return self.zip_path


def test_writes_markdown_with_metadata_header(tmp_path, monkeypatch, capsys):
    zip_path = tmp_path / f"{RCEPT}.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(f"{RCEPT}.xml", FIXTURE.read_bytes())
        zf.writestr(f"{RCEPT}_00760.xml", b"<attachment/>")
    monkeypatch.setattr(step1_fetch_one, "DartClient", lambda: FakeClient(zip_path))
    monkeypatch.setattr(step1_fetch_one, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(step1_fetch_one, "PROCESSED_DIR", tmp_path / "processed")

    step1_fetch_one.main("005930")

    out = (tmp_path / "processed" / f"00126380_{RCEPT}.md").read_text(encoding="utf-8")
    assert out.startswith("<!-- company=테스트전자 corp_code=00126380 fiscal_year=2025 ")
    assert "### 4. 매출 및 수주상황" in out
    printed = capsys.readouterr().out
    assert f"skipped attachment: {RCEPT}_00760.xml" in printed
    assert "Sections     : 4   Tables: 2   Page breaks: 2" in printed
    assert "First table (preview):" in printed
