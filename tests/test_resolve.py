"""Company and period resolvers (task 6a.2): pure code, no model, no database."""

import json
import re
import time
import zipfile
from datetime import date
from pathlib import Path

import pytest

from backend.agent import resolve
from backend.agent.resolve import (
    Coverage,
    find_companies,
    refresh_aliases,
    resolve_company,
    resolve_periods,
)
from backend.ingest.corpus import COMPANIES, EVAL_SNAPSHOT
from evals.testset import load_testset

TESTSET = Path(__file__).resolve().parents[1] / "evals" / "testset.jsonl"

# The snapshot's coverage, written out so the rule tests don't move when the snapshot does.
COVER = Coverage(
    as_of=date(2026, 11, 25),
    periods=frozenset({"2023FY", "2024FY", "2025FY", "2026Q1", "2026H1", "2026Q3"}),
    event_start=date(2023, 1, 1),
)


def codes(text):
    """Stock codes found in a text: covered companies plus every candidate of an ambiguous name."""
    return {c.stock_code for m in find_companies(text) for c in m.companies}


def labels(text, **kw):
    return list(resolve_periods(text, COVER, **kw).periods)


# ---- aliases ------------------------------------------------------------------


def test_alias_file_lists_every_corpus_company_with_its_dart_name():
    data = json.loads(resolve.ALIASES.read_text(encoding="utf-8"))
    assert {code: row["name"] for code, row in data["companies"].items()} == {
        c.stock_code: c.name for c in COMPANIES
    }
    assert all(len(row["corp_code"]) == 8 and row["eng_name"] for row in data["companies"].values())


def test_refresh_aliases_takes_names_from_corp_code_xml_and_keeps_nicknames(tmp_path):
    xml = (
        "<result>"
        "<list><corp_code>00126380</corp_code><corp_name>삼성전자</corp_name>"
        "<corp_eng_name>SAMSUNG ELECTRONICS CO,.LTD</corp_eng_name><stock_code>005930</stock_code></list>"
        "<list><corp_code>99999999</corp_code><corp_name>삼성전자</corp_name>"
        "<corp_eng_name>Unlisted namesake</corp_eng_name><stock_code> </stock_code></list>"
        "</result>"
    )
    zip_path = tmp_path / "corpCode.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("CORPCODE.xml", xml)
    aliases = tmp_path / "aliases.json"
    aliases.write_text(
        json.dumps(
            {
                "companies": {
                    "005930": {"corp_code": "x", "name": "old", "eng_name": "old", "nicknames": ["삼전"]},
                    "111111": {"corp_code": "y", "name": "gone", "eng_name": "gone", "nicknames": []},
                },
                "groups": {"삼성": ["005930"]},
            }
        ),
        encoding="utf-8",
    )
    corpus = (COMPANIES[0],)  # 005930 삼성전자

    refresh_aliases(zip_path, aliases, corpus)

    data = json.loads(aliases.read_text(encoding="utf-8"))
    assert data["companies"] == {
        "005930": {
            "corp_code": "00126380",
            "name": "삼성전자",
            "eng_name": "SAMSUNG ELECTRONICS CO,.LTD",
            "nicknames": ["삼전"],
        }
    }
    assert data["groups"] == {"삼성": ["005930"]}


def test_refresh_aliases_fails_on_a_corpus_company_missing_from_corp_code_xml(tmp_path):
    zip_path = tmp_path / "corpCode.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("CORPCODE.xml", "<result></result>")
    aliases = tmp_path / "aliases.json"
    aliases.write_text(json.dumps({"companies": {}, "groups": {}}), encoding="utf-8")
    with pytest.raises(LookupError, match="005930"):
        refresh_aliases(zip_path, aliases, (COMPANIES[0],))


def test_refresh_aliases_leaves_the_file_alone_when_the_new_names_clash(tmp_path):
    """A DART rename that collides with another company's nickname fails before anything is written."""
    xml = (
        "<result>"
        "<list><corp_code>00126380</corp_code><corp_name>하이닉스</corp_name>"
        "<corp_eng_name>SAMSUNG ELECTRONICS CO,.LTD</corp_eng_name><stock_code>005930</stock_code></list>"
        "<list><corp_code>00164779</corp_code><corp_name>SK하이닉스</corp_name>"
        "<corp_eng_name>SK hynix Inc.</corp_eng_name><stock_code>000660</stock_code></list>"
        "</result>"
    )
    zip_path = tmp_path / "corpCode.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("CORPCODE.xml", xml)
    aliases = tmp_path / "aliases.json"
    before = json.dumps(
        {
            "companies": {
                "005930": {"corp_code": "x", "name": "삼성전자", "eng_name": "S", "nicknames": []},
                "000660": {
                    "corp_code": "y",
                    "name": "SK하이닉스",
                    "eng_name": "H",
                    "nicknames": ["하이닉스"],
                },
            },
            "groups": {},
        }
    )
    aliases.write_text(before, encoding="utf-8")
    with pytest.raises(ValueError, match="하이닉스"):
        refresh_aliases(zip_path, aliases, COMPANIES[:2])
    assert aliases.read_text(encoding="utf-8") == before
    assert {p.name for p in tmp_path.iterdir()} == {"corpCode.zip", "aliases.json"}  # no temp file left


