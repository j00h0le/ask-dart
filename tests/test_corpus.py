"""Which filings make up the corpus (ADR 0012, 0013), decided on recorded DART list.json responses."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from backend.ingest.corpus import COMPANIES, select_corpus_filings
from backend.ingest.dart_client import parse_filing

LISTS = Path(__file__).parent / "fixtures" / "list_json"


def recorded(stock_code: str):
    items = json.loads((LISTS / f"{stock_code}.json").read_text(encoding="utf-8"))["list"]
    return [f for f in (parse_filing(x) for x in items) if f is not None]


def periods(filings):
    return [(f.fiscal_year, f.period) for f in filings]


def test_corpus_lists_thirty_companies_by_stock_code():
    # 10 large companies (ADR 0012) + 20 mid-caps (ADR 0018, task 2.8)
    assert len(COMPANIES) == 30
    assert len({c.stock_code for c in COMPANIES}) == 30
    assert len({c.name for c in COMPANIES}) == 30
    assert all(len(c.stock_code) == 6 and c.stock_code.isdigit() for c in COMPANIES)
    pairs = [(c.stock_code, c.name) for c in COMPANIES]
    assert ("005930", "삼성전자") in pairs
    assert ("141080", "리가켐바이오") in pairs  # a KOSDAQ mid-cap


def test_samsung_three_annual_reports_plus_this_years_quarterlies():
    corpus = select_corpus_filings(recorded("005930"))
    assert periods(corpus) == [
        (2025, "FY"),
        (2024, "FY"),
        (2023, "FY"),
        (2026, "Q1"),
        (2026, "H1"),
        (2026, "Q3"),
    ]
    assert {f.rcept_no for f in corpus} >= {"20260310002820", "20261116001482"}  # the two cached ZIPs


def test_old_corrections_filed_later_do_not_displace_newer_years():
    # 현대자동차 re-filed FY2021 and FY2022 corrections on 2024-03-14, a day after its FY2023 report.
    corpus = select_corpus_filings(recorded("005380"))
    assert [p for p in periods(corpus) if p[1] == "FY"] == [(2025, "FY"), (2024, "FY"), (2023, "FY")]


def test_a_corrected_annual_report_filed_after_q1_keeps_q1():
    # KB금융 corrected its FY2025 report on 2026-06-19, after filing 2026 Q1 on 2026-05-15.
    corpus = select_corpus_filings(recorded("105560"))
    assert periods(corpus) == [
        (2025, "FY"),
        (2024, "FY"),
        (2023, "FY"),
        (2026, "Q1"),
        (2026, "H1"),
        (2026, "Q3"),
    ]


def test_corrected_reports_are_kept_with_their_period_not_their_correction_date():
    corpus = select_corpus_filings(recorded("035720"))  # 카카오: many [기재정정] reports
    h1 = next(f for f in corpus if (f.fiscal_year, f.period) == (2026, "H1"))
    assert h1.report_name == "[기재정정]반기보고서 (2026.06)"
    assert h1.report_type == "반기보고서"
    assert h1.filing_date == "2026-08-19"
    assert len(corpus) == 6


def test_rolling_rule_a_new_annual_report_drops_that_years_quarterlies():
    filings = recorded("005930")
    fy2026 = replace(filings[3], rcept_no="20270310000001", report_name="사업보고서 (2026.12)",
                     filing_date="2027-03-10", fiscal_year=2026)  # fmt: skip
    corpus = select_corpus_filings([fy2026, *filings])
    assert periods(corpus) == [(2026, "FY"), (2025, "FY"), (2024, "FY")]


def test_no_annual_report_is_an_error():
    quarterlies = [f for f in recorded("005930") if f.period != "FY"]
    with pytest.raises(LookupError):
        select_corpus_filings(quarterlies)


def test_two_filings_for_one_period_is_an_error():
    filings = recorded("005930")
    with pytest.raises(ValueError, match="2026 Q3"):
        select_corpus_filings([*filings, replace(filings[0], rcept_no="20261120000001")])
