"""Offline tests for DART client helpers (no network calls)."""

import json
import traceback
import zipfile
from datetime import date
from pathlib import Path

import httpx
import pytest

from backend.ingest.dart_client import (
    BASE_URL,
    DartClient,
    DartError,
    DartHttpError,
    event_label,
    parse_event_filing,
    parse_filing,
    pick_main_document,
)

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


# ---- fnlttSinglAcntAll.json (full financial statements), cached per request ----


def client_serving(responses: dict[str, dict], seen: list, raw_dir: Path) -> DartClient:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.url.params))
        return httpx.Response(200, json=responses[request.url.params["fs_div"]])

    client = DartClient(api_key="test-key", raw_dir=raw_dir)
    client.http = httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(handler))
    return client


def test_financial_statements_asks_for_one_report_and_caches_it(tmp_path):
    rows = [{"sj_div": "IS", "account_nm": "매출액", "thstrm_amount": "100"}]
    seen: list = []
    client = client_serving({"CFS": {"status": "000", "list": rows}}, seen, tmp_path)

    first = client.financial_statements("00126380", 2025, "FY", "CFS")
    again = client.financial_statements("00126380", 2025, "FY", "CFS")

    assert first == again == rows
    assert len(seen) == 1
    params = seen[0]
    assert (params["corp_code"], params["bsns_year"], params["reprt_code"], params["fs_div"]) == (
        "00126380",
        "2025",
        "11011",
        "CFS",
    )
    assert (tmp_path / "financials" / "00126380_2025_11011_CFS.json").exists()


@pytest.mark.parametrize(("period", "reprt_code"), [("Q1", "11013"), ("H1", "11012"), ("Q3", "11014")])
def test_financial_statements_maps_each_period_to_its_report_code(tmp_path, period, reprt_code):
    seen: list = []
    client_serving({"OFS": {"status": "000", "list": []}}, seen, tmp_path).financial_statements(
        "x", 2026, period, "OFS"
    )
    assert seen[0]["reprt_code"] == reprt_code


def test_financial_statements_with_no_data_is_an_empty_list(tmp_path):
    empty = {"status": "013", "message": "조회된 데이타가 없습니다."}
    assert client_serving({"CFS": empty}, [], tmp_path).financial_statements("x", 2025, "FY", "CFS") == []


def test_financial_statements_refresh_skips_the_cache_and_replaces_it(tmp_path):
    seen: list = []
    client = client_serving({"CFS": {"status": "000", "list": [{"rcept_no": "new"}]}}, seen, tmp_path)
    cached = tmp_path / "financials" / "00126380_2025_11011_CFS.json"
    cached.parent.mkdir()
    cached.write_text(json.dumps({"status": "000", "list": [{"rcept_no": "old"}]}), encoding="utf-8")

    assert client.financial_statements("00126380", 2025, "FY", "CFS") == [{"rcept_no": "old"}]
    assert client.financial_statements("00126380", 2025, "FY", "CFS", refresh=True) == [{"rcept_no": "new"}]
    assert len(seen) == 1
    assert json.loads(cached.read_text(encoding="utf-8"))["list"] == [{"rcept_no": "new"}]


def test_financial_statements_error_raises_and_is_not_cached(tmp_path):
    client = client_serving({"CFS": {"status": "020", "message": "limit"}}, [], tmp_path)
    with pytest.raises(DartError, match="020"):
        client.financial_statements("x", 2025, "FY", "CFS")
    assert not (tmp_path / "financials").exists() or not any((tmp_path / "financials").iterdir())


# ---- a final version with no document falls back to an earlier version (task 2.8) ----
# 제주항공's FY2025 사업보고서: the final version is "[첨부정정]" (only the attachments were corrected)
# and document.xml answers 014 (no file); the original from 2026-03-18 has the report.

JEJU_FINAL = {
    "rcept_no": "20260515002339",
    "report_nm": "[첨부정정]사업보고서 (2025.12)",
    "rcept_dt": "20260515",
    "corp_code": "00439876",
    "corp_name": "제주항공",
}