def test_refresh_command_rewrites_the_alias_file(tmp_path, monkeypatch, capsys):
    xml = (
        "<result><list><corp_code>00126380</corp_code><corp_name>삼성전자</corp_name>"
        "<corp_eng_name>SAMSUNG ELECTRONICS CO,.LTD</corp_eng_name>"
        "<stock_code>005930</stock_code></list></result>"
    )
    zip_path = tmp_path / "corpCode.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("CORPCODE.xml", xml)
    aliases = tmp_path / "aliases.json"
    aliases.write_text(json.dumps({"companies": {}, "groups": {}}), encoding="utf-8")
    monkeypatch.setattr(resolve, "ALIASES", aliases)
    monkeypatch.setattr(resolve, "COMPANIES", (COMPANIES[0],))

    assert resolve.main([str(zip_path)]) == 0

    assert json.loads(aliases.read_text(encoding="utf-8"))["companies"]["005930"]["name"] == "삼성전자"
    assert "Refreshed" in capsys.readouterr().out


def test_alias_groups_point_only_at_corpus_companies():
    data = json.loads(resolve.ALIASES.read_text(encoding="utf-8"))
    corpus = {c.stock_code for c in COMPANIES}
    assert all(set(members) <= corpus for members in data["groups"].values())


# ---- companies ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("삼성전자의 매출", {"005930"}),  # the DART name, with a particle
        ("SAMSUNG ELECTRONICS revenue", {"005930"}),  # English name from corpCode.xml, suffix dropped
        ("Samsung Electronics' revenue", {"005930"}),  # case doesn't matter for longer Latin names
        ("005930 실적", {"005930"}),  # stock code
        ("삼전 작년 영업이익", {"005930"}),  # nickname
        ("하이닉스 실적", {"000660"}),
        ("하닉 최근 분기 매출", {"000660"}),
        ("엔씨소프트 매출", {"036570"}),  # former name
        ("NC 직원들의 연봉", {"036570"}),
        ("NC의 2026년 연간 매출은?", {"036570"}),
        ("LIG넥스원 2025년 매출", {"079550"}),  # former name
        ("레고켐바이오 작년 연구개발비", {"141080"}),  # former name
        ("SK하이닉스에서 일하는 사람", {"000660"}),  # a two-syllable particle
        ("제주항공이랑 CJ CGV 중", {"089590", "079160"}),
        ("JYP Ent.의 합병", {"035900"}),
        ("삼양식품, 에이피알, 한섬 셋 중", {"003230", "278470", "020000"}),
    ],
)
def test_find_companies_resolves_names_nicknames_and_codes(text, expected):
    assert codes(text) == expected


def test_longest_name_wins_over_a_group_name():
    [match] = find_companies("LG화학과 비교")
    assert match.status == "covered"
    assert [c.name for c in match.companies] == ["LG화학"]


def test_group_name_is_ambiguous_with_corpus_candidates():
    [match] = find_companies("LG 매출 알려줘")
    assert match.status == "ambiguous"
    assert match.text == "LG"
    assert {c.name for c in match.companies} == {"LG에너지솔루션", "LG화학"}


def test_sk_alone_is_ambiguous_even_with_one_corpus_candidate():
    [match] = find_companies("SK 영업이익")
    assert match.status == "ambiguous"
    assert [c.name for c in match.companies] == ["SK하이닉스"]


@pytest.mark.parametrize(
    "text", ["LG전자의 매출", "SK이노베이션 실적", "카카오뱅크 순이익", "셀트리온헬스케어랑 합병"]
)
def test_a_name_running_on_into_another_word_is_not_a_match(text):
    # LG전자 is not "LG" + particle: the Hangul after a name must be particles only.
    assert all(m.companies[0].name not in ("LG화학", "SK하이닉스", "카카오") for m in find_companies(text))
    assert codes(text) - {"068270"} == set()


def test_a_long_run_of_particles_is_matched_in_linear_time():
    """The particle group can't backtrack exponentially (review 6a-A, finding 3): 0.7 s at 22 before."""
    started = time.perf_counter()
    assert find_companies("삼성전자" + "이랑" * 200 + "뱅") == []
    assert find_companies("삼성전자" + "이랑" * 200)[0].companies[0].stock_code == "005930"
    assert time.perf_counter() - started < 0.5


def test_short_latin_names_match_only_in_capitals():
    assert codes("revenue in Apr 2025") == set()  # not 에이피알 (APR)
    assert codes("APR revenue") == {"278470"}


def test_a_name_inside_a_latin_word_is_not_a_match():
    assert codes("ASK me about NCAA") == set()


def test_each_company_is_reported_once():
    matches = find_companies("삼성전자와 SK하이닉스, 그리고 다시 삼성전자")
    assert [m.companies[0].name for m in matches] == ["삼성전자", "SK하이닉스"]


