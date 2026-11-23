"""Offline tests for DART client helpers (no network calls)."""

import json
import zipfile
from datetime import date
from pathlib import Path

import httpx
import pytest

from backend.ingest.dart_client import BASE_URL, DartClient, DartError, parse_filing, pick_main_document

RCEPT = "20260310002820"


def make_zip(path, files: dict[str, bytes]):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return path


def test_picks_the_file_named_after_the_receipt_number(tmp_path):
    zip_path = make_zip(
        tmp_path / "f.zip",
        {
            f"{RCEPT}_00760.xml": b"<audit report, bigger>" * 100,
            f"{RCEPT}.xml": b"<main report>",
        },
    )
    name, data, names = pick_main_document(zip_path, RCEPT)
    assert name == f"{RCEPT}.xml"
    assert data == b"<main report>"
    assert sorted(names) == sorted([f"{RCEPT}.xml", f"{RCEPT}_00760.xml"])


def test_falls_back_to_the_largest_xml(tmp_path):
    zip_path = make_zip(
        tmp_path / "f.zip",
        {"a.xml": b"small", "b.XML": b"much bigger file", "readme.txt": b"x" * 1000},
    )
    name, data, names = pick_main_document(zip_path, RCEPT)
    assert name == "b.XML"
    assert data == b"much bigger file"
    assert "readme.txt" not in names


def test_zip_without_xml_raises(tmp_path):
    zip_path = make_zip(tmp_path / "f.zip", {"readme.txt": b"x"})
    with pytest.raises(ValueError):
        pick_main_document(zip_path, RCEPT)


def item(report_nm: str, rcept_dt: str = "20261116") -> dict:
    return {
        "corp_code": "00126380",
        "corp_name": "삼성전자",
        "report_nm": report_nm,
        "rcept_no": "20261116001482",
        "rcept_dt": rcept_dt,
    }


@pytest.mark.parametrize(
    ("report_nm", "report_type", "fiscal_year", "period"),
    [
        ("사업보고서 (2025.12)", "사업보고서", 2025, "FY"),
        ("반기보고서 (2026.06)", "반기보고서", 2026, "H1"),
        ("분기보고서 (2026.03)", "분기보고서", 2026, "Q1"),
        ("분기보고서 (2026.09)", "분기보고서", 2026, "Q3"),
        ("[기재정정]사업보고서 (2024.12)", "사업보고서", 2024, "FY"),
    ],
)
def test_parse_filing_reads_type_year_and_period(report_nm, report_type, fiscal_year, period):
    filing = parse_filing(item(report_nm))
    assert (filing.report_type, filing.fiscal_year, filing.period) == (report_type, fiscal_year, period)
    assert filing.report_name == report_nm
    assert filing.filing_date == "2026-11-16"


@pytest.mark.parametrize("report_nm", ["등록법인결산서류 (2025.12)", "주요사항보고서(자기주식취득결정)"])
def test_parse_filing_skips_other_report_types(report_nm):
    assert parse_filing(item(report_nm)) is None


@pytest.mark.parametrize(
    "report_nm",
    [
        "사업보고서 (2025.03)",  # a March year-end: our period labels assume December
        "반기보고서 (2026.09)",
        "분기보고서 (2026.06)",
        "분기보고서 (2026.12)",
        "사업보고서",  # no period at all
    ],
)
def test_parse_filing_rejects_a_period_that_does_not_fit_a_december_year_end(report_nm):
    with pytest.raises(ValueError):
        parse_filing(item(report_nm))


# ---- list.json through a fake HTTP connection (httpx.MockTransport, no network) ----
# Docs: https://www.python-httpx.org/advanced/transports/#mock-transports

LISTS = Path(__file__).parent / "fixtures" / "list_json"


def client_answering(pages: list[dict], seen: list, raw_dir: Path) -> DartClient:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.url.params))
        return httpx.Response(200, json=pages[int(request.url.params["page_no"]) - 1])

    client = DartClient(api_key="test-key", raw_dir=raw_dir)
    client.http = httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(handler))
    return client


def test_corpus_filings_asks_for_final_regular_reports_and_selects_six(tmp_path):
    recorded = json.loads((LISTS / "005930.json").read_text(encoding="utf-8"))
    seen: list = []
    corpus = client_answering([recorded], seen, tmp_path).corpus_filings("00126380")
    assert [(f.fiscal_year, f.period) for f in corpus][:3] == [(2025, "FY"), (2024, "FY"), (2023, "FY")]
    assert len(corpus) == 6
    params = seen[0]
    assert (params["pblntf_ty"], params["last_reprt_at"], params["page_count"]) == ("A", "Y", "100")
    assert params["bgn_de"] == f"{date.today().year - 4}0101"  # 3 annual reports + a year of margin


def test_regular_reports_reads_every_page(tmp_path):
    recorded = json.loads((LISTS / "005930.json").read_text(encoding="utf-8"))
    first = {**recorded, "total_page": 2, "list": recorded["list"][:10]}
    second = {**recorded, "page_no": 2, "total_page": 2, "list": recorded["list"][10:]}
    seen: list = []
    filings = client_answering([first, second], seen, tmp_path).regular_reports("00126380", date(2023, 1, 1))
    assert len(filings) == 16
    assert [p["page_no"] for p in seen] == ["1", "2"]


def test_no_filings_in_the_window_is_an_empty_list(tmp_path):
    empty = {"status": "013", "message": "조회된 데이타가 없습니다."}
    assert client_answering([empty], [], tmp_path).regular_reports("00126380", date(2023, 1, 1)) == []


def test_dart_error_status_raises(tmp_path):
    with pytest.raises(DartError, match="020"):
        client_answering([{"status": "020", "message": "limit"}], [], tmp_path).regular_reports(
            "x", date(2023, 1, 1)
        )
