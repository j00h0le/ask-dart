"""The eval harness: test set format, quote scoring, summaries, paired comparisons, the snapshot
and the run command, on tiny hand-made data (no database)."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date

import pytest

from backend.ingest import store
from backend.ingest.corpus import snapshot_receipts
from backend.search import embed
from evals import compare, rerank_eval, run
from evals import snapshot as snapshot_module
from evals.run import (
    embed_median,
    filters_for,
    keyword_settings,
    latency,
    score_questions,
    search_text,
    split_filters,
    summaries,
)
from evals.scoring import (
    Retrieved,
    bootstrap_ci,
    normalise,
    paired,
    quote_in_chunks,
    recall_at_k,
    sign_test,
    source_rank,
    summarise_by_type,
)
from evals.snapshot import Snapshot, SnapshotFiling, build_snapshot, load_snapshot
from evals.testset import InvalidTestset, Source, load_testset, parse_question

FILING = "20260310000123"
OTHER = "20250311000456"
SAMSUNG = "00126380"


def _line(**overrides) -> dict:
    line = {
        "id": "num-001",
        "question": "삼성전자의 2025년 연결 매출액은?",
        "language": "ko",
        "type": "number",
        "set": "development",
        "outcome": "answer",
        "answer": "333조 6,059억원",
        "sources": [
            {"rcept_no": FILING, "section": ["II. 사업의 내용"], "page": None, "quote": "총 계 | 3,336,059"}
        ],
        "query": {"companies": ["005930"], "periods": ["2025FY"], "date_range": None, "basis": "연결"},
        "title_overlap": "high",
    }
    return line | overrides


# ---- test set format ---------------------------------------------------------------------


def test_a_full_line_parses_into_typed_fields():
    q = parse_question(_line(turns=[{"role": "user", "text": "매출액은?"}]), "t")

    assert q.sources == (Source(FILING, ("II. 사업의 내용",), None, "총 계 | 3,336,059"),)
    assert q.query.companies == ("005930",)
    assert q.query.periods == ("2025FY",)
    assert q.turns[0].role == "user"
    assert q.duplicate_of is None


def test_a_date_range_is_read_as_dates():
    query = {
        "companies": ["005930"],
        "periods": [],
        "date_range": ["2026-01-01", "2026-06-30"],
        "basis": None,
    }

    q = parse_question(_line(query=query), "t")

    assert q.query.date_range == (date(2026, 1, 1), date(2026, 6, 30))


def test_an_unanswerable_question_needs_no_source():
    q = parse_question(_line(type="unanswerable", outcome="refuse", sources=[]), "t")

    assert q.sources == ()


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"type": "numbers"}, "type 'numbers'"),
        ({"set": "test"}, "set 'test'"),
        ({"outcome": "answer", "sources": []}, "needs at least one source"),
        ({"language": "jp"}, "language"),
        ({"answer": ""}, "answer must be non-empty"),
        ({"extra": 1}, "unknown fields"),
        ({"sources": [{"rcept_no": "123", "section": ["x"], "page": None, "quote": "q"}]}, "rcept_no"),
        ({"sources": [{"rcept_no": FILING, "section": ["x"], "page": None, "quote": " "}]}, "quote"),
        ({"sources": [{"rcept_no": FILING, "section": [], "page": None, "quote": "q"}]}, "section"),
        ({"sources": [{"rcept_no": FILING, "section": ["x"], "page": 0, "quote": "q"}]}, "page 0"),
        (
            {"query": {"companies": ["삼성전자"], "periods": [], "date_range": None, "basis": None}},
            "not a stock code",
        ),
        (
            {"query": {"companies": [], "periods": ["FY2025"], "date_range": None, "basis": None}},
            "period 'FY2025'",
        ),
        (
            {
                "query": {
                    "companies": [],
                    "periods": [],
                    "date_range": ["2026-06-30", "2026-01-01"],
                    "basis": None,
                }
            },
            "starts after",
        ),
        (
            {
                "query": {
                    "companies": [],
                    "periods": [],
                    "date_range": ["2026-13-01", "2026-12-31"],
                    "basis": None,
                }
            },
            "date_range",
        ),
        ({"query": {"companies": [], "periods": [], "date_range": None, "basis": "consolidated"}}, "basis"),
        ({"turns": [{"role": "system", "text": "x"}]}, "role 'system'"),
    ],
)
def test_a_malformed_line_is_refused_naming_the_field(overrides, message):
    with pytest.raises(InvalidTestset, match=message):
        parse_question(_line(**overrides), "t")


def test_a_missing_field_is_named():
    line = _line()
    del line["query"]

    with pytest.raises(InvalidTestset, match=r"missing \['query'\]"):
        parse_question(line, "t")


def test_loading_a_file_checks_ids_and_duplicates(tmp_path):
    path = tmp_path / "set.jsonl"
    english = _line(
        id="num-001-en", language="en", question="Samsung's 2025 revenue?", duplicate_of="num-001"
    )
    path.write_text(f"{json.dumps(_line())}\n\n{json.dumps(english)}\n", encoding="utf-8")

    assert [q.id for q in load_testset(path)] == ["num-001", "num-001-en"]

    path.write_text(f"{json.dumps(_line())}\n{json.dumps(_line())}\n", encoding="utf-8")
    with pytest.raises(InvalidTestset, match="duplicate ids"):
        load_testset(path)

    path.write_text(json.dumps(_line(duplicate_of="nope")) + "\n", encoding="utf-8")
    with pytest.raises(InvalidTestset, match="unknown id 'nope'"):
        load_testset(path)

    path.write_text("{not json\n", encoding="utf-8")
    with pytest.raises(InvalidTestset, match="line 1: not valid JSON"):
        load_testset(path)


def test_the_optional_fields_parse_into_typed_values():
    alt = {
        "rcept_no": OTHER,
        "section": ["III. 재무에 관한 사항"],
        "page": None,
        "quote": "매출액 | 3,336,059",
    }
    source = _line()["sources"][0] | {"also": [alt]}
    q = parse_question(
        _line(
            sources=[source],
            figures=[{"label": "매출액", "value": 3336059, "unit": "억원"}],
            tags=["ds002", "no_period"],
        ),
        "t",
    )

    assert q.sources[0].also == (Source(OTHER, ("III. 재무에 관한 사항",), None, "매출액 | 3,336,059"),)
    assert q.figures[0].value == 3336059
    assert q.tags == frozenset({"ds002", "no_period"})
    assert q.title_overlap == "high"


def test_partial_and_clarify_questions_carry_what_they_need():
    partial = parse_question(_line(type="partial", outcome="partial", missing=["LG전자 매출액"]), "t")
    clarify = parse_question(
        _line(
            type="query_understanding",
            outcome="clarify",
            sources=[],
            title_overlap=None,
            clarify_options=["LG에너지솔루션", "LG화학"],
        ),
        "t",
    )

    assert partial.missing == ("LG전자 매출액",)
    assert clarify.clarify_options == ("LG에너지솔루션", "LG화학")
    assert clarify.title_overlap is None


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"title_overlap": "medium"}, "title_overlap 'medium'"),
        ({"type": "partial", "outcome": "partial"}, "missing is required for partial only"),
        ({"missing": ["x"]}, "missing is required for partial only"),
        ({"outcome": "clarify", "sources": [], "clarify_options": ["LG화학"]}, "two or more clarify_options"),
        ({"clarify_options": ["a", "b"]}, "for clarify questions only"),
        ({"figures": [{"label": "매출액", "value": "3,336,059", "unit": "억원"}]}, "figure value"),
        ({"figures": [{"label": "매출액", "value": True, "unit": "억원"}]}, "figure value"),
        ({"figures": [{"label": "매출액", "value": 1}]}, "figure is"),
        ({"tags": ["dS002"]}, "tag 'dS002'"),
        (
            {
                "sources": [
                    {
                        "rcept_no": FILING,
                        "section": ["x"],
                        "page": None,
                        "quote": "q",
                        "also": [
                            {"rcept_no": OTHER, "section": ["x"], "page": None, "quote": "q", "also": []}
                        ],
                    }
                ]
            },
            "source keys",
        ),
    ],
)
def test_malformed_optional_fields_are_refused(overrides, message):
    with pytest.raises(InvalidTestset, match=message):
        parse_question(_line(**overrides), "t")


# ---- probe and notes sets (task 6a.2a) ----------------------------------------------------

_NO_QUERY = {"companies": [], "periods": [], "date_range": None, "basis": None}


def _probe(**overrides) -> dict:
    return (
        _line(
            id="pr-001",
            set="probe",
            split="tuning",
            type="unanswerable",
            outcome="refuse",
            sources=[],
            title_overlap=None,
            question="애플의 2025년 매출은?",
            answer="애플은 다루는 기업이 아닙니다.",
            query=_NO_QUERY | {"periods": ["2025FY"], "not_covered": ["애플"]},
            tags=["uncovered_company"],
        )
        | overrides
    )


def test_a_probe_carries_its_split_and_what_the_query_cant_resolve():
    q = parse_question(
        _probe(
            query={
                "companies": [],
                "periods": [],
                "date_range": None,
                "basis": None,
                "not_covered": ["LG전자"],
                "ambiguous": {"LG": ["373220", "051910"]},
                "missing_periods": ["2026FY", "2019-01-01..2019-12-31"],
            }
        ),
        "t",
    )

    assert q.set == "probe"
    assert q.split == "tuning"
    assert q.query.not_covered == ("LG전자",)
    assert q.query.ambiguous == (("LG", ("373220", "051910")),)
    assert q.query.missing_periods == ("2026FY", "2019-01-01..2019-12-31")
    assert q.tags == frozenset({"uncovered_company"})


def test_a_locked_set_line_still_parses_with_no_probe_fields():
    q = parse_question(_line(), "t")

    assert q.split is None
    assert q.query.not_covered == ()
    assert q.query.ambiguous == ()
    assert hash(q.query)  # still usable as a key
    assert q.query.missing_periods == ()


@pytest.mark.parametrize("kind", ["grid", "find_explain", "what_why", "event_trace"])
def test_a_research_question_uses_the_test_set_format(kind):
    q = parse_question(_line(id="rs-001", set="research", type=kind), "t")

    assert (q.set, q.type) == ("research", kind)


def test_research_types_and_the_research_set_go_together():
    with pytest.raises(InvalidTestset, match="research"):
        parse_question(_line(set="research"), "t")
    with pytest.raises(InvalidTestset, match="research"):
        parse_question(_line(type="grid"), "t")


def test_a_notes_set_question_uses_the_test_set_format():
    q = parse_question(_line(id="nt-001", set="notes"), "t")

    assert q.set == "notes"
    assert q.split is None


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"split": None}, "a probe needs split"),
        ({"split": "train"}, "split 'train'"),
        ({"query": _NO_QUERY | {"not_covered": ["  "]}}, "not_covered"),
        ({"query": _NO_QUERY | {"not_covered": "애플"}}, "not_covered must be a list"),
        ({"query": _NO_QUERY | {"ambiguous": {"LG": []}}}, "candidates for 'LG'"),
        ({"query": _NO_QUERY | {"ambiguous": {"LG": ["LG화학"]}}}, "not a stock code"),
        ({"query": _NO_QUERY | {"ambiguous": ["LG"]}}, "ambiguous must be"),
        ({"query": _NO_QUERY | {"missing_periods": ["2026Q4"]}}, "missing period '2026Q4'"),
        ({"query": _NO_QUERY | {"missing_periods": ["2019-12-31..2019-01-01"]}}, "missing period"),
        ({"query": _NO_QUERY | {"extra": []}}, "query keys"),
    ],
)
def test_malformed_probe_fields_are_refused(overrides, message):
    line = _probe(**overrides)
    if line.get("split") is None:
        del line["split"]
    with pytest.raises(InvalidTestset, match=message):
        parse_question(line, "t")


def test_only_probes_carry_a_split():
    with pytest.raises(InvalidTestset, match="split is for probes only"):
        parse_question(_line(split="judging"), "t")


# ---- quote matching ----------------------------------------------------------------------


def _source(quote: str, rcept_no: str = FILING) -> Source:
    return Source(rcept_no, ("II. 사업의 내용",), None, quote)


def test_whitespace_is_collapsed_before_matching():
    assert normalise("총  계 |\n 3,336,059 ") == "총 계 | 3,336,059"
    chunk = Retrieved(FILING, 4, "| 총 계 | 총 계 |\n| 총   계 |   3,336,059 | 100.00% |")

    assert source_rank(_source("총 계 | 3,336,059"), [chunk]) == 1


def test_the_rank_is_the_first_chunk_containing_the_quote():
    retrieved = [
        Retrieved(FILING, 1, "매출액은 증가하였습니다."),
        Retrieved(FILING, 7, "당사의 매출액은 333조원입니다."),
        Retrieved(FILING, 9, "당사의 매출액은 333조원입니다. 또한"),
    ]

    assert source_rank(_source("매출액은 333조원"), retrieved) == 2


def test_the_same_text_in_another_filing_is_not_a_hit():
    retrieved = [Retrieved(OTHER, 7, "당사의 매출액은 333조원입니다.")]

    assert source_rank(_source("매출액은 333조원"), retrieved) is None


def test_a_quote_cut_by_a_chunk_split_is_found_when_both_halves_are_retrieved():
    first_half = Retrieved(FILING, 10, "환율 변동에 따른 위험은")
    second_half = Retrieved(FILING, 11, "파생상품으로 관리합니다.")
    quote = _source("위험은 파생상품으로 관리")

    assert source_rank(quote, [first_half, Retrieved(FILING, 3, "x"), second_half]) == 3
    assert source_rank(quote, [second_half, first_half]) == 2


def test_a_quote_cut_by_a_split_is_missed_when_only_one_half_is_retrieved():
    quote = _source("위험은 파생상품으로 관리")

    assert source_rank(quote, [Retrieved(FILING, 10, "환율 변동에 따른 위험은")]) is None
    # Neighbours only: chunks 10 and 12 are not consecutive.
    assert (
        source_rank(quote, [Retrieved(FILING, 10, "위험은"), Retrieved(FILING, 12, "파생상품으로 관리")])
        is None
    )


def test_a_source_is_found_through_any_of_its_alternatives():
    restated = Source(OTHER, ("III. 재무에 관한 사항",), None, "매출액 | 2,589,355")
    source = Source(FILING, ("III. 재무에 관한 사항",), None, "매출액 | 2,589,355", also=(restated,))
    retrieved = [Retrieved(FILING, 1, "x"), Retrieved(OTHER, 4, "| 매출액 | 2,589,355 | 3,022,314 |")]

    assert source_rank(source, retrieved) == 2
    assert source_rank(source, [Retrieved(FILING, 2, "| 매출액 | 2,589,355 |"), *retrieved]) == 1
    assert source_rank(source, [Retrieved(FILING, 1, "x")]) is None


def test_recall_at_k_is_the_share_of_sources_within_k():
    assert recall_at_k([1, 6, None], 5) == pytest.approx(1 / 3)
    assert recall_at_k([1, 6, None], 10) == pytest.approx(2 / 3)
    assert recall_at_k([], 5) is None


# ---- summaries and paired comparisons ----------------------------------------------------


def test_summaries_are_per_type_and_overall_and_skip_unscored_questions():
    summary = summarise_by_type([("number", 1.0), ("number", 0.0), ("text", 1.0), ("unanswerable", None)])

    assert set(summary) == {"all", "number", "text"}
    assert (summary["number"].n, summary["number"].mean) == (2, 0.5)
    assert summary["all"].n == 3
    assert summary["text"].ci_low == summary["text"].ci_high == 1.0
    assert 0.0 <= summary["number"].ci_low <= 0.5 <= summary["number"].ci_high <= 1.0


def test_the_bootstrap_is_seeded_and_refuses_no_values():
    values = [0.0, 0.5, 1.0, 1.0, 0.0]

    assert bootstrap_ci(values) == bootstrap_ci(values)
    with pytest.raises(ValueError):
        bootstrap_ci([])


def test_the_sign_test_matches_hand_computed_values():
    assert sign_test(0, 0) == 1.0
    assert sign_test(5, 0) == pytest.approx(2 / 32)
    assert sign_test(3, 3) == 1.0
    assert sign_test(9, 1) == pytest.approx(2 * 11 / 1024)


def test_a_paired_comparison_reports_per_question_differences():
    a = {"q1": 0.0, "q2": 0.5, "q3": 1.0, "q4": 1.0, "q5": None, "q6": 0.0}
    b = {"q1": 1.0, "q2": 1.0, "q3": 1.0, "q4": 0.0, "q5": None, "q7": 1.0}

    result = paired(a, b)

    assert result.n == 4
    assert result.better == ["q1", "q2"]
    assert result.worse == ["q4"]
    assert result.same == 1
    assert result.mean_difference == pytest.approx((1 + 0.5 + 0 - 1) / 4)
    assert result.ci_low <= result.mean_difference <= result.ci_high
    assert result.sign_test_p == pytest.approx(sign_test(2, 1))
    assert result.only_in_one == ["q6", "q7"]


def test_a_paired_comparison_needs_shared_questions():
    with pytest.raises(ValueError, match="share no scored questions"):
        paired({"q1": 1.0}, {"q2": 1.0})


# ---- the run command (search faked: no database) -----------------------------------------

SNAPSHOT = Snapshot(
    date(2026, 11, 25),
    (
        SnapshotFiling(
            FILING, "00126380", "005930", "삼성전자", "사업보고서 (2025.12)", "사업보고서", "2026-03-10"
        ),
        SnapshotFiling(
            OTHER, "00126380", "005930", "삼성전자", "사업보고서 (2024.12)", "사업보고서", "2025-03-11"
        ),
    ),
)


def test_a_follow_up_is_searched_with_its_earlier_user_turns():
    turns = [{"role": "user", "text": "삼성전자 매출액은?"}, {"role": "assistant", "text": "333조원입니다."}]
    q = parse_question(_line(type="follow_up", question="작년은?", turns=turns), "t")

    assert search_text(q) == "삼성전자 매출액은? 작년은?"


def test_search_is_limited_to_the_snapshot_and_the_expected_companies():
    query = {"companies": ["005930", "999999"], "periods": [], "date_range": None, "basis": None}
    q = parse_question(_line(type="partial", outcome="partial", missing=["999999 매출액"], query=query), "t")

    filters = filters_for(q, SNAPSHOT)

    assert filters.rcept_nos == (FILING, OTHER)
    assert filters.corp_codes == ("00126380",)  # 999999 is not covered: it narrows nothing


def _with_query(**query):
    base = {"companies": ["005930"], "periods": [], "date_range": None, "basis": None}
    return parse_question(_line(query={**base, **query}), "t")


def test_period_filters_narrow_regular_reports_to_the_expected_periods():
    filters = filters_for(_with_query(periods=["2025FY", "2024FY"]), SNAPSHOT, periods=True)

    assert (filters.fiscal_years, filters.periods) == ((2024, 2025), ("FY",))
    assert filters.rcept_nos == (FILING, OTHER)
    assert filters.corp_codes == ("00126380",)


def test_period_filters_narrow_event_questions_to_their_filing_dates():
    filters = filters_for(_with_query(date_range=["2023-10-01", "2023-10-31"]), SNAPSHOT, periods=True)

    assert filters.report_types == ("주요사항보고서",)
    assert (filters.filed_from, filters.filed_to) == (date(2023, 10, 1), date(2023, 10, 31))
    assert (filters.fiscal_years, filters.periods) == ((), ())


def test_a_question_with_both_a_period_and_a_date_range_keeps_the_company_filter_only():
    q = _with_query(periods=["2025FY"], date_range=["2024-11-25", "2026-11-25"])

    assert filters_for(q, SNAPSHOT, periods=True) == filters_for(q, SNAPSHOT)


def test_period_filters_change_nothing_without_a_period():
    q = _with_query()

    assert filters_for(q, SNAPSHOT, periods=True) == filters_for(q, SNAPSHOT)


def test_period_filters_are_off_by_default():
    filters = filters_for(_with_query(periods=["2025FY"]), SNAPSHOT)

    assert (filters.fiscal_years, filters.periods) == ((), ())


def test_settings_record_which_filters_the_run_used():
    assert keyword_settings()["filters"] == "snapshot filings + expected companies"
    assert keyword_settings(periods=True)["filters"] == (
        "snapshot filings + expected companies + expected periods (events: filing dates)"
    )


def test_each_question_gets_ranks_recall_and_its_top_chunks():
    found = parse_question(_line(), "t")
    refused = parse_question(_line(id="un-1", type="unanswerable", outcome="refuse", sources=[]), "t")
    calls = []

    def search(query, filters, k):
        calls.append((query, k))
        return [Retrieved(OTHER, 1, "총 계 | 3,336,059"), *[Retrieved(FILING, i, "x") for i in range(5)]] + [
            Retrieved(FILING, 9, "| 총 계 | 3,336,059 | 100% |")
        ]

    records = score_questions([found, refused], SNAPSHOT, search)

    assert calls == [(found.question, 50)]  # nothing to find for the refused question: no search
    assert records[0]["ranks"] == [7]
    assert records[0]["recall"] == {"5": 0.0, "10": 1.0, "20": 1.0, "50": 1.0}
    assert records[0]["top"][0] == f"{OTHER}#1"
    assert (records[0]["title_overlap"], records[0]["tags"]) == ("high", [])
    assert records[1]["recall"] == {"5": None, "10": None, "20": None, "50": None}
    assert len(records[0]["search_ms"]) == 1
    assert records[1]["search_ms"] == []


# ---- latency (task 4.7, S5) --------------------------------------------------------------


def test_latency_is_per_search_across_questions():
    records = [{"search_ms": [10.0, 30.0]}, {"search_ms": []}, {"search_ms": [20.0, 40.0, 1000.0]}]

    out = latency(records)

    assert out["searches"] == 5
    assert out["median_ms"] == 30.0
    assert out["max_ms"] == 1000.0
    assert out["p95_ms"] == 808.0  # inclusive: 40 + 0.8 × (1000 − 40)


def test_the_embedding_median_leaves_out_the_first_question_which_loads_the_model():
    assert embed_median([5000.0, 20.0, 30.0, 10.0]) == 20.0
    assert embed_median([5000.0]) is None
    assert embed_median([]) is None


def test_latency_of_a_run_with_no_searches_is_empty():
    assert latency([{"search_ms": []}]) == {"searches": 0, "median_ms": None, "p95_ms": None, "max_ms": None}


# ---- per-sub-question scoring (task 4.0) -------------------------------------------------

LG = "00401731"
LG_FILING = "20260312000777"
Q3_FILING = "20261114000888"
EVENT_FILING = "20260821000999"
SPLIT_SNAPSHOT = Snapshot(
    date(2026, 11, 25),
    (
        *SNAPSHOT.filings,
        SnapshotFiling(
            Q3_FILING, SAMSUNG, "005930", "삼성전자", "분기보고서 (2026.09)", "분기보고서", "2026-11-14"
        ),
        SnapshotFiling(
            EVENT_FILING,
            SAMSUNG,
            "005930",
            "삼성전자",
            "주요사항보고서(자기주식취득결정)",
            "주요사항보고서",
            "2026-08-21",
        ),
        SnapshotFiling(LG_FILING, LG, "066570", "LG전자", "사업보고서 (2025.12)", "사업보고서", "2026-03-12"),
    ),
)


def _src(rcept_no: str, quote: str = "총 계 | 3,336,059") -> dict:
    return {"rcept_no": rcept_no, "section": ["II"], "page": None, "quote": quote}


def test_snapshot_filings_know_their_period():
    periods = {f.rcept_no: f.period_key for f in SPLIT_SNAPSHOT.filings}

    assert periods[FILING] == "2025FY"
    assert periods[Q3_FILING] == "2026Q3"
    assert periods[EVENT_FILING] is None  # an event filing has a filing date, not a period


def test_split_groups_sources_by_company_and_period_with_one_filter_each():
    q = parse_question(
        _line(
            type="comparison",
            sources=[_src(FILING), _src(OTHER), _src(LG_FILING), _src(FILING, "영업이익 | 1")],
            query={
                "companies": ["005930", "066570"],
                "periods": ["2025FY", "2024FY"],
                "date_range": None,
                "basis": None,
            },
        ),
        "t",
    )

    groups = split_filters(q, SPLIT_SNAPSHOT, periods=True)

    assert [indexes for _, indexes in groups] == [[0, 3], [1], [2]]
    first, second, third = (filters for filters, _ in groups)
    assert (first.corp_codes, first.fiscal_years, first.periods) == ((SAMSUNG,), (2025,), ("FY",))
    assert (second.fiscal_years, third.corp_codes) == ((2024,), (LG,))
    assert first.rcept_nos == SPLIT_SNAPSHOT.rcept_nos


def test_split_without_periods_groups_by_company_only():
    q = parse_question(_line(sources=[_src(FILING), _src(OTHER), _src(LG_FILING)]), "t")

    groups = split_filters(q, SPLIT_SNAPSHOT)

    assert [indexes for _, indexes in groups] == [[0, 1], [2]]
    assert [(f.corp_codes, f.fiscal_years) for f, _ in groups] == [((SAMSUNG,), ()), ((LG,), ())]


def test_split_event_sources_search_event_filings_within_the_questions_dates():
    q = parse_question(
        _line(
            type="event",
            sources=[_src(EVENT_FILING), _src(Q3_FILING)],
            query={
                "companies": ["005930"],
                "periods": ["2026Q3"],
                "date_range": ["2026-01-01", "2026-11-25"],
                "basis": None,
            },
        ),
        "t",
    )

    event, quarter = (filters for filters, _ in split_filters(q, SPLIT_SNAPSHOT, periods=True))

    assert event.report_types == ("주요사항보고서",)
    assert (event.filed_from, event.filed_to) == (date(2026, 1, 1), date(2026, 11, 25))
    assert (quarter.fiscal_years, quarter.periods, quarter.report_types) == ((2026,), ("Q3",), ())


def test_split_refuses_a_source_outside_the_snapshot():
    q = parse_question(_line(sources=[_src("20990101000001")]), "t")

    with pytest.raises(ValueError, match="not in the corpus snapshot"):
        split_filters(q, SPLIT_SNAPSHOT)


def test_split_scoring_ranks_each_source_within_its_own_search():
    q = parse_question(
        _line(
            type="comparison",
            sources=[_src(FILING, "삼성 매출"), _src(LG_FILING, "LG 매출")],
            query={
                "companies": ["005930", "066570"],
                "periods": ["2025FY"],
                "date_range": None,
                "basis": None,
            },
        ),
        "t",
    )
    calls = []

    def search(query, filters, k):
        calls.append(filters.corp_codes)
        if filters.corp_codes == (SAMSUNG,):
            return [Retrieved(FILING, 0, "x"), Retrieved(FILING, 1, "삼성 매출")]
        return [Retrieved(LG_FILING, 4, "LG 매출")]

    [record] = score_questions([q], SPLIT_SNAPSHOT, search, periods=True, split=True)

    assert calls == [(SAMSUNG,), (LG,)]
    assert record["ranks"] == [2, 1]
    assert record["recall"]["5"] == 1.0
    assert record["searches"] == 2
    assert record["top"] == [f"{FILING}#0", f"{FILING}#1"]
    assert len(record["search_ms"]) == 2
    assert all(ms >= 0 for ms in record["search_ms"])


def test_settings_record_a_split_run():
    assert keyword_settings(split=True)["query_split"] == (
        "one search per company (and period, with --periods) of the expected sources; question text unchanged"
    )
    assert keyword_settings()["query_split"] is None


def test_a_split_run_is_saved_as_its_own_row(tmp_path, monkeypatch, capsys):
    code, seen = _run_main(tmp_path, monkeypatch, extra=["--periods", "--split"])

    assert code == 0
    [path] = (tmp_path / "results").glob("*_keyword_periods_split_development.json")
    assert json.loads(path.read_text(encoding="utf-8"))["questions"][0]["searches"] == 1
    assert seen["filters"].corp_codes == (SAMSUNG,)


def test_english_duplicates_are_summarised_apart_from_korean_questions():
    records = [
        {"type": "number", "language": "ko", "recall": {"5": 1.0}},
        {"type": "number", "language": "en", "recall": {"5": 0.0}},
    ]

    out = summaries(records, k_values=(5,))

    assert out["ko"]["5"]["number"]["mean"] == 1.0
    assert out["en"]["5"]["all"]["mean"] == 0.0


class FakeEmbedder:
    def embed(self, texts):
        return [[1.0] for _ in texts]


class FakeConn:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _run_main(tmp_path, monkeypatch, missing=(), extra=(), unfound=()):
    testset = tmp_path / "set.jsonl"
    testset.write_text(
        json.dumps(_line()) + "\n" + json.dumps(_line(id="held-1", set="held_out")) + "\n", encoding="utf-8"
    )
    monkeypatch.setattr(run, "load_snapshot", lambda: SNAPSHOT)
    monkeypatch.setattr(run.store, "connect", FakeConn)
    monkeypatch.setattr(run, "missing_filings", lambda conn, snapshot: list(missing))
    monkeypatch.setattr(run, "unfound_quotes", lambda conn, questions: list(unfound))
    monkeypatch.setattr(run, "corpus_size", lambda conn, snapshot: {"snapshot_chunks": 2})
    monkeypatch.setattr(run, "git_state", lambda: {"commit": "abc123", "dirty": False})
    seen = {}

    def fake_search(conn, query, filters, k):
        seen["filters"] = filters
        return [Retrieved(FILING, 0, "총 계 | 3,336,059")]

    monkeypatch.setattr(run.keyword, "search_keyword", fake_search)
    monkeypatch.setattr(run.vector, "default_embedder", lambda: FakeEmbedder())
    code = run.main(["--testset", str(testset), "--out", str(tmp_path / "results"), *extra])
    return code, seen


def test_a_period_filtered_run_is_saved_as_its_own_row(tmp_path, monkeypatch, capsys):
    code, seen = _run_main(tmp_path, monkeypatch, extra=["--periods"])

    assert code == 0
    [path] = (tmp_path / "results").glob("*_keyword_periods_development.json")
    result = json.loads(path.read_text(encoding="utf-8"))
    assert result["settings"]["filters"].endswith("+ expected periods (events: filing dates)")
    assert result["latency"]["searches"] == 1
    assert "median" in capsys.readouterr().out
    assert (seen["filters"].fiscal_years, seen["filters"].periods) == ((2025,), ("FY",))


def test_a_run_writes_a_dated_result_recording_what_produced_it(tmp_path, monkeypatch, capsys):
    code, seen = _run_main(tmp_path, monkeypatch)

    assert code == 0
    [path] = (tmp_path / "results").glob("*_keyword_development.json")
    result = json.loads(path.read_text(encoding="utf-8"))
    assert result["git"] == {"commit": "abc123", "dirty": False}
    assert result["settings"]["bm25"] == {"k1": 1.5, "b": 0.75}
    assert result["snapshot"]["as_of"] == "2026-11-25"
    assert len(result["testset"]["sha256"]) == 64
    assert [q["id"] for q in result["questions"]] == ["num-001"]  # development set only by default
    assert result["summary"]["ko"]["5"]["all"]["mean"] == 1.0
    assert seen["filters"].rcept_nos == (FILING, OTHER)
    assert "number" in capsys.readouterr().out


def test_a_run_stops_when_a_snapshot_filing_is_missing(tmp_path, monkeypatch, capsys):
    code, _ = _run_main(tmp_path, monkeypatch, missing=[FILING])

    assert code == 1
    assert "not stored" in capsys.readouterr().err
    assert not (tmp_path / "results").exists()


def test_a_run_stops_when_a_test_set_quote_is_no_longer_in_its_filing(tmp_path, monkeypatch, capsys):
    code, _ = _run_main(tmp_path, monkeypatch, unfound=[f"num-001: {FILING}"])

    assert code == 1
    assert "quotes are not in their filings" in capsys.readouterr().err
    assert not (tmp_path / "results").exists()


def test_a_quote_is_in_a_filing_alone_or_across_two_consecutive_chunks():
    chunks = ["| 매출액 | 1,000 |", "| 영업이익 |", "| 200 |"]

    assert quote_in_chunks("매출액 |  1,000", chunks)
    assert quote_in_chunks("| 영업이익 | | 200 |", chunks)
    assert not quote_in_chunks("| 매출액 | | 200 |", chunks)  # not consecutive
    assert not quote_in_chunks("순이익", [])


def test_a_run_with_no_questions_in_the_chosen_set_fails(tmp_path, capsys):
    testset = tmp_path / "set.jsonl"
    testset.write_text(json.dumps(_line()) + "\n", encoding="utf-8")

    assert run.main(["--testset", str(testset), "--set", "held_out", "--held-out-run", "step7"]) == 1
    assert "No held_out questions" in capsys.readouterr().err


# ---- the held-out set only at the step 7 and step 9 runs (review, checkpoint 6a) ----------------


def test_the_held_out_set_needs_the_run_it_is_for(tmp_path, monkeypatch, capsys):
    code, _ = _run_main(tmp_path, monkeypatch, extra=["--set", "held_out"])

    assert code == 1
    assert "--held-out-run" in capsys.readouterr().err
    assert not (tmp_path / "results").exists()


def test_a_held_out_run_records_which_step_it_is_for(tmp_path, monkeypatch):
    code, _ = _run_main(tmp_path, monkeypatch, extra=["--set", "held_out", "--held-out-run", "step7"])

    assert code == 0
    [path] = (tmp_path / "results").glob("*_keyword_held_out.json")
    result = json.loads(path.read_text(encoding="utf-8"))
    assert result["held_out_run"] == "step7"
    assert [q["id"] for q in result["questions"]] == ["held-1"]


def test_the_all_set_leaves_the_held_out_questions_out(tmp_path, monkeypatch):
    code, _ = _run_main(tmp_path, monkeypatch, extra=["--set", "all"])

    assert code == 0
    [path] = (tmp_path / "results").glob("*_keyword_all.json")
    result = json.loads(path.read_text(encoding="utf-8"))
    assert [q["id"] for q in result["questions"]] == ["num-001"]
    assert result["held_out_run"] is None


def test_held_out_run_is_only_for_the_held_out_set(tmp_path, monkeypatch, capsys):
    code, _ = _run_main(tmp_path, monkeypatch, extra=["--held-out-run", "step9"])

    assert code == 1
    assert "--set held_out" in capsys.readouterr().err


# ---- comparing two runs ------------------------------------------------------------------


def _result(recalls: dict, testset_sha: str = "t1") -> dict:
    return {
        "testset": {"sha256": testset_sha},
        "snapshot": {"sha256": "s1"},
        "questions": [{"id": q, "recall": {"10": r}} for q, r in recalls.items()],
    }


def test_two_runs_are_compared_question_by_question():
    result, warnings = compare.compare(_result({"q1": 0.0, "q2": 1.0}), _result({"q1": 1.0, "q2": 1.0}), 10)

    assert (result.n, result.better, result.same) == (2, ["q1"], 1)
    assert warnings == []
    text = compare.report(result, 10)
    assert "mean difference +0.500" in text
    assert "better: q1" in text


def test_runs_on_different_test_sets_are_compared_with_a_warning():
    _, warnings = compare.compare(_result({"q1": 0.0}), _result({"q1": 1.0}, testset_sha="t2"), 10)

    assert warnings == ["the runs used different testset; only shared question ids are compared"]


def test_an_unscored_k_is_refused():
    with pytest.raises(ValueError, match="recall@5 was not scored"):
        compare.recalls(_result({"q1": 1.0}), 5)


def test_the_compare_command_prints_the_report(tmp_path, capsys):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(json.dumps(_result({"q1": 0.0, "q2": 1.0})))
    b.write_text(json.dumps(_result({"q1": 1.0, "q2": 0.0, "q3": 1.0}, testset_sha="t2")))

    assert compare.main([str(a), str(b)]) == 0
    out = capsys.readouterr()
    assert "worse:  q2" in out.out
    assert "left out (scored in one run only): q3" in out.out
    assert "different testset" in out.err


def test_compare_can_keep_one_language_only(tmp_path, capsys):
    """Task 4.8's review: the Korean-only and English splits must come from a command."""
    a, b = _result({"q1": 0.0, "q1-en": 0.0}), _result({"q1": 1.0, "q1-en": 1.0})
    for result, path in ((a, tmp_path / "a.json"), (b, tmp_path / "b.json")):
        result["questions"][1]["language"] = "en"
        result["questions"][0]["language"] = "ko"
        path.write_text(json.dumps(result))

    korean, _ = compare.compare(a, b, 10, language="ko")
    assert (korean.n, korean.better) == (1, ["q1"])

    assert compare.main([str(tmp_path / "a.json"), str(tmp_path / "b.json"), "--language", "en"]) == 0
    assert "on 1 questions (language en)" in capsys.readouterr().out