def test_resolve_company_for_an_extracted_mention():
    assert resolve_company("삼전").companies[0].stock_code == "005930"
    assert resolve_company(" jyp ent ").companies[0].stock_code == "035900"  # spaces, dots, case
    assert resolve_company("CJCGV").companies[0].corp_code == "00303873"
    assert resolve_company("LG").status == "ambiguous"


@pytest.mark.parametrize("mention", ["LG전자", "쿠팡", "애플", "Apple", ""])
def test_a_company_outside_the_corpus_is_not_covered(mention):
    match = resolve_company(mention)
    assert match.status == "not_covered"
    assert match.companies == ()
    assert match.text == mention.strip()


@pytest.mark.parametrize(
    "mention", ["Samsung SDI", "삼성 SDI", "Samsung Biologics", "Kakao Bank", "Kakao Pay"]
)
def test_a_longer_name_that_starts_with_a_corpus_nickname_is_not_covered(mention):
    # "Samsung" and "Kakao" are nicknames, but "Samsung SDI" is another company (review, checkpoint 6a)
    assert resolve_company(mention).status == "not_covered"


@pytest.mark.parametrize(
    ("mention", "code"),
    [
        ("삼성전자가", "005930"),
        ("Samsung's", "005930"),
        ("Samsung Electronics Co., Ltd.", "005930"),
        ("NAVER Corp", "035420"),
    ],
)
def test_a_mention_with_only_particles_or_a_legal_suffix_left_is_still_covered(mention, code):
    match = resolve_company(mention)
    assert match.status == "covered" and match.companies[0].stock_code == code


def test_resolve_company_with_two_names_in_one_mention_offers_both():
    match = resolve_company("삼성전자와 SK하이닉스")
    assert match.status == "ambiguous"
    assert {c.stock_code for c in match.companies} == {"005930", "000660"}


# ---- coverage -----------------------------------------------------------------


def test_coverage_from_the_eval_snapshot():
    cover = Coverage.from_snapshot(EVAL_SNAPSHOT)
    assert cover == COVER


def test_coverage_latest_labels():
    assert COVER.latest() == "2026Q3"
    assert COVER.latest_fy() == "2025FY"


# ---- periods: regular reports -------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2024년 매출", ["2024FY"]),
        ("2024년 말 부채비율", ["2024FY"]),
        ("작년 영업이익", ["2025FY"]),
        ("지난해 영업이익", ["2025FY"]),
        ("작년 말 기준 이사 수", ["2025FY"]),
        ("재작년 매출", ["2024FY"]),
        ("올해 상반기 순이익", ["2026H1"]),
        ("2026년 상반기", ["2026H1"]),
        ("올해 3분기 영업이익", ["2026Q3"]),
        ("3분기 영업이익", ["2026Q3"]),  # no year: the latest quarter of that name on or before as of
        ("1분기 매출", ["2026Q1"]),
        ("올해 1~9월 매출", ["2026Q3"]),
        ("올해 7~9월 석 달 동안 낸 영업이익", ["2026Q3"]),
        ("1～6월 매출", ["2026H1"]),
        ("6월 말에 들고 있던 현금", ["2026H1"]),
        ("최근 분기 매출", ["2026Q3"]),
        ("2023년과 2025년에 내세운 제품", ["2023FY", "2025FY"]),
        ("2023년부터 2025년까지", ["2023FY", "2024FY", "2025FY"]),
        ("2023~2025년 매출", ["2023FY", "2024FY", "2025FY"]),
        ("최근 3년 매출 추이", ["2023FY", "2024FY", "2025FY"]),
        ("최근 3년 동안 바뀐 적", ["2023FY", "2024FY", "2025FY"]),
        ("3년 동안 어떻게 움직였나요", ["2023FY", "2024FY", "2025FY"]),
        ("최근 2년간", ["2024FY", "2025FY"]),
        ("FY2024 revenue", ["2024FY"]),
        ("2026Q3 영업이익", ["2026Q3"]),
        ("올해 1~9월 매출은 작년 같은 기간보다 늘었나요?", ["2026Q3"]),  # comparison base, same report
        ("작년 같은 분기와 비교하면?", ["2026Q3"]),
        ("2024년 매출은 전년 대비 얼마나 늘었나", ["2024FY"]),
        ("2024년 영업이익, 전년 동기와 비교", ["2024FY"]),
    ],
)
def test_korean_period_words(text, expected):
    assert labels(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("operating profit last year", ["2025FY"]),
        ("revenue in 2025", ["2025FY"]),
        ("at the end of 2024", ["2024FY"]),
        ("the year before last", ["2024FY"]),
        ("January–September revenue this year", ["2026Q3"]),
        ("the three months from July to September this year", ["2026Q3"]),
        ("net profit in the first half of this year", ["2026H1"]),
        ("cash at the end of June", ["2026H1"]),
        ("third quarter revenue", ["2026Q3"]),
        ("Q1 2026 revenue", ["2026Q1"]),
        ("the latest quarter", ["2026Q3"]),
        ("from 2023 to 2025", ["2023FY", "2024FY", "2025FY"]),
        ("in the last three years", ["2023FY", "2024FY", "2025FY"]),
        ("over the past 2 years", ["2024FY", "2025FY"]),
        ("revenue compared with the same period last year, January–September this year", ["2026Q3"]),
        ("2024 revenue growth year-on-year", ["2024FY"]),
        ("2024 revenue compared with the previous year", ["2024FY"]),
    ],
)
def test_english_period_words(text, expected):
    assert labels(text) == expected