def _version(rcept_no: str, report_nm: str) -> dict:
    return {**JEJU_FINAL, "rcept_no": rcept_no, "rcept_dt": rcept_no[:8], "report_nm": report_nm}


JEJU_VERSIONS = {
    "status": "000",
    "total_page": 1,
    "list": [
        _version("20260515002947", "분기보고서 (2026.03)"),
        JEJU_FINAL,
        _version("20260318001439", "사업보고서 (2025.12)"),
        _version("20250318001006", "사업보고서 (2024.12)"),
    ],
}
NO_FILE = b'<?xml version="1.0"?><result><status>014</status><message>no file</message></result>'


def client_with_documents(documents: dict[str, bytes], seen: list, raw_dir: Path) -> DartClient:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, dict(request.url.params)))
        if request.url.path.endswith("/list.json"):
            return httpx.Response(200, json=JEJU_VERSIONS)
        return httpx.Response(200, content=documents.get(request.url.params["rcept_no"], NO_FILE))

    client = DartClient(api_key="test-key", raw_dir=raw_dir)
    client.http = httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(handler))
    return client


def test_a_final_version_without_a_document_falls_back_to_the_newest_earlier_version(tmp_path):
    seen: list = []
    zip_bytes = make_zip(tmp_path / "src.zip", {"20260318001439.xml": b"<DOCUMENT/>"}).read_bytes()
    client = client_with_documents({"20260318001439": zip_bytes}, seen, tmp_path)

    filing, path = client.download_document(parse_filing(JEJU_FINAL))

    assert (filing.rcept_no, filing.report_name, filing.filing_date) == (
        "20260318001439",
        "사업보고서 (2025.12)",
        "2026-03-18",
    )
    assert (filing.fiscal_year, filing.period) == (2025, "FY")
    assert path == tmp_path / "20260318001439.zip"
    versions = next(params for p, params in seen if p.endswith("/list.json"))
    assert (versions["last_reprt_at"], versions["pblntf_ty"]) == ("N", "A")
    assert (versions["bgn_de"], versions["end_de"]) == ("20250101", "20260515")
    documents = [params["rcept_no"] for p, params in seen if p.endswith("/document.xml")]
    assert documents == ["20260515002339", "20260318001439"]  # the final isn't retried as "earlier"


def test_a_document_that_exists_is_used_as_is_with_no_extra_call(tmp_path):
    seen: list = []
    zip_bytes = make_zip(tmp_path / "src.zip", {"20260515002339.xml": b"<DOCUMENT/>"}).read_bytes()
    client = client_with_documents({"20260515002339": zip_bytes}, seen, tmp_path)
    final = parse_filing(JEJU_FINAL)

    assert client.download_document(final) == (final, tmp_path / "20260515002339.zip")
    assert len(seen) == 1


def test_no_earlier_version_with_a_document_raises_the_original_error(tmp_path):
    with pytest.raises(DartError, match="014"):
        client_with_documents({}, [], tmp_path).download_document(parse_filing(JEJU_FINAL))


# ---- 주요사항보고서: event filings, pblntf_ty B (task 2.9, ADR 0019) ----
# Recorded on 2026-11-24: list.json, pblntf_ty=B, last_reprt_at=Y, 2023-01-01 to 2026-11-24.

EVENTS = LISTS / "events"


@pytest.mark.parametrize(
    ("report_nm", "event_type"),
    [
        ("주요사항보고서(자기주식취득결정)", "자기주식취득결정"),
        ("[기재정정]주요사항보고서(자기주식처분결정)", "자기주식처분결정"),
        ("[첨부정정]주요사항보고서(주식교환ㆍ이전결정)", "주식교환ㆍ이전결정"),
        ("[연장결정]주요사항보고서(자기주식취득신탁계약체결결정)", "자기주식취득신탁계약체결결정"),
    ],
)
def test_parse_event_filing_reads_the_event_type_without_prefixes(report_nm, event_type):
    filing = parse_event_filing(item(report_nm, rcept_dt="20260821"))
    assert (filing.report_type, filing.event_type) == ("주요사항보고서", event_type)
    assert (filing.fiscal_year, filing.period) == (None, None)  # events have no fiscal period
    assert (filing.report_name, filing.filing_date) == (report_nm, "2026-08-21")