# ---- the corpus snapshot -----------------------------------------------------------------


def test_a_snapshot_is_built_from_stored_filings_sorted_by_company():
    rows = [
        (OTHER, "00164779", "SK하이닉스", "사업보고서 (2024.12)", "사업보고서", date(2025, 3, 11)),
        (FILING, "00126380", "삼성전자", "사업보고서 (2025.12)", "사업보고서", date(2026, 3, 10)),
    ]

    snapshot = build_snapshot(rows, {"00126380": "005930", "00164779": "000660"}, date(2026, 11, 25))

    assert snapshot.rcept_nos == (OTHER, FILING)  # 000660 before 005930
    assert snapshot.corp_codes == {"000660": "00164779", "005930": "00126380"}
    assert snapshot.filings[1].filing_date == "2026-03-10"


def test_a_snapshot_refuses_unknown_companies_and_an_empty_store():
    row = (FILING, "00000000", "누구", "사업보고서 (2025.12)", "사업보고서", date(2026, 3, 10))

    with pytest.raises(ValueError, match="No stock code for 누구"):
        build_snapshot([row], {}, date(2026, 11, 25))
    with pytest.raises(ValueError, match="No filings stored"):
        build_snapshot([], {}, date(2026, 11, 25))


def test_a_snapshot_round_trips_one_filing_per_line(tmp_path):
    path = tmp_path / "corpus_snapshot.json"

    path.write_text(snapshot_module.to_json(SNAPSHOT), encoding="utf-8")

    assert load_snapshot(path) == SNAPSHOT
    assert (
        path.read_text(encoding="utf-8").count("\n") == 7
    )  # braces, as_of, list open/close, one line per filing
    assert snapshot_receipts(path) == frozenset({FILING, OTHER})  # what ingest protects


