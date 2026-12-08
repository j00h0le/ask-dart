"""DART report facts (task 6b.10d, ADR 0068, 0072): what code reads from DS002 and DS005 rows, the
company headcount rule, and which rows are kept."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from backend.ingest.dart_client import DS002_ENDPOINTS, DS005_ENDPOINTS, Filing
from backend.ingest.report_facts import (
    FIELDS,
    FactRow,
    company_fact_rows,
    company_headcount,
    fact_rows,
    field_name,
    number,
)

FY = Filing(
    "20260310000001", "사업보고서 (2025.12)", "2026-03-10", 2025, "00413046", "셀트리온", "사업보고서", "FY"
)
H1 = Filing(
    "20260814000001", "반기보고서 (2026.06)", "2026-08-14", 2026, "00413046", "셀트리온", "반기보고서", "H1"
)
EVENT = Filing(
    "20260918000068",
    "주요사항보고서(자기주식취득결정)",
    "2026-09-18",
    None,
    "00188089",
    "한섬",
    "주요사항보고서",
    None,
    "자기주식취득결정",
)


def emp(fo_bbm, sex, sm, *, rcept_no=FY.rcept_no, **extra):
    row = {
        "rcept_no": rcept_no,
        "corp_code": FY.corp_code,
        "fo_bbm": fo_bbm,
        "sexdstn": sex,
        "rgllbr_co": "-",
        "cnttk_co": "-",
        "sm": sm,
        "avrg_cnwk_sdytrn": "-",
        "fyer_salary_totamt": "-",
        "jan_salary_am": "-",
        "rm": "-",
        "stlm_dt": "2025-12-31",
    }
    return row | extra


def facts_of(row: FactRow) -> dict:
    return {f["key"]: (f["value"], f["unit"]) for f in row.fact_dicts()}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1,234", Decimal(1234)),
        ("3.2", Decimal("3.2")),
        ("-1,500", Decimal(-1500)),
        ("-", None),
        ("", None),
        (" 44.58 ", Decimal("44.58")),
        ("적정", None),
        ("3년 6월", None),
    ],
)
def test_number_reads_dart_s_printed_numbers(raw, expected):
    assert number(raw) == expected


def test_a_number_keeps_the_digits_dart_printed():
    assert str(number("25.10")) == "25.10"


def test_an_employee_row_becomes_its_facts_with_units_and_blanks_left_out():
    rows = fact_rows(
        FY, "empSttus", [emp("관리사무직", "남", "467", rgllbr_co="450", avrg_cnwk_sdytrn="7.1")]
    )

    first = rows[0]
    assert (first.item, first.row_no, first.label, first.base_date, first.filing_date, first.derived) == (
        "empSttus",
        0,
        "관리사무직 · 남",
        "2025-12-31",
        None,
        False,
    )
    assert (first.fiscal_year, first.period) == (2025, "FY")
    assert facts_of(first) == {
        "정규직 수": (Decimal(450), "명"),
        "합계": (Decimal(467), "명"),
        "평균 근속연수": (Decimal("7.1"), "년"),
    }
    assert {f["key"]: f["printed"] for f in first.fact_dicts()}["합계"] == "467"


def test_a_note_printed_in_a_number_column_is_kept_as_text():
    (row,) = fact_rows(FY, "empSttus", [emp("생산직", "남", "10", avrg_cnwk_sdytrn="14년 11개월")])

    assert facts_of(row)["평균 근속연수"] == ("14년 11개월", None)


def test_a_row_with_nothing_in_it_is_left_out():
    blank = emp("-", None, "-")
    blank.pop("sexdstn")

    assert fact_rows(FY, "empSttus", [blank]) == []


def test_rows_of_another_filing_are_left_out_and_row_numbers_count_the_filing_s_own_rows():
    rows = fact_rows(
        FY, "empSttus", [emp("생산직", "남", "10", rcept_no="20260310999999"), emp("생산직", "여", "5")]
    )

    assert [(r.label, r.row_no) for r in rows] == [("생산직 · 여", 0)]


def test_a_ds002_row_without_a_base_date_stops_the_load():
    row = emp("생산직", "남", "10")
    row.pop("stlm_dt")

    with pytest.raises(ValueError, match="base date"):
        fact_rows(FY, "empSttus", [row])


def test_repeated_labels_are_numbered():
    audit = {
        "rcept_no": FY.rcept_no,
        "bsns_year": "제57기 (당기)",
        "adt_opinion": "적정",
        "stlm_dt": "2025-12-31",
    }

    rows = fact_rows(FY, "accnutAdtorNmNdAdtOpinion", [audit, audit | {"adtor": "삼정"}])

    assert [r.label for r in rows] == ["제57기 (당기)", "제57기 (당기) (2)"]


# ---- the company headcount (ADR 0072) ----


def test_company_headcount_sums_male_and_female_rows_once_each():
    total = company_headcount(FY, [emp("DX", "남", "1,000"), emp("DX", "여", "500"), emp("DS", "남", "300")])

    assert total is not None and total.derived
    assert (total.row_no, total.fiscal_year, total.period, total.base_date) == (0, 2025, "FY", "2025-12-31")
    assert facts_of(total) == {"합계": (Decimal(1800), "명")}
    assert total.label == "회사 전체 (사업부문·성별 3행의 합계, 코드 계산)"


def test_a_printed_total_bucket_is_the_total_when_the_parts_add_up_to_it_sex_by_sex():
    # 셀트리온 H1 2026: 성별합계 rows sit beside the parts; summing every row would count twice
    rows = [
        emp("관리사무직", "남", "467"),
        emp("관리사무직", "여", "315"),
        emp("연구개발직", "남", "339"),
        emp("연구개발직", "여", "473"),
        emp("생산직", "남", "1,066"),
        emp("생산직", "여", "512"),
        emp("성별합계", "남", "1,872"),
        emp("성별합계", "여", "1,300"),
    ]

    total = company_headcount(FY, rows)

    assert total is not None
    assert facts_of(total) == {"합계": (Decimal(3172), "명")}
    assert total.label == "회사 전체 (성별합계 행의 합, 사업부문 합계와 일치, 코드 계산)"


def test_a_total_bucket_spelled_with_a_space_is_still_a_total():
    rows = [
        emp("생산직", "남", "10"),
        emp("생산직", "여", "5"),
        emp("성별 합계", "남", "10"),
        emp("성별 합계", "여", "5"),
    ]

    total = company_headcount(FY, rows)

    assert total is not None and facts_of(total) == {"합계": (Decimal(15), "명")}


@pytest.mark.parametrize(
    "rows",
    [
        # a printed total that disagrees with its parts
        [
            emp("생산직", "남", "10"),
            emp("생산직", "여", "5"),
            emp("성별합계", "남", "11"),
            emp("성별합계", "여", "5"),
        ],
        # totals right overall but swapped between the sexes
        [
            emp("생산직", "남", "10"),
            emp("생산직", "여", "5"),
            emp("성별합계", "남", "5"),
            emp("성별합계", "여", "10"),
        ],
        # NC 2024: (연구개발, 남) twice, the second evidently 여
        [emp("연구개발", "남", "1,968"), emp("연구개발", "남", "840"), emp("IT·플랫폼", "여", "49")],
        # a row neither male nor female
        [emp("전사", "합계", "100"), emp("전사", "남", "60")],
        # a row without a count
        [emp("DX", "남", "100"), emp("DX", "여", "-", rgllbr_co="3")],
        # a total under a name code doesn't know: one division equals the others, sex by sex
        [
            emp("A", "남", "10"),
            emp("A", "여", "5"),
            emp("B", "남", "2"),
            emp("B", "여", "1"),
            emp("모든 직원", "남", "12"),
            emp("모든 직원", "여", "6"),
        ],
    ],
)
def test_the_headcount_rule_refuses(rows):
    assert company_headcount(FY, rows) is None


def test_a_dropped_row_still_counts_against_the_headcount_rule():
    # a row with no sex: the total judges every row DART gave, not only the rows kept
    rows = [emp("DX", "남", "100"), emp("DX", "여", "50"), emp("DX", None, "7")]

    assert company_headcount(FY, rows) is None


def test_a_row_with_a_dash_in_every_count_is_nobody():
    # 에코프로비엠: no women among its operations staff
    rows = [
        emp("사무직", "남", "439"),
        emp("사무직", "여", "106"),
        emp("운영직", "남", "647"),
        emp("운영직", "여", "-"),
    ]

    total = company_headcount(FY, rows)

    assert total is not None and facts_of(total) == {"합계": (Decimal(1192), "명")}


def test_a_report_with_no_employee_table_has_no_total():
    blank = emp("-", None, "-")
    blank.pop("sexdstn")

    assert company_headcount(FY, [blank]) is None


# ---- dividends, shareholders, audit, events ----


def dividend(se, kind, thstrm, frmtrm, lwfr, filing=FY):
    return {
        "rcept_no": filing.rcept_no,
        "se": se,
        "stock_knd": kind,
        "thstrm": thstrm,
        "frmtrm": frmtrm,
        "lwfr": lwfr,
        "stlm_dt": "2025-12-31",
    }


def test_a_dividend_row_takes_its_unit_from_its_label():
    rows = fact_rows(
        FY,
        "alotMatter",
        [
            dividend("주당 현금배당금(원)", "보통주", "1,446", "1,444", "1,444"),
            dividend("(연결)당기순이익(백만원)", "-", "97,660", "-", "60,393"),
            dividend("현금배당수익률(%)", "보통주", "2.6", "1.9", "2.4"),
        ],
    )

    assert [r.label for r in rows] == [
        "주당 현금배당금(원) · 보통주",
        "(연결)당기순이익(백만원)",
        "현금배당수익률(%) · 보통주",
    ]
    assert facts_of(rows[0]) == {"당기": (1446, "원"), "전기": (1444, "원"), "전전기": (1444, "원")}
    assert facts_of(rows[1]) == {"당기": (97660, "백만원"), "전전기": (60393, "백만원")}
    assert facts_of(rows[2])["당기"] == (Decimal("2.6"), "%")


def test_a_half_year_dividend_row_says_its_first_figure_is_the_year_to_date():
    (row,) = fact_rows(
        H1, "alotMatter", [dividend("(연결)당기순이익(백만원)", "-", "118,370,658", "44,260,956", "-", H1)]
    )

    assert facts_of(row) == {"당반기(누적)": (118370658, "백만원"), "전기": (44260956, "백만원")}


def test_a_largest_shareholder_row_keeps_shares_and_stakes():
    row = {
        "rcept_no": FY.rcept_no,
        "nm": "셀트리온홀딩스",
        "relate": "최대주주",
        "stock_knd": "보통주",
        "bsis_posesn_stock_co": "5,355,651",
        "bsis_posesn_stock_qota_rt": "43.24",
        "trmend_posesn_stock_co": "5,355,651",
        "trmend_posesn_stock_qota_rt": "44.58",
        "rm": "-",
        "stlm_dt": "2025-12-31",
    }

    (got,) = fact_rows(FY, "hyslrSttus", [row])

    assert got.label == "셀트리온홀딩스 (최대주주) · 보통주"
    assert facts_of(got) == {
        "기초 소유 주식 수": (5355651, "주"),
        "기초 지분율": (Decimal("43.24"), "%"),
        "기말 소유 주식 수": (5355651, "주"),
        "기말 지분율": (Decimal("44.58"), "%"),
    }


def test_an_audit_row_keeps_text_facts():
    row = {
        "rcept_no": FY.rcept_no,
        "bsns_year": "제23기(당기)",
        "adtor": "삼일회계법인",
        "adt_opinion": "적정",
        "adt_reprt_spcmnt_matter": "-",
        "core_adt_matter": "연결 : 영업권 손상평가",
        "stlm_dt": "2025-12-31",
    }

    (got,) = fact_rows(FY, "accnutAdtorNmNdAdtOpinion", [row])

    assert got.label == "제23기(당기)"
    assert facts_of(got) == {
        "감사인": ("삼일회계법인", None),
        "감사의견": ("적정", None),
        "핵심감사사항": ("연결 : 영업권 손상평가", None),
    }


def test_a_buyback_decision_row_carries_the_filing_date_and_its_terms():
    row = {
        "rcept_no": EVENT.rcept_no,
        "aqpln_stk_ostk": "629,327",
        "aqpln_stk_estk": "-",
        "aqpln_prc_ostk": "10,000,006,030",
        "aqexpd_bgd": "2026년 09월 21일",
        "aq_pp": "주주가치 제고를 목적으로한\n자기주식 취득 및 소각",
        "aq_dd": "2026년 09월 18일",
    }

    (got,) = fact_rows(EVENT, "tsstkAqDecsn", [row])

    assert (got.base_date, got.filing_date, got.label, got.fiscal_year, got.period) == (
        None,
        "2026-09-18",
        "자기주식 취득 결정",
        None,
        None,
    )
    facts = facts_of(got)
    assert facts["취득예정주식(보통주식)"] == (629327, "주")
    assert facts["취득예정금액(보통주식)"] == (10000006030, "원")
    assert facts["취득예상기간 시작일"] == ("2026년 09월 21일", None)
    assert facts["취득목적"] == ("주주가치 제고를 목적으로한 자기주식 취득 및 소각", None)
    assert "취득예정주식(기타주식)" not in facts


def test_a_field_the_mapping_doesn_t_name_is_left_out():
    (got,) = fact_rows(
        EVENT, "tsstkAqDecsn", [{"rcept_no": EVENT.rcept_no, "aqpln_stk_ostk": "10", "new": "9"}]
    )

    assert set(facts_of(got)) == {"취득예정주식(보통주식)"}


def test_every_listed_endpoint_has_a_mapping_and_keys_are_unique_per_item():
    assert set(FIELDS) == DS002_ENDPOINTS | DS005_ENDPOINTS
    for item, fields in FIELDS.items():
        keys = [k for _, k, _ in fields]
        assert len(keys) == len(set(keys)), item


# ---- what one company's stored filings ask DART for ----


class FakeClient:
    def __init__(self, report=None, events=None, refreshed=None):
        self.report, self.events, self.refreshed, self.asked = report or {}, events or {}, refreshed or {}, []

    def report_items(self, endpoint, corp_code, fiscal_year, period, refresh=False):
        self.asked.append((endpoint, corp_code, fiscal_year, period, refresh))
        source = self.refreshed if refresh else self.report
        return source.get((endpoint, fiscal_year, period), [])

    def event_items(self, endpoint, corp_code, begin, end):
        self.asked.append((endpoint, corp_code, begin, end))
        return self.events.get(endpoint, [])


def test_a_company_s_regular_filings_ask_every_ds002_item_and_get_a_headcount():
    client = FakeClient(report={("empSttus", 2025, "FY"): [emp("DX", "남", "10"), emp("DX", "여", "5")]})

    rows = company_fact_rows(client, [FY])

    assert {a[0] for a in client.asked} == DS002_ENDPOINTS
    assert [(r.label, r.derived) for r in rows] == [
        ("DX · 남", False),
        ("DX · 여", False),
        ("회사 전체 (사업부문·성별 2행의 합계, 코드 계산)", True),
    ]
    assert not any(a[0] in DS005_ENDPOINTS for a in client.asked)  # no event filing, no DS005 call


def test_a_cached_answer_for_another_version_of_the_report_is_asked_again_once():
    stale = [emp("DX", "남", "10", rcept_no="20260301000009")]
    client = FakeClient(
        report={("empSttus", 2025, "FY"): stale},
        refreshed={("empSttus", 2025, "FY"): [emp("DX", "남", "10"), emp("DX", "여", "5")]},
    )

    rows = company_fact_rows(client, [FY])

    assert [a for a in client.asked if a[0] == "empSttus"] == [
        ("empSttus", FY.corp_code, 2025, "FY", False),
        ("empSttus", FY.corp_code, 2025, "FY", True),
    ]
    assert sum(1 for r in rows if r.item == "empSttus") == 3
    assert not any(a[4] for a in client.asked if a[0] != "empSttus")  # empty answers aren't asked again


def test_event_filings_ask_ds005_over_the_corpus_window_and_keep_only_their_own_rows():
    old = Filing(
        "20231105000001",
        "주요사항보고서(자기주식처분결정)",
        "2023-11-05",
        None,
        "00188089",
        "한섬",
        "주요사항보고서",
        None,
        "자기주식처분결정",
    )  # a snapshot filing older than the window
    fy = Filing(
        "20250310000001", "사업보고서 (2024.12)", "2025-03-10", 2024, "00188089", "한섬", "사업보고서", "FY"
    )
    events = {
        "tsstkAqDecsn": [
            {"rcept_no": "20260101999999", "aqpln_stk_ostk": "1"},  # not stored
            {"rcept_no": EVENT.rcept_no, "aqpln_stk_ostk": "629,327"},
        ]
    }
    client = FakeClient(events=events)

    rows = company_fact_rows(client, [fy, EVENT, old])

    ds005 = [a for a in client.asked if a[0] in DS005_ENDPOINTS]
    assert {a[0] for a in ds005} == DS005_ENDPOINTS
    assert {(a[2], a[3]) for a in ds005} == {(date(2023, 11, 5), date(2026, 9, 18))}
    assert [(r.rcept_no, r.item, r.row_no) for r in rows] == [(EVENT.rcept_no, "tsstkAqDecsn", 0)]


# ---- second review (ADR 0072) ----


def test_half_year_pay_figures_say_they_run_from_the_start_of_the_year():
    (row,) = fact_rows(
        H1, "empSttus", [emp("전사", "남", "10", rcept_no=H1.rcept_no, jan_salary_am="46,000,000")]
    )

    assert facts_of(row)["1인평균 급여액(누적)"] == (Decimal(46000000), "원")
    assert "1인평균 급여액" not in facts_of(row)


def test_merger_financials_are_text_because_dart_prints_no_unit():
    row = {"rcept_no": EVENT.rcept_no, "rbsnfdtl_tast": "2,769,273,683,101", "mgnstk_ostk_cnt": "1,000"}

    (got,) = fact_rows(EVENT, "cmpMgDecsn", [row])

    assert facts_of(got)["합병상대회사 최근 사업연도 자산총계"] == ("2,769,273,683,101", None)
    assert facts_of(got)["합병신주(보통주식)"] == (1000, "주")


@pytest.mark.parametrize(
    "rows",
    [
        # a subtotal of two divisions beside a third
        [emp("A", "남", "5"), emp("A", "여", "5"), emp("B", "남", "3"), emp("B", "여", "3"),
         emp("A+B소계", "남", "8"), emp("A+B소계", "여", "8"), emp("C", "남", "2"), emp("C", "여", "2")],
        # an unnamed total with only one sex row
        [emp("A", "남", "10"), emp("A", "여", "2"), emp("B", "남", "5"), emp("모두", "남", "15")],
    ],
)  # fmt: skip
def test_a_subtotal_under_an_unknown_name_gives_no_total(rows):
    assert company_headcount(FY, rows) is None


def test_two_identical_divisions_are_not_each_other_s_total():
    rows = [emp("A", "남", "5"), emp("A", "여", "3"), emp("B", "남", "5"), emp("B", "여", "3")]

    total = company_headcount(FY, rows)

    assert total is not None and facts_of(total) == {"합계": (Decimal(16), "명")}


def test_a_sex_written_with_a_space_is_read():
    total = company_headcount(FY, [emp("DX", "남 ", "10"), emp("DX", " 여", "5")])

    assert total is not None and facts_of(total) == {"합계": (Decimal(15), "명")}


def test_one_company_that_fails_doesn_t_stop_the_rest(monkeypatch):
    from backend.ingest import report_facts, store

    other = Filing(
        "20260310000002",
        "사업보고서 (2025.12)",
        "2026-03-10",
        2025,
        "00126380",
        "삼성전자",
        "사업보고서",
        "FY",
    )
    monkeypatch.setattr(store, "stored_filings", lambda conn: [FY, other])
    written = []
    monkeypatch.setattr(store, "replace_report_facts", lambda conn, receipts, rows: written.append(receipts))

    def gather(client, filings):
        if filings[0].corp_code == "00126380":
            raise RuntimeError("DART timeout")
        return []

    monkeypatch.setattr(report_facts, "company_fact_rows", gather)

    _, failed = report_facts.load(None, None)

    assert failed == ["00126380"]
    assert written == [[FY.rcept_no]]


# ---- the DART field behind a stored key (task 6b.10e: a fact's source id names it) ------------------


def test_every_mapped_key_names_its_dart_field_and_no_two_keys_share_one():
    for item, fields in FIELDS.items():
        names = [field_name(item, key) for _, key, _ in fields]
        assert names == [name for name, _, _ in fields], item
        assert len(set(names)) == len(names), item


@pytest.mark.parametrize(
    ("item", "key", "derived", "name"),
    [
        ("alotMatter", "당기", False, "thstrm"),
        ("alotMatter", "당반기(누적)", False, "thstrm"),
        ("alotMatter", "당분기(누적)", False, "thstrm"),
        ("alotMatter", "전기", False, "frmtrm"),
        ("alotMatter", "전전기", False, "lwfr"),
        ("empSttus", "급여 총액(누적)", False, "fyer_salary_totamt"),
        ("empSttus", "1인평균 급여액(누적)", False, "jan_salary_am"),
        ("empSttus", "합계", True, "sm"),
    ],
)
def test_renamed_and_derived_keys_name_the_field_they_were_read_from(item, key, derived, name):
    assert field_name(item, key, derived=derived) == name


def test_a_key_no_mapping_holds_is_refused():
    with pytest.raises(KeyError):
        field_name("empSttus", "없는 키")


# ---- the agent's read of the stored facts (task 6b.10e), on the local stack ---------------------------


@pytest.fixture(scope="module")
def conn():
    from backend.ingest import store

    with store.connect() as c:
        yield c


@pytest.mark.integration
def test_every_stored_fact_has_a_source_id_of_its_own(conn):
    """The id is built from the natural key through `field_name`: every stored key maps, and no two facts
    share an id (the citation registry would refuse the second)."""
    from backend.agent.report_facts import ReportFact

    rows = conn.execute(
        "select rf.rcept_no, rf.corp_code, f.report_name, rf.item, rf.row_no, rf.derived, rf.row_label,"
        " rf.key, rf.value_num, rf.value_text, rf.unit, rf.fiscal_year, rf.period, rf.base_date,"
        " rf.filing_date"
        " from public.report_facts rf join public.filings f using (rcept_no)"
    ).fetchall()
    ids = [ReportFact(*r).source_id for r in rows]
    assert len(ids) > 20_000 and len(set(ids)) == len(ids)


@pytest.mark.integration
def test_samyangs_headcount_is_read_per_report_and_the_latest_with_no_period(conn):
    from backend.agent.report_facts import fetch

    corp = conn.execute("select corp_code from public.filings where company = '삼양식품' limit 1").fetchone()[
        0
    ]
    named = [f for f in fetch(conn, corp, "empSttus", periods=("2024FY",)) if f.derived]
    latest = fetch(conn, corp, "empSttus")

    assert [(f.source_id, f.value) for f in named] == [("20250318001186#empt:sm", 2390)]
    assert {f.report_period for f in latest} == {"2026H1"}
    assert fetch(conn, corp, "empSttus", periods=("2024FY",), rcept_nos=("20260318001082",)) == []


@pytest.mark.integration
def test_hyundais_2024_buyback_decision_is_read_by_filing_date(conn):
    from backend.agent.report_facts import fetch

    corp = conn.execute(
        "select corp_code from public.filings where company = '현대자동차' limit 1"
    ).fetchone()[0]
    facts = fetch(conn, corp, "tsstkAqDecsn", date_range=(date(2024, 1, 1), date(2024, 12, 31)))

    assert {f.filing_date for f in facts} == {date(2024, 11, 27)}
    planned = next(f for f in facts if f.key == "취득예정주식(보통주식)")
    assert planned.value == 3_906_545 and planned.unit == "주" and planned.value_period is None