@pytest.mark.parametrize("report_nm", ["사업보고서 (2025.12)", "증권발행실적보고서", "주요사항보고서"])
def test_parse_event_filing_skips_other_names(report_nm):
    assert parse_event_filing(item(report_nm)) is None


@pytest.mark.parametrize(
    ("report_nm", "label"),
    [
        ("[기재정정]주요사항보고서(자기주식처분결정)", "주요사항보고서(자기주식처분결정)"),
        ("[첨부정정]주요사항보고서(회사합병결정)", "주요사항보고서(회사합병결정)"),
        # An extension is its own decision, not a correction: it stays in the label.
        (
            "[연장결정]주요사항보고서(자기주식취득신탁계약체결결정)",
            "[연장결정]주요사항보고서(자기주식취득신탁계약체결결정)",
        ),
    ],
)
def test_event_label_drops_only_correction_prefixes(report_nm, label):
    assert event_label(report_nm) == label


def test_event_reports_asks_for_final_type_b_filings_and_keeps_extensions(tmp_path):
    recorded = json.loads((EVENTS / "214150.json").read_text(encoding="utf-8"))
    seen: list = []
    events = client_answering([recorded], seen, tmp_path).event_reports("01258428", date(2023, 1, 1))
    assert len(events) == 8
    assert sum(e.report_name.startswith("[연장결정]") for e in events) == 3
    params = seen[0]
    assert (params["pblntf_ty"], params["last_reprt_at"], params["bgn_de"]) == ("B", "Y", "20230101")


def test_corpus_filings_adds_events_from_the_oldest_annual_reports_year(tmp_path):
    regular = json.loads((LISTS / "005930.json").read_text(encoding="utf-8"))
    events = json.loads((EVENTS / "005930.json").read_text(encoding="utf-8"))
    seen: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.url.params))
        return httpx.Response(200, json=regular if request.url.params["pblntf_ty"] == "A" else events)

    client = DartClient(api_key="test-key", raw_dir=tmp_path)
    client.http = httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(handler))

    corpus = client.corpus_filings("00126380")

    assert len(corpus) == 6 + 20
    assert [f.report_type for f in corpus[6:]] == ["주요사항보고서"] * 20
    assert seen[1]["bgn_de"] == "20230101"  # the oldest of the three annual reports is FY2023


# 하이브's merger decision: the final version is "[첨부정정]" and has no document (014);
# the original of 2025-03-31 is marked 정 (corrected later) and has one.
HYBE_VERSIONS = json.loads((EVENTS / "352820_versions.json").read_text(encoding="utf-8"))
HYBE_FINAL = next(x for x in HYBE_VERSIONS["list"] if x["rcept_no"] == "20250401001806")


def client_with_event_documents(documents: dict[str, bytes], seen: list, raw_dir: Path) -> DartClient:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, dict(request.url.params)))
        if request.url.path.endswith("/list.json"):
            return httpx.Response(200, json=HYBE_VERSIONS)
        return httpx.Response(200, content=documents.get(request.url.params["rcept_no"], NO_FILE))

    client = DartClient(api_key="test-key", raw_dir=raw_dir)
    client.http = httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(handler))
    return client


def test_an_event_without_a_document_falls_back_to_its_corrected_original(tmp_path):
    seen: list = []
    zip_bytes = make_zip(tmp_path / "src.zip", {"20250331004215.xml": b"<DOCUMENT/>"}).read_bytes()
    client = client_with_event_documents({"20250331004215": zip_bytes}, seen, tmp_path)

    filing, path = client.download_document(parse_event_filing(HYBE_FINAL))

    assert (filing.rcept_no, filing.event_type, filing.filing_date) == (
        "20250331004215",
        "회사합병결정",
        "2025-03-31",
    )
    assert path == tmp_path / "20250331004215.zip"
    versions = next(params for p, params in seen if p.endswith("/list.json"))
    assert (versions["last_reprt_at"], versions["pblntf_ty"]) == ("N", "B")
    assert (versions["bgn_de"], versions["end_de"]) == ("20240401", "20250401")