def test_writing_the_snapshot_never_overwrites_it_silently(tmp_path, monkeypatch, capsys):
    path = tmp_path / "corpus_snapshot.json"
    path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(snapshot_module, "SNAPSHOT_PATH", path)

    assert snapshot_module.main(["--as-of", "2026-11-25"]) == 1
    assert "owner's OK" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == "{}"


def test_writing_the_snapshot_uses_what_is_stored(tmp_path, monkeypatch):
    path = tmp_path / "corpus_snapshot.json"
    rows = [(FILING, "00126380", "삼성전자", "사업보고서 (2025.12)", "사업보고서", date(2026, 3, 10))]
    monkeypatch.setattr(snapshot_module, "SNAPSHOT_PATH", path)
    monkeypatch.setattr(snapshot_module.store, "connect", FakeConn)
    monkeypatch.setattr(snapshot_module, "_stored_rows", lambda conn: rows)
    monkeypatch.setattr(snapshot_module, "_stock_codes", lambda: {"00126380": "005930"})

    assert snapshot_module.main(["--as-of", "2026-11-25"]) == 0
    assert load_snapshot(path).rcept_nos == (FILING,)


# ---- integration: the committed snapshot against the local stack --------------------------


@pytest.mark.integration
def test_every_committed_snapshot_filing_is_stored():
    snapshot = load_snapshot()
    with store.connect() as conn:
        assert snapshot_module.missing_filings(conn, snapshot) == []
        size = run.corpus_size(conn, snapshot)
    assert size["snapshot_chunks"] > 0
    assert run.git_state()["commit"]