def test_no_period_word_uses_the_latest_report_and_says_so():
    res = resolve_periods("최대주주는 누구인가요?", COVER)
    assert res.periods == ("2026Q3",)
    assert any("2026Q3" in n.en for n in res.notes)


def test_annual_report_mentioned_without_a_year_uses_the_latest_annual_report():
    assert labels("사업보고서에서 꼽은 주요 위험") == ["2025FY"]
    assert labels("risks named in the annual report") == ["2025FY"]


def test_this_year_alone_is_the_latest_report_of_this_year():
    assert labels("올해 매출") == ["2026Q3"]


@pytest.mark.parametrize(
    ("text", "periods", "missing"),
    [
        ("2027년 매출", [], ["2027FY"]),
        ("2026년 연간 매출", [], ["2026FY"]),  # the year isn't over: no annual report yet
        # 2021 and 2022 sit in the 2023 annual report's earlier-year columns; 2018-2020 in none.
        ("2018년부터 2025년까지", ["2023FY", "2024FY", "2025FY"], ["2018FY", "2019FY", "2020FY"]),
        ("2025년 3분기", [], ["2025Q3"]),  # past quarterlies roll out of the corpus (ADR 0013)
    ],
)
def test_a_period_the_corpus_lacks_is_reported_missing_never_guessed(text, periods, missing):
    res = resolve_periods(text, COVER)
    assert list(res.periods) == periods
    assert list(res.missing) == missing


def test_a_year_before_the_corpus_comes_from_a_later_annual_reports_earlier_columns():
    res = resolve_periods("2022년 매출", COVER)
    assert res.periods == ("2023FY",) and res.missing == ()
    assert any("2022FY" in n.en and "2023FY" in n.en for n in res.notes)
    assert resolve_periods("2020년 매출", COVER).missing == ("2020FY",)


def test_fourth_quarter_and_second_half_come_from_the_annual_report_with_a_note():
    q4 = resolve_periods("2025년 4분기 영업이익", COVER)
    assert q4.periods == ("2025FY",)
    assert any("Q4" in n.en for n in q4.notes)
    h2 = resolve_periods("2025년 하반기", COVER)
    assert h2.periods == ("2025FY",)
    assert any("H2" in n.en for n in h2.notes)


def test_second_quarter_comes_from_the_half_year_report():
    res = resolve_periods("올해 2분기 매출", COVER)
    assert res.periods == ("2026H1",)


def test_a_quarter_not_yet_reached_this_year_means_last_years():
    early = Coverage(
        as_of=date(2026, 5, 20), periods=frozenset({"2025FY", "2026Q1"}), event_start=date(2023, 1, 1)
    )
    res = resolve_periods("3분기 매출", early)
    assert res.periods == ()
    assert res.missing == ("2025Q3",)


def test_recent_years_end_at_the_latest_annual_report():
    early = Coverage(
        as_of=date(2026, 2, 10),
        periods=frozenset({"2023FY", "2024FY", "2025Q3"}),
        event_start=date(2023, 1, 1),
    )
    assert resolve_periods("최근 2년", early).periods == ("2023FY", "2024FY")


def test_periods_come_back_in_time_order_without_repeats():
    assert labels("2025년과 2023년, 그리고 다시 2025년") == ["2023FY", "2025FY"]


@pytest.mark.parametrize(
    ("text", "periods", "missing"),
    [
        # A bare quarter or half takes the year named before it (review 6a-A, finding 1).
        ("2024년 3분기와 4분기", ["2024FY"], ["2024Q3"]),
        ("2024년 상반기와 하반기", ["2024FY"], ["2024H1"]),
        ("2024년 1~3분기 매출", [], ["2024Q3"]),
        ("올해 1~3분기 매출", ["2026Q3"], []),
        ("2026년 1분기 대비 3분기", ["2026Q1", "2026Q3"], []),
        # With no year at all, the bare words share one: the latest year that has all of them.
        ("상반기 대비 하반기", ["2025FY"], ["2025H1"]),
        ("1분기 대비 3분기", ["2026Q1", "2026Q3"], []),
        # A later year word starts a new context.
        ("2024년 4분기와 2025년 4분기", ["2024FY", "2025FY"], []),
    ],
)
def test_a_bare_quarter_or_half_takes_the_year_in_context(text, periods, missing):
    res = resolve_periods(text, COVER)
    assert (list(res.periods), list(res.missing)) == (periods, missing)