def test_an_event_fallback_ignores_versions_never_marked_corrected(tmp_path):
    # Same event type, earlier, with a document, but not marked 정:
    # a different merger, not this one's original.
    unmarked = {**HYBE_VERSIONS, "list": [{**x, "rm": ""} for x in HYBE_VERSIONS["list"]]}
    zip_bytes = make_zip(tmp_path / "src.zip", {"20250331004215.xml": b"<DOCUMENT/>"}).read_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/list.json"):
            return httpx.Response(200, json=unmarked)
        docs = {"20250331004215": zip_bytes}
        return httpx.Response(200, content=docs.get(request.url.params["rcept_no"], NO_FILE))

    client = DartClient(api_key="test-key", raw_dir=tmp_path)
    client.http = httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(handler))
    with pytest.raises(DartError, match="014"):
        client.download_document(parse_event_filing(HYBE_FINAL))


# ---- the API key never reaches an error message (checkpoint 2 review) ----
# The key travels in the query string, and httpx puts the full URL in its errors; the ingest
# command logs error messages and tracebacks.


def client_failing_with(handler, raw_dir: Path) -> DartClient:
    client = DartClient(api_key="SECRET-KEY-123", raw_dir=raw_dir)
    client.http = httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(handler))
    return client


def _everything_logged(exc: BaseException) -> str:
    return str(exc) + "".join(traceback.format_exception(exc))


def test_an_http_error_status_hides_the_api_key(tmp_path):
    client = client_failing_with(lambda request: httpx.Response(500, request=request), tmp_path)

    with pytest.raises(DartHttpError) as caught:
        client.regular_reports("00126380", date(2025, 1, 1))

    assert "500" in str(caught.value)
    assert "SECRET-KEY-123" not in _everything_logged(caught.value)


def test_a_connection_error_hides_the_api_key(tmp_path):

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

    with pytest.raises(DartHttpError) as caught:
        client_failing_with(refuse, tmp_path).regular_reports("00126380", date(2025, 1, 1))

    assert "ConnectError" in str(caught.value)
    assert "SECRET-KEY-123" not in _everything_logged(caught.value)


# ---- company lookup by stock code, never by name (ADR 0005) ----

CORP_CODES = """<?xml version="1.0" encoding="UTF-8"?>
<result>
  <list><corp_code>00999999</corp_code><corp_name>삼성전자</corp_name><stock_code> </stock_code></list>
  <list><corp_code>00126380</corp_code><corp_name>삼성전자</corp_name><stock_code>005930</stock_code></list>
</result>""".encode()


def test_a_company_is_found_by_stock_code_not_by_a_shared_name(tmp_path):
    make_zip(tmp_path / "corpCode.zip", {"CORPCODE.xml": CORP_CODES})  # cached: no call made
    client = DartClient(api_key="test-key", raw_dir=tmp_path)

    company = client.find_company_by_stock_code("005930")

    assert (company.corp_code, company.corp_name, company.stock_code) == ("00126380", "삼성전자", "005930")
    assert client.calls_made == 0


def test_an_unknown_stock_code_is_a_lookup_error(tmp_path):
    make_zip(tmp_path / "corpCode.zip", {"CORPCODE.xml": CORP_CODES})
    with pytest.raises(LookupError, match="000000"):
        DartClient(api_key="test-key", raw_dir=tmp_path).find_company_by_stock_code("000000")


# ---- DS002 / DS005 report facts (task 6b.10d, ADR 0068), cached per request ----


def client_by_path(responses: dict[str, dict], seen: list, raw_dir: Path) -> DartClient:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, dict(request.url.params)))
        return httpx.Response(200, json=responses[request.url.path.rsplit("/", 1)[-1]])

    client = DartClient(api_key="test-key", raw_dir=raw_dir)
    client.http = httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(handler))
    return client