# ---- vector layer and company slices (task 4.4) ------------------------------------------


def _question(**overrides):
    return parse_question(_line(**overrides), "t")


def test_a_slice_keeps_questions_whose_sources_are_all_in_its_companies():
    other_source = {"rcept_no": "20260310000999", "section": ["II"], "page": None, "quote": "x"}
    snapshot = Snapshot(
        SNAPSHOT.as_of,
        SNAPSHOT.filings
        + (
            SnapshotFiling(
                "20260310000999",
                "00164779",
                "000660",
                "SK하이닉스",
                "사업보고서 (2025.12)",
                "사업보고서",
                "2026-03-10",
            ),
        ),
    )
    samsung_only = _question()
    mixed = _question(id="cmp-001", sources=[_line()["sources"][0], other_source])
    no_sources = _question(id="un-001", outcome="refuse", sources=[], answer="공시에 없습니다.")

    kept = run.in_companies([samsung_only, mixed, no_sources], snapshot, ("005930",))

    assert [q.id for q in kept] == ["num-001"]


def test_question_vectors_are_cached_and_the_model_loads_only_when_needed():
    loads, calls = [], []

    class Model:
        def embed(self, texts):
            calls.append(list(texts))
            return [[1.0] for _ in texts]

    def loader():
        loads.append(1)
        return Model()

    cached = run.CachedEmbedder(loader)
    assert loads == []

    assert cached.embed(["a"]) == [[1.0]]
    assert cached.embed(["a"]) == [[1.0]]
    assert (loads, calls) == ([1], [["a"]])