@pytest.mark.parametrize(
    ("text", "periods", "missing"),
    [
        # Two-digit years and the 3Q25 / 1H 2026 shorthand (finding 2).
        ("25년 매출", ["2025FY"], []),
        ("'24 revenue", ["2024FY"], []),
        ("FY25 revenue", ["2025FY"], []),
        ("23년도 영업이익", ["2023FY"], []),
        ("3Q25 실적", [], ["2025Q3"]),
        ("3Q26 실적", ["2026Q3"], []),
        ("2025년 3Q 실적", [], ["2025Q3"]),
        ("1H 2026 revenue", ["2026H1"], []),
        ("2Q 2026", ["2026H1"], []),
        ("1Q 실적", ["2026Q1"], []),
        ("May 2026 revenue", ["2026H1"], []),
        ("2026년 5월 매출", ["2026H1"], []),
        ("last fiscal year revenue", ["2025FY"], []),
        ("전년도 매출", ["2025FY"], []),
        ("5월에 낸 실적", ["2026H1"], []),
        ("2024년과 전년도 비교", ["2023FY", "2024FY"], []),
        ("최근 10년 배당", ["2023FY", "2024FY", "2025FY"], [f"{y}FY" for y in range(2016, 2021)]),
        ("10년간 배당", ["2023FY", "2024FY", "2025FY"], [f"{y}FY" for y in range(2016, 2021)]),
    ],
)
def test_short_year_forms_resolve_instead_of_falling_back(text, periods, missing):
    res = resolve_periods(text, COVER)
    assert (list(res.periods), list(res.missing)) == (periods, missing)
    assert not any("no period named" in n.en for n in res.notes)


def test_period_words_no_rule_reads_are_returned_unresolved_not_defaulted():
    res = resolve_periods("13분기 실적", COVER)  # no such quarter
    assert res.periods == () and res.missing == ()
    assert res.unresolved == ("13분기",)
    assert not any("no period named" in n.en for n in res.notes)


@pytest.mark.parametrize(
    "text", ["10년 만에 최대 실적", "3개월 연속 적자", "20년째 1위", "12월 결산법인의 배당"]
)
def test_counts_of_years_and_fiscal_year_ends_are_not_periods(text):
    assert resolve_periods(text, COVER).periods == ("2026Q3",)  # the latest report, as with no period


@pytest.mark.parametrize(
    "text", ["삼성전자 직원 평균 근속연수가 12년인가요?", "설립 50년 된 회사의 매출", "15년 매출"]
)
def test_a_bare_two_digit_year_far_from_the_corpus_is_asked_about_not_read(text):
    # "12년" may be a tenure or 2012: neither refused as 2012 nor quietly dropped (review, checkpoint 6a)
    res = resolve_periods(text, COVER)
    assert res.missing == () and res.periods == ()
    assert len(res.unresolved) == 1 and res.unresolved[0].endswith("년")


@pytest.mark.parametrize(("text", "missing"), [("20년 매출", ("2020FY",)), ("15년 3분기 매출", ("2015Q3",))])
def test_a_two_digit_year_near_the_corpus_or_before_a_quarter_is_still_a_year(text, missing):
    res = resolve_periods(text, COVER)
    assert res.missing == missing and res.unresolved == ()


def test_a_question_with_no_period_words_has_nothing_unresolved():
    assert resolve_periods("최대주주는 누구인가요?", COVER).unresolved == ()


def test_a_report_ending_on_the_as_of_day_counts_as_out():
    """Boundary: a report period that ends on the as-of day is the latest of its name (finding 8)."""
    month_end = Coverage(
        as_of=date(2026, 9, 30),
        periods=frozenset({"2025FY", "2026H1", "2026Q3"}),
        event_start=date(2023, 1, 1),
    )
    assert resolve_periods("3분기 매출", month_end).periods == ("2026Q3",)


# ---- periods: events ----------------------------------------------------------


def span(text):
    res = resolve_periods(text, COVER, event=True)
    return None if res.date_range is None else tuple(d.isoformat() for d in res.date_range)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2023년 10월쯤 자사주를 사들이기로 한 이유", ("2023-10-01", "2023-10-31")),
        ("2024년 2월 자사주 처분", ("2024-02-01", "2024-02-29")),
        ("2023년에 새 주식을 발행해 모은 돈", ("2023-01-01", "2023-12-31")),
        ("작년 합병 결정", ("2025-01-01", "2025-12-31")),
        ("올해 자사주 매입", ("2026-01-01", "2026-11-25")),
        ("최근 2년 동안 주요사항을 공시한 적이", ("2024-11-25", "2026-11-25")),
        ("최근 6개월 사이 자사주 처분", ("2026-05-25", "2026-11-25")),
        ("합병 결정 목적과 비율은?", ("2023-01-01", "2026-11-25")),  # no date: the whole event window
        ("최근 신탁 계약 규모는?", ("2023-01-01", "2026-11-25")),
        ("around October 2023", ("2023-10-01", "2023-10-31")),
        ("in August 2024", ("2024-08-01", "2024-08-31")),
        ("in the last 2 years", ("2024-11-25", "2026-11-25")),
    ],
)
def test_event_questions_resolve_to_a_date_range(text, expected):
    assert span(text) == expected


