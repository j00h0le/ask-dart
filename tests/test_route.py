"""The router (task 6b.11, ADR 0070): rules only. A question with one company × period target takes the
simple route; two or more take the complex route, one target per company × period, grouped by company
when they pass the loop cap. No model call (owner's choice, 2026-12-04)."""

from __future__ import annotations

from datetime import date

from backend.agent.resolve import Company
from backend.agent.route import route
from backend.agent.tools import EVENTS
from backend.llm.settings import MAX_LOOPS
from tests.test_retrieve import HYNIX, SAMSUNG, understanding

LG = Company("066570", "00401731", "LG전자")
NAVER = Company("035420", "00266961", "NAVER")


def names(r):
    return [(tuple(c.name for c in t.companies), t.search_periods()) for t in r.targets]


def test_one_company_and_one_period_is_simple_with_the_whole_scope():
    r = route(understanding())

    assert r.kind == "simple"
    assert names(r) == [(("삼성전자",), ("2025FY",))]
    assert r.skipped == ()


def test_one_company_and_no_period_is_simple():
    r = route(understanding(periods=()))

    assert r.kind == "simple"
    assert names(r) == [(("삼성전자",), ())]


def test_an_event_question_for_one_company_is_simple():
    r = route(understanding(periods=(), date_range=(date(2026, 1, 1), date(2026, 11, 25))))

    assert r.kind == "simple"
    assert names(r) == [(("삼성전자",), (EVENTS,))]


def test_two_companies_are_complex_one_target_each():
    r = route(understanding(companies=(SAMSUNG, HYNIX)))

    assert r.kind == "complex"
    assert names(r) == [(("삼성전자",), ("2025FY",)), (("SK하이닉스",), ("2025FY",))]


def test_one_company_over_three_years_is_complex_one_target_per_year():
    r = route(understanding(periods=("2023FY", "2024FY", "2025FY")))

    assert r.kind == "complex"
    assert [t.search_periods() for t in r.targets] == [("2023FY",), ("2024FY",), ("2025FY",)]


def test_a_target_keeps_only_its_own_financials_periods_and_the_written_basis():
    u = understanding(companies=(SAMSUNG, HYNIX), periods=("2024FY", "2025FY"), form_basis="별도")

    r = route(u)

    assert [t.asked for t in r.targets] == [("2024FY",), ("2025FY",), ("2024FY",), ("2025FY",)]
    assert {t.basis for t in r.targets} == {"별도"}


def test_an_asked_period_read_from_another_report_goes_with_that_report_s_target():
    from dataclasses import replace

    u = understanding(companies=(SAMSUNG, HYNIX), periods=("2025FY",))
    u = replace(u, periods=replace(u.periods, asked=("2024FY", "2025FY"), read_from=(("2024FY", "2025FY"),)))

    r = route(u)

    assert [t.asked for t in r.targets] == [("2024FY", "2025FY"), ("2024FY", "2025FY")]


def test_an_event_only_target_has_no_financials_periods():
    span = (date(2026, 1, 1), date(2026, 11, 25))
    r = route(understanding(companies=(SAMSUNG, HYNIX), periods=(), date_range=span))

    assert [t.asked for t in r.targets] == [(), ()]
    assert [t.label(english=False) for t in r.targets] == [
        "삼성전자 주요사항보고서",
        "SK하이닉스 주요사항보고서",
    ]


def test_an_event_target_keeps_the_date_range_and_a_period_target_does_not():
    span = (date(2026, 1, 1), date(2026, 11, 25))
    r = route(understanding(companies=(SAMSUNG, HYNIX), periods=("2025FY",), date_range=span))

    assert names(r) == [
        (("삼성전자",), ("2025FY",)),
        (("삼성전자",), (EVENTS,)),
        (("SK하이닉스",), ("2025FY",)),
        (("SK하이닉스",), (EVENTS,)),
    ]
    assert [t.date_range for t in r.targets] == [None, span, None, span]


def test_up_to_the_loop_cap_every_company_period_pair_is_its_own_target():
    r = route(understanding(companies=(SAMSUNG, HYNIX), periods=("2023FY", "2024FY", "2025FY")))

    assert len(r.targets) == 6 == MAX_LOOPS
    assert all(len(t.companies) == 1 and len(t.search_periods()) == 1 for t in r.targets)


def test_past_the_loop_cap_targets_are_grouped_by_company():
    r = route(understanding(companies=(SAMSUNG, HYNIX, LG), periods=("2023FY", "2024FY", "2025FY")))

    assert r.kind == "complex"
    assert names(r) == [
        (("삼성전자",), ("2023FY", "2024FY", "2025FY")),
        (("SK하이닉스",), ("2023FY", "2024FY", "2025FY")),
        (("LG전자",), ("2023FY", "2024FY", "2025FY")),
    ]
    assert r.skipped == ()


def test_past_the_loop_cap_in_companies_the_rest_are_skipped_by_name():
    many = tuple(Company(f"{i:06d}", f"{i:08d}", f"회사{i}") for i in range(MAX_LOOPS + 2))

    r = route(understanding(companies=many))

    assert len(r.targets) == MAX_LOOPS
    assert [c.name for c in r.skipped] == ["회사6", "회사7"]


def test_one_company_over_more_periods_than_the_cap_is_one_loop_on_the_simple_route():
    periods = ("2023FY", "2024FY", "2025FY", "2026Q1", "2026H1", "2026Q3", "2022FY")

    r = route(understanding(periods=periods))

    assert r.kind == "simple"
    assert names(r) == [(("삼성전자",), periods)]


def test_each_target_has_a_label_code_writes_in_the_question_s_language():
    r = route(understanding(companies=(SAMSUNG, NAVER), periods=("2025FY",)))

    assert [t.label(english=False) for t in r.targets] == ["삼성전자 2025년", "NAVER 2025년"]
    # English names in an English label (a Korean name would put the reranker on the Korean cutoff)
    assert [t.label(english=True) for t in r.targets] == ["SAMSUNG ELECTRONICS FY2025", "NAVER FY2025"]