def test_settings_record_the_vector_layer_model_and_scan():
    settings = run.run_settings("vector", scan="hnsw", companies=("005930",))

    assert settings["layer"] == "vector"
    assert settings["bm25"] is None
    assert settings["embedding_model"] == {
        "name": "BAAI/bge-m3",
        "revision": "5617a9f61b028005a4858fdac845db406aefb181",
        "variant": "full",
        "dims": 1024,
        "skip_notes_tables": False,
    }
    assert settings["scan"]["scan"] == "hnsw"
    assert settings["companies"] == ["005930"]


def test_keyword_run_settings_match_the_keyword_settings():
    assert run.run_settings("keyword") == keyword_settings() | {"scan": None, "companies": None}


def test_a_vector_slice_run_is_saved_as_its_own_row(tmp_path, monkeypatch, capsys):
    seen = {}

    def fake_vector(conn, query, filters, k, *, embedder, scan, spec):
        seen.update(filters=filters, scan=scan)
        return [Retrieved(FILING, 0, "총 계 | 3,336,059")]

    monkeypatch.setattr(run.vector, "search_vector", fake_vector)
    code, _ = _run_main(tmp_path, monkeypatch, extra=["--layer", "vector", "--companies", "005930"])

    assert code == 0
    [path] = (tmp_path / "results").glob("*_vector_slice_development.json")
    result = json.loads(path.read_text(encoding="utf-8"))
    assert result["settings"]["layer"] == "vector"
    assert result["settings"]["companies"] == ["005930"]
    assert seen["scan"] == "hnsw"
    assert seen["filters"].corp_codes == (SAMSUNG,)
    assert result["latency"]["embed_median_ms"] is None  # one question: its embedding loads the model


def test_a_hybrid_run_whose_vector_search_fell_back_is_not_saved(tmp_path, monkeypatch, capsys):
    # task 6b.5's keyword-only fallback must not be scored as a hybrid row
    def fell_back(conn, query, filters, k, *, embedder, scan, spec):
        hits = run.hybrid.HybridHits([Retrieved(FILING, 0, "총 계 | 3,336,059")])
        hits.vector_error = "QueryCanceled: statement timeout"
        return hits

    monkeypatch.setattr(run.hybrid, "search_hybrid", fell_back)
    code, _ = _run_main(tmp_path, monkeypatch, extra=["--layer", "hybrid"])

    assert code == 1
    assert not list((tmp_path / "results").glob("*.json"))
    assert "keyword only" in capsys.readouterr().err