@pytest.mark.parametrize(
    "text",
    ["삼성전자 2026년 12월 자사주 취득 결정", "treasury share buyback in December 2026", "2027년 합병"],
)
def test_an_event_range_after_the_as_of_day_is_missing_not_inverted(text):
    # it used to come back as (2026-12-01, 2026-11-25) and crash the search (review, checkpoint 6a)
    res = resolve_periods(text, COVER, event=True)
    assert res.date_range is None
    assert len(res.missing) == 1 and ".." in res.missing[0]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Quarters, halves and calendar months narrow an event range (finding 4).
        ("2024년 하반기 자사주 매입", ("2024-07-01", "2024-12-31")),
        ("2025년 3분기 유상증자", ("2025-07-01", "2025-09-30")),
        ("작년 상반기 합병", ("2025-01-01", "2025-06-30")),
        ("올해 1분기 자사주", ("2026-01-01", "2026-03-31")),
        ("Q3 2026 buyback", ("2026-07-01", "2026-09-30")),
        ("3Q25 유상증자", ("2025-07-01", "2025-09-30")),
        ("1H 2024 buyback", ("2024-01-01", "2024-06-30")),
        ("지난달 공시", ("2026-10-01", "2026-10-31")),
        ("이번 달 자사주", ("2026-11-01", "2026-11-25")),
        ("last month's buyback", ("2026-10-01", "2026-10-31")),
        ("2024년 3월부터 6월까지 자사주", ("2024-03-01", "2024-06-30")),
        # No year: the latest quarter of that name that has begun, cut at the as-of date.
        ("3분기 유상증자", ("2026-07-01", "2026-09-30")),
        ("4분기 자사주 매입", ("2026-10-01", "2026-11-25")),
    ],
)
def test_event_ranges_narrow_to_quarters_halves_and_months(text, expected):
    assert span(text) == expected


def test_event_question_keeps_an_annual_report_named_beside_the_event():
    res = resolve_periods(
        "2024년 11월 자사주 매입을 결정한 뒤, 2024년 말 사업보고서상 자기주식 수", COVER, event=True
    )
    assert res.periods == ("2024FY",)
    assert res.date_range == (date(2024, 11, 1), date(2024, 11, 30))


def test_event_range_before_the_window_is_cut_and_the_rest_reported_missing():
    res = resolve_periods("2021년부터 2023년까지 합병 결정", COVER, event=True)
    assert res.date_range == (date(2023, 1, 1), date(2023, 12, 31))
    assert res.missing == ("2021-01-01..2022-12-31",)


def test_event_range_wholly_outside_the_window_is_missing():
    res = resolve_periods("2020년 자사주 매입", COVER, event=True)
    assert res.date_range is None
    assert res.missing == ("2020-01-01..2020-12-31",)


# ---- the development set ------------------------------------------------------

# Questions whose gold `query` the resolver can't reach from the words written, with why.
# A new mismatch fails the test; so does one listed here that starts matching (remove it then).
EXPECTED_MISMATCHES = {
    "text-004": "'지금 휘말린 소송' is gold as the last two reports; the resolver takes the latest one",
    "un-002": "an out-of-scope question (buy advice) is gold with no period; the form's intent refuses first",
    "ev-007": "gold adds 2025FY to an event range; no annual report is named in the question",
    "par-003": "gold keeps the 2018-2020 gap in its `missing` text, not in `periods`; the resolver reports "
    "exactly those years missing (2021-2022 come from the 2023 report's earlier columns)",
}


def development_questions():
    return [q for q in load_testset(TESTSET) if q.set == "development"]


def mismatch(q):
    """Why a question's resolution differs from its gold query, or None when it matches.

    Follow-ups are left out by the caller: their words sit in earlier turns, and 6a.3's understand
    node resolves its standalone rewrite. The event flag stands for the form's intent (6a.3).
    """
    gold = q.query
    found = codes(q.question)
    if found != set(gold.companies):
        return f"companies {sorted(found)} != {sorted(gold.companies)}"
    res = resolve_periods(q.question, COVER, event=gold.date_range is not None)
    # Every in-corpus period resolved is gold; every gold period is resolved or reported missing.
    # In-corpus gold periods are resolved exactly; every other gold period, and nothing else, is
    # reported missing (an extra missing period would turn an answer into a partial or a refusal).
    want_missing = set(gold.periods) - COVER.periods
    got_missing = {m for m in res.missing if ".." not in m}
    if set(res.periods) != set(gold.periods) & COVER.periods or got_missing != want_missing:
        return f"periods {list(res.periods)} (missing {list(res.missing)}) != {gold.periods}"
    if gold.date_range is None and len(got_missing) != len(res.missing):
        return f"date range missing {list(res.missing)} on a question with no event range"
    if res.date_range != gold.date_range:
        got, want = res.date_range, gold.date_range
        return f"date range {got} != {want}"
    return None


def test_development_questions_resolve_to_their_gold_query():
    questions = [q for q in development_questions() if not q.turns]
    assert len(questions) >= 85
    found = {q.id: why for q in questions if (why := mismatch(q))}
    unexpected = {k: v for k, v in found.items() if k not in EXPECTED_MISMATCHES}
    fixed = sorted(set(EXPECTED_MISMATCHES) - set(found))
    assert unexpected == {}, "new mismatches:\n" + "\n".join(f"{k}: {v}" for k, v in unexpected.items())
    assert fixed == [], f"now matching, remove from EXPECTED_MISMATCHES: {fixed}"