def test_report_items_asks_for_one_regular_report_and_caches_it(tmp_path):
    rows = [{"rcept_no": "20260310000001", "fo_bbm": "DX", "sexdstn": "남", "sm": "1,000"}]
    seen: list = []
    client = client_by_path({"empSttus.json": {"status": "000", "list": rows}}, seen, tmp_path)

    first = client.report_items("empSttus", "00126380", 2025, "FY")
    again = client.report_items("empSttus", "00126380", 2025, "FY")

    assert first == again == rows
    assert len(seen) == 1
    path, params = seen[0]
    assert path.endswith("/empSttus.json")
    assert {k: params[k] for k in ("corp_code", "bsns_year", "reprt_code")} == {
        "corp_code": "00126380",
        "bsns_year": "2025",
        "reprt_code": "11011",
    }


def test_report_items_caches_no_data_and_raises_on_errors(tmp_path):
    seen: list = []
    client = client_by_path({"alotMatter.json": {"status": "013", "message": "none"}}, seen, tmp_path)
    assert client.report_items("alotMatter", "x", 2026, "Q1") == []
    assert client.report_items("alotMatter", "x", 2026, "Q1") == []
    assert len(seen) == 1

    bad = client_by_path({"alotMatter.json": {"status": "020", "message": "limit"}}, [], tmp_path / "b")
    with pytest.raises(DartError, match="020"):
        bad.report_items("alotMatter", "x", 2026, "Q1")
    assert not list((tmp_path / "b").rglob("*.json"))


def test_report_items_refuses_an_endpoint_outside_the_list(tmp_path):
    with pytest.raises(ValueError):
        client_by_path({}, [], tmp_path).report_items("../document", "x", 2025, "FY")


def test_event_items_asks_for_a_date_range_and_caches_it(tmp_path):
    rows = [{"rcept_no": "20260105000001", "aq_pp": "주주가치 제고"}]
    seen: list = []
    client = client_by_path({"tsstkAqDecsn.json": {"status": "000", "list": rows}}, seen, tmp_path)

    first = client.event_items("tsstkAqDecsn", "00126380", date(2024, 1, 1), date(2026, 11, 30))
    again = client.event_items("tsstkAqDecsn", "00126380", date(2024, 1, 1), date(2026, 11, 30))

    assert first == again == rows
    assert len(seen) == 1
    assert {k: seen[0][1][k] for k in ("bgn_de", "end_de")} == {"bgn_de": "20240101", "end_de": "20261130"}


def test_report_items_refresh_asks_again_and_replaces_the_cache(tmp_path):
    answers = iter(
        [{"status": "000", "list": [{"rcept_no": "old"}]}, {"status": "000", "list": [{"rcept_no": "new"}]}]
    )
    seen: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, json=next(answers))

    client = DartClient(api_key="test-key", raw_dir=tmp_path)
    client.http = httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(handler))

    assert client.report_items("empSttus", "00126380", 2025, "FY") == [{"rcept_no": "old"}]
    assert client.report_items("empSttus", "00126380", 2025, "FY", refresh=True) == [{"rcept_no": "new"}]
    assert client.report_items("empSttus", "00126380", 2025, "FY") == [{"rcept_no": "new"}]
    assert len(seen) == 2


def test_a_path_like_corp_code_never_reaches_the_cache(tmp_path):
    client = client_by_path({}, [], tmp_path)
    with pytest.raises(ValueError):
        client.report_items("empSttus", "../x", 2025, "FY")
    with pytest.raises(ValueError):
        client.event_items("piicDecsn", "a/b", date(2025, 1, 1), date(2025, 2, 1))


def test_a_cached_answer_is_written_whole(tmp_path):
    client = client_by_path({"empSttus.json": {"status": "000", "list": [{"rcept_no": "1"}]}}, [], tmp_path)

    client.report_items("empSttus", "00126380", 2025, "FY")

    assert not list(tmp_path.rglob("*.part"))
    assert len(list(tmp_path.rglob("*.json"))) == 1