def test_an_exact_scan_run_is_saved_as_its_own_row(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(run.vector, "search_vector", lambda conn, q, f, k, *, embedder, scan, spec: [])
    code, _ = _run_main(tmp_path, monkeypatch, extra=["--layer", "vector", "--scan", "exact"])

    assert code == 0
    [path] = (tmp_path / "results").glob("*_vector_exact_development.json")
    assert json.loads(path.read_text(encoding="utf-8"))["settings"]["scan"] == {"scan": "exact"}


def test_a_slice_with_a_company_outside_the_snapshot_fails(tmp_path, monkeypatch, capsys):
    code, _ = _run_main(tmp_path, monkeypatch, extra=["--companies", "999999"])

    assert code == 1
    assert "not in the corpus snapshot" in capsys.readouterr().err


# ---- hybrid layer (task 4.5) ---------------------------------------------------------------


def test_settings_record_the_hybrid_layer_with_bm25_model_scan_and_rrf():
    settings = run.run_settings("hybrid", companies=("005930",))

    assert settings["layer"] == "hybrid"
    assert settings["bm25"] == {"k1": 1.5, "b": 0.75}
    assert settings["embedding_model"]["name"] == "BAAI/bge-m3"
    assert settings["scan"] == {
        "scan": "hnsw",
        "iterative_scan": "relaxed_order",
        "ef_search": 1000,
        "max_scan_tuples": 20000,
        "fallback": "exact scan when fewer than k rows come back",
    }
    assert settings["fusion"] == {
        "method": "rrf",
        "k": 40,
        "weights": {"keyword": 1.0, "vector": 2.0},
        "depth_per_layer": 100,
    }


def test_keyword_and_vector_settings_record_no_fusion():
    assert run.run_settings("keyword")["fusion"] is None
    assert run.run_settings("vector")["fusion"] is None


def test_a_hybrid_slice_run_is_saved_as_its_own_row(tmp_path, monkeypatch, capsys):
    seen = {}

    def fake_hybrid(conn, query, filters, k, *, embedder, scan, spec):
        seen.update(filters=filters, scan=scan, k=k)
        return [Retrieved(FILING, 0, "총 계 | 3,336,059")]

    monkeypatch.setattr(run.hybrid, "search_hybrid", fake_hybrid)
    code, _ = _run_main(tmp_path, monkeypatch, extra=["--layer", "hybrid", "--companies", "005930"])

    assert code == 0
    [path] = (tmp_path / "results").glob("*_hybrid_slice_development.json")
    result = json.loads(path.read_text(encoding="utf-8"))
    assert result["settings"]["layer"] == "hybrid"
    assert (seen["scan"], seen["k"]) == ("hnsw", 50)
    assert seen["filters"].corp_codes == (SAMSUNG,)


@pytest.mark.parametrize(
    ("variant", "stored", "skip"),
    [("full", "full", False), ("labels", "labels", False), ("no-notes", "full", True)],
)
def test_run_settings_record_the_table_variant(variant, stored, skip):
    model = run.run_settings("hybrid", variant=variant)["embedding_model"]
    assert (model["variant"], model["skip_notes_tables"]) == (stored, skip)
    assert run.spec_for(variant) == replace(embed.ACTIVE, variant=stored, skip_notes_tables=skip)


def test_an_unknown_variant_is_refused():
    with pytest.raises(ValueError, match="variant"):
        run.spec_for("numbers")


def test_a_variant_run_searches_that_variant_and_is_saved_as_its_own_row(tmp_path, monkeypatch, capsys):
    seen = {}

    def fake_hybrid(conn, query, filters, k, *, embedder, scan, spec):
        seen.update(spec=spec, scan=scan)
        return [Retrieved(FILING, 0, "총 계 | 3,336,059")]

    monkeypatch.setattr(run.hybrid, "search_hybrid", fake_hybrid)
    code, _ = _run_main(
        tmp_path,
        monkeypatch,
        extra=["--layer", "hybrid", "--variant", "labels", "--scan", "exact", "--companies", "005930"],
    )

    assert code == 0
    [path] = (tmp_path / "results").glob("*_hybrid_exact_labels_slice_development.json")
    result = json.loads(path.read_text(encoding="utf-8"))
    assert result["settings"]["embedding_model"]["variant"] == "labels"
    assert (seen["spec"].variant, seen["scan"]) == ("labels", "exact")


# ---- searching with cached query rewrites (task 4.9) -----------------------------------------


def _rewrite_file(tmp_path, queries=("연결 매출액", "매출 실적")):
    from evals import rewrite
    from evals.testset import parse_question

    path = tmp_path / "rw.jsonl"
    q = parse_question(_line(), "t")
    line = {
        "id": "num-001",
        "question_sha256": rewrite.question_sha256(q),
        "prompt_version": rewrite.PROMPT_VERSION,
        "model": "claude-opus-5-5",
        "served_by": "claude-opus-5-5",
        "queries": list(queries),
        "cost_usd": 0.01,
    }
    path.write_text(json.dumps(line, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def test_a_rewrite_run_searches_each_query_and_records_the_rewrite_file(tmp_path, monkeypatch, capsys):
    searched = []

    def fake_hybrid(conn, query, filters, k, *, embedder, scan, spec):
        searched.append((query, k))
        return [Retrieved(FILING, 0, "총 계 | 3,336,059")]

    monkeypatch.setattr(run.hybrid, "search_hybrid", fake_hybrid)
    path = _rewrite_file(tmp_path)
    code, _ = _run_main(tmp_path, monkeypatch, extra=["--layer", "hybrid", "--rewrites", str(path)])

    assert code == 0
    assert searched == [("연결 매출액", 100), ("매출 실적", 100)]  # the question itself is not searched
    [saved] = (tmp_path / "results").glob("*_hybrid_rewrites_development.json")
    rewrites = json.loads(saved.read_text(encoding="utf-8"))["settings"]["rewrites"]
    assert rewrites["model"] == "claude-opus-5-5"
    assert rewrites["served_by_fallback"] == 0
    assert rewrites["with_question"] is False
    assert len(rewrites["sha256"]) == 64


def test_the_rewrite_control_also_searches_the_question(tmp_path, monkeypatch, capsys):
    searched = []

    def fake_hybrid(conn, query, filters, k, *, embedder, scan, spec):
        searched.append(query)
        return []

    monkeypatch.setattr(run.hybrid, "search_hybrid", fake_hybrid)
    path = _rewrite_file(tmp_path, queries=("연결 매출액",))
    code, _ = _run_main(
        tmp_path, monkeypatch, extra=["--layer", "hybrid", "--rewrites", str(path), "--with-question"]
    )

    assert code == 0
    assert searched == [_line()["question"], "연결 매출액"]
    assert list((tmp_path / "results").glob("*_hybrid_rewrites-q_development.json"))


def test_a_rewrite_file_missing_a_question_stops_the_run(tmp_path, monkeypatch, capsys):
    path = tmp_path / "empty.jsonl"
    path.write_text("", encoding="utf-8")
    code, _ = _run_main(tmp_path, monkeypatch, extra=["--layer", "hybrid", "--rewrites", str(path)])
    assert code == 1
    assert "rewrites" in capsys.readouterr().err


def test_git_state_ignores_saved_results_but_not_other_changes(tmp_path, monkeypatch):
    import subprocess

    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / "evals" / "results").mkdir(parents=True)
    (tmp_path / "code.py").write_text("x = 1\n")
    git("add", "code.py")
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "init")
    monkeypatch.setattr(run, "REPO_ROOT", tmp_path)

    (tmp_path / "evals" / "results" / "2026-01-01T000000_keyword_development.json").write_text("{}")
    assert run.git_state()["dirty"] is False  # a run's own saved result doesn't mark the next run

    (tmp_path / "new.py").write_text("y = 2\n")
    assert run.git_state()["dirty"] is True  # an untracked source file still does
    (tmp_path / "new.py").unlink()

    (tmp_path / "code.py").write_text("x = 2\n")
    assert run.git_state()["dirty"] is True


# ---- reranking the pool (task 5.2) -----------------------------------------------------------


def _chunk(i: int, content: str = "x"):
    from tests.test_hybrid import hit

    return replace(hit(i), rcept_no=FILING, chunk_index=i, content=content, header=f"[h{i}]")


class ScoreByContent:
    """A fake reranker: scores the quote's chunk highest; records each query; can fail."""

    id = "fake/scorer"

    def __init__(self, fail: bool = False):
        self.fail = fail
        self.queries: list[str] = []

    def score(self, query, documents):
        from backend.search.rerank import Scored

        self.queries.append(query)
        if self.fail:
            raise ValueError("no score for documents [0]")
        return Scored([1.0 if "3,336,059" in d else 0.0 for d in documents], "fake-1", 10 * len(documents))


def test_reranking_reorders_the_top_depth_and_leaves_the_rest_of_the_pool_in_place():
    found = parse_question(_line(), "t")
    pool = [_chunk(i) for i in range(60)]
    pool[54] = _chunk(54, "| 총 계 | 3,336,059 |")  # past depth 50: the reranker never sees it
    pool[7] = _chunk(7, "총 계 | 3,336,059")
    reranker = ScoreByContent()

    records = score_questions(
        [found],
        SNAPSHOT,
        lambda q, f, k: pool,
        run.RERANK_K_VALUES,
        reorder=rerank_eval.Reorder(reranker, 50),
    )

    assert records[0]["ranks"] == [1]  # chunk 7 moved from rank 8 to 1
    assert records[0]["recall"]["100"] == 1.0
    assert reranker.queries == [found.question]  # the question text, not a rewrite
    assert len(records[0]["rerank_ms"]) == 1
    assert records[0]["rerank_fallbacks"] == 0
    assert len(records[0]["search_ms"]) == 1  # the search timed apart from the rerank


def test_a_rerank_failure_keeps_the_pool_order_and_is_counted():
    found = parse_question(_line(), "t")
    pool = [_chunk(i) for i in range(10)]
    pool[7] = _chunk(7, "총 계 | 3,336,059")
    reorder = rerank_eval.Reorder(ScoreByContent(fail=True), 50)

    [record] = score_questions([found], SNAPSHOT, lambda q, f, k: pool, reorder=reorder)

    assert record["ranks"] == [8]
    assert record["rerank_fallbacks"] == 1
    assert reorder.settings()["fallbacks"] == 1
    assert reorder.settings()["fallback_errors"] == {"ValueError": 1}


def test_rerank_latency_and_fallbacks_are_summed_across_the_run():
    records = [{"rerank_ms": [300.0, 500.0], "rerank_fallbacks": 1}, {"rerank_ms": [], "rerank_fallbacks": 0}]

    out = run.rerank_latency(records)

    assert (out["calls"], out["fallbacks"], out["median_ms"], out["max_ms"]) == (2, 1, 400.0, 500.0)
    assert run.rerank_latency([{"search_ms": []}])["calls"] == 0


def _rerank_main(tmp_path, monkeypatch, extra, reranker=None):
    reranker = reranker or ScoreByContent()

    def fake_hybrid(conn, query, filters, k, *, embedder, scan, spec):
        return [_chunk(i) for i in range(3)] + [_chunk(3, "총 계 | 3,336,059")]

    monkeypatch.setattr(run.hybrid, "search_hybrid", fake_hybrid)
    monkeypatch.setattr(run.rerank.VoyageReranker, "from_env", classmethod(lambda cls: reranker))
    monkeypatch.setattr(rerank_eval, "RETRY_WAIT_S", 0.0)
    code, _ = _run_main(tmp_path, monkeypatch, extra=extra)
    return code, reranker


def test_a_rerank_run_records_the_reranker_and_is_saved_as_its_own_row(tmp_path, monkeypatch, capsys):
    code, _ = _rerank_main(tmp_path, monkeypatch, ["--layer", "hybrid", "--rerank"])

    assert code == 0
    [path] = (tmp_path / "results").glob("*_hybrid_rerank_development.json")
    result = json.loads(path.read_text(encoding="utf-8"))
    settings = result["settings"]["reranker"]
    assert settings["id"] == "fake/scorer"
    assert (settings["depth"], settings["timeout_s"], settings["fallbacks"]) == (50, 2.0, 0)
    assert settings["served_models"] == ["fake-1"]
    assert settings["total_tokens"] == 40
    assert settings["instruction"].startswith("Rank passages from Korean company filings")
    assert result["settings"]["k"] == [5, 10, 20, 50, 100]
    assert result["questions"][0]["ranks"] == [1]
    assert result["latency"]["rerank"]["calls"] == 1
    assert "rerank" in capsys.readouterr().out


def test_a_rerank_run_over_rewrites_reranks_against_the_question_text(tmp_path, monkeypatch, capsys):
    path = _rewrite_file(tmp_path)
    code, reranker = _rerank_main(
        tmp_path,
        monkeypatch,
        ["--layer", "hybrid", "--rewrites", str(path), "--rerank", "--rerank-depth", "100"],
    )

    assert code == 0
    assert reranker.queries == [_line()["question"]]
    [saved] = (tmp_path / "results").glob("*_hybrid_rewrites_rerank100_development.json")
    assert json.loads(saved.read_text(encoding="utf-8"))["settings"]["reranker"]["depth"] == 100


def test_rerank_fallbacks_are_reported_on_stderr(tmp_path, monkeypatch, capsys):
    code, _ = _rerank_main(
        tmp_path, monkeypatch, ["--layer", "hybrid", "--rerank"], ScoreByContent(fail=True)
    )

    assert code == 0
    assert "1 of 1 rerank calls fell back" in capsys.readouterr().err


# ---- the provisional cutoff (task 5.4) -------------------------------------------------------


def test_each_search_records_its_expected_sources_ranks_scores_and_its_top_5_scores():
    found = parse_question(_line(), "t")
    pool = [_chunk(i) for i in range(60)]
    pool[7] = _chunk(7, "총 계 | 3,336,059")

    [record] = score_questions(
        [found], SNAPSHOT, lambda q, f, k: pool, reorder=rerank_eval.Reorder(ScoreByContent(), 50)
    )

    assert record["rerank_scores"] == [
        {"ranks": [1], "expected": [1.0], "top5": [1.0, 0.0, 0.0, 0.0, 0.0], "fallback": False}
    ]


def test_an_expected_source_past_the_reranked_depth_has_no_score():
    found = parse_question(_line(), "t")
    pool = [_chunk(i) for i in range(60)]
    pool[54] = _chunk(54, "총 계 | 3,336,059")

    [record] = score_questions(
        [found], SNAPSHOT, lambda q, f, k: pool, reorder=rerank_eval.Reorder(ScoreByContent(), 50)
    )

    assert record["rerank_scores"][0]["ranks"] == [55]
    assert record["rerank_scores"][0]["expected"] == [None]


def test_a_fallback_search_is_flagged_and_unscored():
    found = parse_question(_line(), "t")
    pool = [_chunk(i) for i in range(10)]
    pool[3] = _chunk(3, "총 계 | 3,336,059")

    [record] = score_questions(
        [found], SNAPSHOT, lambda q, f, k: pool, reorder=rerank_eval.Reorder(ScoreByContent(fail=True), 50)
    )

    assert record["rerank_scores"] == [
        {"ranks": [4], "expected": [None], "top5": [None] * 5, "fallback": True}
    ]


def test_split_searches_each_record_their_own_sources_scores():
    q = parse_question(
        _line(
            type="comparison",
            sources=[_src(FILING, "삼성 매출"), _src(LG_FILING, "LG 매출")],
            query={
                "companies": ["005930", "066570"],
                "periods": ["2025FY"],
                "date_range": None,
                "basis": None,
            },
        ),
        "t",
    )

    def search(query, filters, k):
        if filters.corp_codes == (SAMSUNG,):
            return [_chunk(0, "x"), replace(_chunk(1), content="삼성 매출")]
        return [replace(_chunk(4), rcept_no=LG_FILING, content="LG 매출")]

    class ByLength:
        id = "fake/len"

        def score(self, query, documents):
            from backend.search.rerank import Scored

            return Scored([len(d) / 100 for d in documents], None, None)

    [record] = score_questions(
        [q], SPLIT_SNAPSHOT, search, periods=True, split=True, reorder=rerank_eval.Reorder(ByLength(), 50)
    )

    assert [(s["ranks"], s["expected"]) for s in record["rerank_scores"]] == [([1], [0.1]), ([1], [0.1])]


def _search(ranks, expected, top5=(0.9, 0.5, 0.4, 0.3, 0.2), fallback=False):
    return {"ranks": list(ranks), "expected": list(expected), "top5": list(top5), "fallback": fallback}


def _scored(language, *searches, id="q"):
    return {"id": id, "language": language, "sources": 1, "rerank_scores": list(searches)}


def test_the_cutoff_is_set_on_sub_questions_with_an_expected_source_in_the_top_5():
    records = [
        _scored("ko", _search([1, 3], [0.9, 0.2])),  # best in the top 5: 0.9
        _scored("ko", _search([2], [0.6]), _search([4], [0.4])),
        _scored("ko", _search([8], [0.7])),  # past the top 5: lost by k, not by the cutoff
        _scored("ko", _search([None], [None])),  # never reached the reranker: recall
        _scored("ko", _search([1], [0.3], fallback=True)),  # unscored: left out
        _scored("en", _search([1], [0.5])),
        {"id": "un-001", "language": "ko", "sources": 0, "rerank_scores": []},
    ]

    report = rerank_eval.cutoff_report(records, keep=0.6)

    ko = report["ko"]
    assert (ko["sub_questions"], ko["fallbacks_left_out"]) == (5, 1)
    assert (ko["outside_depth"], ko["past_top_k"], ko["in_top_k"]) == (1, 1, 3)
    assert ko["cutoff"] == 0.6  # 2 of the 3 in the top 5 keep an expected source
    assert (ko["kept"], ko["allowed_below"]) == (2, 1)
    assert ko["kept_of_answerable"] == 0.4  # 2 of the 5 scored sub-questions, whatever their rank
    assert ko["best_expected"]["min"] == 0.4 and ko["best_expected"]["median"] == 0.6
    assert ko["top5_below_cutoff"] == {"passages": 25, "below": 20}
    assert report["en"]["cutoff"] == 0.5
    assert (report["keep"], report["top_k"]) == (0.6, 5)
    assert report["row_cutoff"] == 0.6  # the Korean value, rounded down
    assert report["no_source_questions"] == ["un-001"]


def test_rank_5_is_in_the_top_5_and_rank_6_is_not():
    records = [_scored("ko", _search([5], [0.7])), _scored("ko", _search([6], [0.9]))]

    ko = rerank_eval.cutoff_report(records, keep=1.0)["ko"]

    assert (ko["in_top_k"], ko["past_top_k"], ko["cutoff"]) == (1, 1, 0.7)


def test_a_top_5_passage_scoring_exactly_the_cutoff_passes_the_evidence_check():
    records = [
        _scored("ko", _search([1], [0.8], top5=(0.8, 0.1, 0.1, 0.1, 0.1))),
        _scored("ko", _search([7], [0.9], top5=(0.8, 0.1, 0.1, 0.1, 0.1))),
    ]

    ko = rerank_eval.cutoff_report(records, keep=1.0)["ko"]

    assert ko["cutoff"] == 0.8
    assert ko["evidence_check"] == {"fails": 0, "passes_without_evidence": 1}


def test_all_sources_kept_counts_sub_questions_whose_every_expected_source_clears_the_cutoff():
    records = [
        _scored("ko", _search([1, 2], [0.95, 0.9])),
        _scored("ko", _search([1, 2], [0.9, 0.1])),  # one source under the cutoff: a partial answer
        _scored("ko", _search([1, 9], [0.9, 0.95])),  # one past the top 5
    ]

    ko = rerank_eval.cutoff_report(records, keep=1.0)["ko"]

    assert ko["cutoff"] == 0.9
    assert ko["all_sources_kept"] == 1


def test_the_row_cutoff_is_rounded_down_so_a_copied_value_keeps_its_sub_questions():
    report = rerank_eval.cutoff_report([_scored("ko", _search([1], [0.123456789]))], keep=1.0)

    assert report["row_cutoff"] == 0.1234


def test_rounding_down_never_lands_above_the_cutoff():
    x = 0.45599999999999996  # x * 10_000 rounds up to a whole number in floating point

    assert rerank_eval.round_down(x) <= x
    assert rerank_eval.round_down(0.5) == 0.5


def test_the_evidence_check_view_counts_searches_no_top_5_passage_clears_and_passes_without_evidence():
    records = [
        _scored("ko", _search([1], [0.9], top5=(0.9, 0.2, 0.1, 0.1, 0.1))),  # passes with evidence
        _scored("ko", _search([2], [0.8], top5=(0.95, 0.8, 0.1, 0.1, 0.1))),  # passes with evidence
        _scored("ko", _search([3], [0.1], top5=(0.85, 0.5, 0.1, 0.1, 0.1))),  # passes on another passage
        _scored(
            "ko", _search([7], [0.6], top5=(0.4, 0.3, 0.2, 0.1, 0.1))
        ),  # nothing clears: a retry or refusal
    ]

    ko = rerank_eval.cutoff_report(records, keep=0.6)["ko"]

    assert ko["cutoff"] == 0.8
    assert ko["evidence_check"] == {"fails": 1, "passes_without_evidence": 1}


def test_no_sub_question_in_the_top_5_leaves_the_cutoff_unset():
    report = rerank_eval.cutoff_report([_scored("ko", _search([7], [0.5]))])

    assert report["ko"]["cutoff"] is None
    assert report["ko"]["best_expected"] is None
    assert report["row_cutoff"] is None
    assert report["en"] is None


def test_print_cutoff_says_when_no_cutoff_is_set(capsys):
    rerank_eval.print_cutoff(rerank_eval.cutoff_report([_scored("ko", _search([7], [0.5]))]))

    out = capsys.readouterr().out
    assert (
        "Provisional cutoff (ko): not set (0 of 1 sub-questions have an expected source in the top 5)" in out
    )


def test_the_cutoff_report_is_none_without_a_rerank():
    assert rerank_eval.cutoff_report([{"id": "q", "language": "ko", "sources": 1, "search_ms": []}]) is None


def test_a_split_rerank_run_saves_and_prints_the_cutoff_report(tmp_path, monkeypatch, capsys):
    code, _ = _rerank_main(tmp_path, monkeypatch, ["--layer", "hybrid", "--rerank", "--split"])

    assert code == 0
    [path] = (tmp_path / "results").glob("*_hybrid_rerank_split_development.json")
    report = json.loads(path.read_text(encoding="utf-8"))["cutoff"]
    assert report["ko"]["cutoff"] == 1.0
    assert report["provisional"].startswith("tied to the reranker instruction")
    assert "Provisional cutoff (ko, 95% of 1 sub-questions with an expected source in the top 5): 1.0" in (
        capsys.readouterr().out
    )


def test_a_rerank_run_without_split_has_no_cutoff_report(tmp_path, monkeypatch, capsys):
    code, _ = _rerank_main(tmp_path, monkeypatch, ["--layer", "hybrid", "--rerank"])

    assert code == 0
    [path] = (tmp_path / "results").glob("*_hybrid_rerank_development.json")
    assert json.loads(path.read_text(encoding="utf-8"))["cutoff"] is None


def test_rerank_needs_the_hybrid_layer(tmp_path, monkeypatch, capsys):
    code, _ = _run_main(tmp_path, monkeypatch, extra=["--rerank"])

    assert code == 1
    assert "--rerank needs --layer hybrid" in capsys.readouterr().err


def test_rerank_without_a_key_stops_before_searching(tmp_path, monkeypatch, capsys):
    def no_key(cls):
        raise RuntimeError("VOYAGE_API_KEY is not set in .env")

    monkeypatch.setattr(run.rerank.VoyageReranker, "from_env", classmethod(no_key))
    code, seen = _run_main(tmp_path, monkeypatch, extra=["--layer", "hybrid", "--rerank"])

    assert code == 1
    assert "VOYAGE_API_KEY" in capsys.readouterr().err
    assert seen == {}


# ---- near-duplicates in the top 10 (task 5.3, SPEC §15 item 6) --------------------------------


def test_a_slot_repeating_an_earlier_chunk_from_another_filing_of_the_company_is_a_near_duplicate():
    company = {FILING: SAMSUNG, OTHER: SAMSUNG, "20260101000009": "00164779"}
    retrieved = [
        Retrieved(FILING, 0, "사업의 개요  본문"),
        Retrieved(OTHER, 4, "사업의 개요 본문"),  # same text, whitespace aside, another filing: counts
        Retrieved(FILING, 1, "사업의 개요 본문"),  # repeats within an already-seen filing pair: counts
        Retrieved("20260101000009", 2, "사업의 개요 본문"),  # another company: doesn't
        Retrieved(FILING, 3, "다른 본문"),
    ]

    assert run.duplicate_slots(retrieved, company) == 2


def test_only_the_top_10_are_counted():
    company = {FILING: SAMSUNG, OTHER: SAMSUNG}
    retrieved = [Retrieved(FILING, i, f"본문 {i}") for i in range(10)] + [Retrieved(OTHER, 0, "본문 0")]

    assert run.duplicate_slots(retrieved, company) == 0


def test_near_duplicates_are_recorded_per_search_and_summed_over_korean_questions():
    found = parse_question(_line(), "t")
    pool = [Retrieved(FILING, 0, "총 계 | 3,336,059"), Retrieved(OTHER, 0, "총 계 | 3,336,059")]
    records = score_questions([found], SNAPSHOT, lambda q, f, k: pool)

    assert records[0]["dup_top10"] == [1]
    assert run.near_duplicates(records) == {"slots": 2, "duplicates": 1, "questions": 1, "with_duplicates": 1}


def test_the_eval_retries_a_failed_rerank_call_and_counts_first_try_fallbacks():
    class FailsOnce(ScoreByContent):
        def score(self, query, documents):
            self.fail = len(self.queries) == 0
            return super().score(query, documents)

    found = parse_question(_line(), "t")
    pool = [_chunk(i) for i in range(10)]
    pool[7] = _chunk(7, "총 계 | 3,336,059")
    waits = []
    reorder = rerank_eval.Reorder(FailsOnce(), 50, retries=3, sleep=waits.append)

    [record] = score_questions([found], SNAPSHOT, lambda q, f, k: pool, reorder=reorder)

    assert record["ranks"] == [1]  # reranked on the retry
    assert record["rerank_fallbacks"] == 0
    assert waits == [rerank_eval.RETRY_WAIT_S]
    settings = reorder.settings()
    # the request path's one retry (ADR 0048) sits inside each try; the eval's retries come on top
    assert (settings["retries"], settings["eval_retries"]) == (1, 3)
    assert (settings["first_try_fallbacks"], settings["fallbacks"]) == (1, 0)
    assert settings["request_path_retries"] == 0
    assert settings["first_try_errors"] == {"ValueError": 1}


def test_the_eval_counts_calls_the_request_paths_own_retry_served():
    from dataclasses import replace as _replace

    class RetriedOnce(ScoreByContent):
        def score(self, query, documents):
            return _replace(super().score(query, documents), retried=True)

    reorder = rerank_eval.Reorder(RetriedOnce(), 50)

    reorder("q", [_chunk(0), _chunk(1)])

    settings = reorder.settings()
    assert (settings["request_path_retries"], settings["first_try_fallbacks"]) == (1, 0)


def test_a_call_that_fails_every_retry_falls_back():
    waits = []
    reorder = rerank_eval.Reorder(ScoreByContent(fail=True), 50, retries=2, sleep=waits.append)

    out = reorder("q", [_chunk(0), _chunk(1)])

    assert [r.chunk_index for r in out] == [0, 1]
    assert waits == [rerank_eval.RETRY_WAIT_S, 2 * rerank_eval.RETRY_WAIT_S]
    assert reorder.settings()["fallbacks"] == 1