def test_the_ambiguous_development_question_is_the_clarify_one():
    for q in development_questions():
        if q.turns:
            continue
        ambiguous = any(m.status == "ambiguous" for m in find_companies(q.question))
        assert ambiguous == (q.outcome == "clarify"), q.id


# ---- probe-driven fixes (task 6a.3; probes' tuning half, ADR 0047) ----------------


@pytest.mark.parametrize(
    ("text", "periods"),
    [
        ("작년 3분기 영업이익", ["2026Q3"]),  # pr-k2-t
        ("작년 상반기 매출", ["2026H1"]),
        ("2025년 1분기 매출", ["2026Q1"]),
    ],
)
def test_last_years_quarter_flows_come_from_this_years_report_for_that_quarter(text, periods):
    res = resolve_periods(text, COVER, prior_year_columns=True)
    assert (list(res.periods), res.missing) == (periods, ())
    assert any("prior-year columns" in n.en for n in res.notes)


def test_last_years_quarter_end_balance_stays_missing():
    """pr-b2-j: a balance at last year's Q3 end isn't in this year's Q3 report (owner, 2026-11-30)."""
    res = resolve_periods("작년 3분기 말 재고자산", COVER)
    assert (res.periods, res.missing) == ((), ("2025Q3",))


def test_a_quarter_two_years_back_has_no_report_to_borrow_from():
    res = resolve_periods("2024년 3분기 매출", COVER, prior_year_columns=True)
    assert (res.periods, res.missing) == ((), ("2024Q3",))


@pytest.mark.parametrize(
    ("text", "missing", "periods"),
    [
        ("카카오의 10년 전 매출", ["2016FY"], []),  # pr-b1-j
        ("3년 전 영업이익", [], ["2023FY"]),
        ("two years ago revenue", [], ["2024FY"]),
        ("10년전 매출", ["2016FY"], []),
    ],
)
def test_years_ago_is_a_year_not_the_latest_report(text, missing, periods):
    res = resolve_periods(text, COVER)
    assert (list(res.periods), list(res.missing)) == (periods, missing)


def test_years_ago_in_an_event_question_is_that_years_range():
    res = resolve_periods("2년 전 자사주 매입", COVER, event=True)
    assert res.date_range == (date(2024, 1, 1), date(2024, 12, 31))


def test_hyundai_alone_stays_a_group_name():
    """현대 asks back between the corpus's 현대 companies (owner, 2026-11-30); 현대차 is one company."""
    (match,) = find_companies("현대 작년 영업이익은?")
    assert match.status == "ambiguous"
    assert {c.stock_code for c in match.companies} == {"005380", "011210", "069960"}
    assert resolve_company("현대차").status == "covered"


@pytest.mark.parametrize(
    "text", ["10년 전통의 삼성전자 매출", "30년 전 창업 이후 매출 추이", "5년 전후로 비슷"]
)
def test_years_ago_words_that_name_no_year_are_not_periods(text):
    res = resolve_periods(text, COVER)
    assert res.missing == () and res.periods == ("2026Q3",)


@pytest.mark.parametrize(
    ("text", "periods"),
    [
        ("삼성전자 최근 3년 전체 매출", ("2023FY", "2024FY", "2025FY")),
        ("지난 3년 전체 배당금", ("2023FY", "2024FY", "2025FY")),
        ("삼성전자의 10년 전략은?", ("2026Q3",)),
        ("삼성전자 3년 전환사채", ("2026Q3",)),
    ],
)
def test_words_that_start_with_jeon_after_n_years_are_not_years_ago(text, periods):
    res = resolve_periods(text, COVER)
    assert (res.periods, res.missing) == (periods, ())


@pytest.mark.parametrize("text", ["3년 전에 매출은", "3년 전의 매출", "3년 전보다 매출이", "3년 전, 매출"])
def test_years_ago_followed_by_a_particle_or_a_stop_is_a_year(text):
    assert resolve_periods(text, COVER).periods == ("2023FY",)


@pytest.mark.parametrize("text", ["삼성전자 삼 년 전 매출", "이년 전 매출", "두 해 전 매출"])
def test_years_ago_in_words_no_rule_reads_asks_back_instead_of_the_latest_report(text):
    res = resolve_periods(text, COVER)
    assert res.unresolved and res.periods == ()


def test_years_ago_counts_back_from_a_year_named_before_it():
    assert resolve_periods("2025년 매출, 2년 전 대비", COVER).periods == ("2023FY", "2025FY")


def test_years_ago_onwards_is_a_span_to_the_latest_annual_report():
    assert resolve_periods("2년 전부터 매출 추이", COVER).periods == ("2024FY", "2025FY")


