"""DART structured financials → `financials` rows, on trimmed recorded responses (no network)."""

import json
from pathlib import Path

import pytest

from backend.ingest import financials
from backend.ingest.dart_client import Filing

FIXTURES = Path(__file__).parent / "fixtures" / "financials"

FY2025 = Filing(
    "20260310002820", "사업보고서 (2025.12)", "2026-03-10", 2025, "00126380", "삼성전자", "사업보고서", "FY"
)
H1_2026 = Filing(
    "20260814003699", "반기보고서 (2026.06)", "2026-08-14", 2026, "00126380", "삼성전자", "반기보고서", "H1"
)


def _items(name: str) -> list[dict]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))["list"]


def _line(lines, statement, account_name):
    return next(x for x in lines if x.statement == statement and x.account_name == account_name)


def test_samsung_fy2025_revenue_matches_the_sanity_value():
    lines = financials.financial_lines(FY2025, "연결", _items("00126380_2025_11011_CFS.json"))
    revenue = _line(lines, "IS", "매출액")
    # The report text says 3,336,059억원 (II. 사업의 내용 › 4. 매출 및 수주상황); DART gives won.
    assert round(revenue.ytd_amount / 100_000_000) == 3_336_059
    assert revenue.three_month_amount is None  # an annual report has no quarter of its own
    assert revenue.account_id == "ifrs-full_Revenue"
    assert revenue.basis == "연결"
    assert revenue.currency == "KRW"


def test_half_year_income_statement_keeps_the_quarter_and_the_year_to_date_apart():
    lines = financials.financial_lines(H1_2026, "연결", _items("00126380_2026_11012_CFS.json"))
    revenue = _line(lines, "IS", "매출액")
    assert revenue.three_month_amount == 171_499_470_000_000  # Q2 alone
    assert revenue.ytd_amount == 305_372_914_000_000  # January to June
    assert revenue.balance is None


def test_balance_sheet_lines_are_balances_at_period_end():
    lines = financials.financial_lines(H1_2026, "연결", _items("00126380_2026_11012_CFS.json"))
    assets = _line(lines, "BS", "자산총계")
    assert assets.balance == 759_480_516_000_000
    assert (assets.three_month_amount, assets.ytd_amount) == (None, None)


def test_cash_flows_and_equity_changes_are_year_to_date():
    lines = financials.financial_lines(H1_2026, "연결", _items("00126380_2026_11012_CFS.json"))
    assert _line(lines, "CF", "영업활동현금흐름").ytd_amount == 145_355_192_000_000
    assert _line(lines, "CF", "비지배지분의 증감").ytd_amount == -19_728_000_000
    dividend = _line(lines, "SCE", "배당")
    assert dividend.ytd_amount == 6_206_800_000_000
    assert dividend.account_detail.endswith("이익잉여금")


def test_lines_keep_dart_order_and_the_filing_metadata():
    items = _items("00126380_2026_11012_CFS.json")
    lines = financials.financial_lines(H1_2026, "연결", items)
    assert [x.line_no for x in lines] == list(range(len(items)))
    assert {(x.rcept_no, x.corp_code, x.fiscal_year, x.period) for x in lines} == {
        ("20260814003699", "00126380", 2026, "H1")
    }


def test_placeholders_become_null():
    lines = financials.financial_lines(FY2025, "연결", _items("00126380_2025_11011_CFS.json"))
    no_standard_id = _line(lines, "BS", "단기차입금")
    assert no_standard_id.account_id is None  # DART: "-표준계정코드 미사용-"
    assert no_standard_id.account_detail is None  # DART: "-" outside the equity statement


def test_first_quarter_without_a_cumulative_figure_uses_the_quarter():
    q1 = Filing("1", "분기보고서 (2026.03)", "2026-05-15", 2026, "x", "x", "분기보고서", "Q1")
    item = {
        "sj_div": "IS",
        "account_id": "a",
        "account_nm": "매출액",
        "account_detail": "-",
        "thstrm_amount": "100",
        "thstrm_add_amount": "",
        "currency": "KRW",
    }
    (line,) = financials.financial_lines(q1, "연결", [item])
    assert (line.three_month_amount, line.ytd_amount) == (100, 100)


def test_an_unknown_statement_type_is_an_error():
    item = {"sj_div": "XX", "account_id": "a", "account_nm": "?", "thstrm_amount": "1", "currency": "KRW"}
    with pytest.raises(ValueError, match="XX"):
        financials.financial_lines(FY2025, "연결", [item])


class FakeClient:
    """Answers per fs_div; `fresh` holds what a refresh (cache skipped) answers instead."""

    def __init__(self, answers: dict[str, list[dict]], fresh: dict[str, list[dict]] | None = None):
        self.answers = answers
        self.fresh = fresh or {}
        self.asked: list[str] = []

    def financial_statements(self, corp_code, fiscal_year, period, fs_div, refresh=False):
        self.asked.append(fs_div + (" refresh" if refresh else ""))
        return (self.fresh if refresh else self.answers).get(fs_div, [])


OWN = FY2025.rcept_no
OLD = "20260301000001"  # an earlier version of the same report, still in the cache


def test_consolidated_statements_come_first():
    client = FakeClient({"CFS": [{"rcept_no": OWN, "x": 1}], "OFS": [{"rcept_no": OWN, "y": 2}]})
    assert financials.fetch_statements(client, FY2025) == ("연결", [{"rcept_no": OWN, "x": 1}])
    assert client.asked == ["CFS"]


def test_separate_statements_are_the_fallback():
    client = FakeClient({"OFS": [{"rcept_no": OWN, "y": 2}]})
    assert financials.fetch_statements(client, FY2025) == ("별도", [{"rcept_no": OWN, "y": 2}])


def test_statements_cached_for_another_receipt_are_fetched_again():
    # A correction re-files the report under a new receipt number; the cache still holds the old one.
    client = FakeClient({"CFS": [{"rcept_no": OLD, "x": 1}]}, fresh={"CFS": [{"rcept_no": OWN, "x": 2}]})
    assert financials.fetch_statements(client, FY2025) == ("연결", [{"rcept_no": OWN, "x": 2}])
    assert client.asked == ["CFS", "CFS refresh"]


def test_statements_still_for_another_receipt_after_a_refresh_are_an_error():
    client = FakeClient({"CFS": [{"rcept_no": OLD}]}, fresh={"CFS": [{"rcept_no": OLD}]})
    with pytest.raises(financials.FinancialsMismatch, match=OLD):
        financials.fetch_statements(client, FY2025)


def test_no_statements_at_all_is_an_empty_list():
    assert financials.fetch_statements(FakeClient({}), FY2025) == (None, [])