@pytest.mark.parametrize("text", ["올해 3분기 매출, 1년 전과 비교", "Q3 2026 revenue versus one year ago"])
def test_one_year_ago_beside_a_quarter_is_the_comparison_base(text):
    res = resolve_periods(text, COVER)
    assert res.periods == ("2026Q3",)
    assert any("a year earlier" in n.en for n in res.notes)


def test_a_long_run_of_digits_resolves_quickly():
    start = time.perf_counter()
    resolve_periods("1" * 20_000 + " 매출", COVER)
    assert time.perf_counter() - start < 0.5


# ---- read_from: which report stands in for an asked period (task 6a.6) -------------


@pytest.mark.parametrize(
    ("text", "flags", "read_from"),
    [
        ("작년 3분기 영업이익", {"prior_year_columns": True}, (("2025Q3", "2026Q3"),)),
        ("2022년 매출", {}, (("2022FY", "2023FY"),)),
        ("올해 2분기 매출", {}, (("2026Q2", "2026H1"),)),
        ("2025년 4분기 매출", {}, (("2025Q4", "2025FY"),)),
        ("2025년 하반기 매출", {}, (("2025H2", "2025FY"),)),
        ("2025년 매출", {}, ()),
    ],
)
def test_read_from_pairs_each_asked_period_with_the_report_read_for_it(text, flags, read_from):
    """`get_financials` needs the asked period: DART's structured figures keep no prior-year columns,
    so a borrowed report's own figures would be another period's numbers."""
    assert resolve_periods(text, COVER, **flags).read_from == read_from


@pytest.mark.parametrize(
    ("text", "flags", "asked"),
    [
        ("작년 3분기 영업이익", {"prior_year_columns": True}, ("2025Q3",)),
        ("2022년 매출", {}, ("2022FY",)),
        ("2022년부터 2024년까지 매출", {}, ("2022FY", "2023FY", "2024FY")),  # 2023 asked and read
        ("올해 2분기 매출", {}, ("2026Q2",)),
        ("올해 상반기와 2분기 매출", {}, ("2026Q2", "2026H1")),
        ("작년 2분기 매출", {"prior_year_columns": True}, ("2025Q2",)),  # Q2 → 2025H1 → 2026H1
        ("2025년 4분기 매출", {}, ("2025Q4",)),
        ("2025년 3분기 매출", {}, ("2025Q3",)),  # missing, still asked
        ("2024년과 2025년 매출", {}, ("2024FY", "2025FY")),
    ],
)
def test_asked_lists_the_periods_the_question_means_before_any_stand_in(text, flags, asked):
    assert resolve_periods(text, COVER, **flags).asked == asked


# ---- notes in the answer's language (checkpoint 6a-C hand run) ---------------------

NOTE_QUESTIONS = [
    "최대주주는 누구인가요?",  # no period named
    "사업보고서에서 꼽은 주요 위험",  # no year named
    "2025년 4분기 영업이익",  # a quarter inside the annual report
    "2025년 하반기 매출",  # the second half
    "올해 매출",  # this year
    "2022년 매출",  # earlier-year columns
    "2025년 매출은 전년 대비 어떻게 변했나",  # a year earlier
]


@pytest.mark.parametrize("question", NOTE_QUESTIONS)
def test_every_note_has_a_korean_wording_without_english_words(question):
    res = resolve_periods(question, COVER)
    assert res.notes, "each question here leads to a note"
    for n in res.notes:
        assert re.search(r"[가-힣]", n.ko) and not re.search(r"[a-z]{3,}", n.ko), n.ko
        assert n.text(english=True) == n.en and n.text(english=False) == n.ko


def test_an_event_question_without_a_date_says_so_in_korean():
    res = resolve_periods("유상증자 결정이 있었나요?", COVER, event=True)
    (note,) = res.notes
    assert note.ko == "날짜가 없어 2023-01-01 이후 모든 주요사항보고서를 찾았습니다"


# ---- quarters relative to today (review, checkpoint 6a) -------------------------


@pytest.mark.parametrize(
    ("text", "asked"),
    [
        ("지난 분기 매출", ("2026Q3",)),
        ("직전 분기 매출", ("2026Q3",)),
        ("최근 2개 분기 매출", ("2026Q2", "2026Q3")),
        ("the last two quarters", ("2026Q2", "2026Q3")),
        ("최근 4개 분기 영업이익", ("2025Q4", "2026Q1", "2026Q2", "2026Q3")),
        ("전분기 대비 매출", ("2026Q2", "2026Q3")),
        ("quarter on quarter revenue", ("2026Q2", "2026Q3")),
        ("3분기 매출 전분기 대비", ("2026Q2", "2026Q3")),
        ("2026년 1분기 매출 전분기 대비", ("2025Q4", "2026Q1")),
    ],
)
def test_quarters_relative_to_today_are_read_not_defaulted(text, asked):
    res = resolve_periods(text, COVER, prior_year_columns=True)
    assert res.asked == asked and res.unresolved == ()
    assert not any("no period named" in n.en for n in res.notes)


def test_quarter_on_quarter_beside_a_year_alone_is_asked_about():
    res = resolve_periods("2025년 매출 전분기 대비", COVER, prior_year_columns=True)
    assert res.unresolved == ("전분기 대비",)
