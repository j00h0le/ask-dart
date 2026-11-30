"""The eval's resolved-filter mode (task 6a.4): recall with the pipeline's own targets and queries, read
from a cached understand run (no model calls, no database)."""

from __future__ import annotations

import json
from datetime import date

import pytest

from backend.search.keyword import SearchFilters
from evals import resolved
from evals.run import score_questions
from evals.testset import parse_question
from tests.test_evals import (
    EVENT_FILING,
    FILING,
    LG,
    LG_FILING,
    Q3_FILING,
    SAMSUNG,
    SPLIT_SNAPSHOT,
    ScoreByContent,
    _chunk,
    _line,
    _src,
)
from tests.test_hybrid import hit


def record(**changes) -> dict:
    base = {
        "id": "num-001",
        "set": "development",
        "decision": "proceed",
        "resolved": {
            "question": "삼성전자 2025년 매출액은?",
            "companies": ["005930"],
            "periods": ["2025FY"],
            "date_range": None,
            "basis": "연결",
            "queries": ["매출액", "수익의 구성"],
        },
        "form": {"basis": None},
        "model": "claude-haiku-5-5",
        "fallback_used": False,
    }
    for key, value in changes.items():
        if key in base["resolved"]:
            base["resolved"][key] = value
        else:
            base[key] = value
    return base


def question(sources, **changes):
    return parse_question(_line(sources=sources, **changes), "t")


def test_each_target_searches_with_the_standalone_question_and_scores_the_sources_it_covers():
    q = question([_src(FILING), _src(LG_FILING)])
    r = record(companies=["005930", "066570"])

    text, queries, groups = resolved.resolved_groups(q, SPLIT_SNAPSHOT, r)

    assert (text, queries) == (
        "삼성전자 2025년 매출액은?",
        ("삼성전자 2025년 매출액은?", "매출액", "수익의 구성"),
    )
    assert [(f.corp_codes, f.fiscal_years, f.periods, idx) for f, idx in groups] == [
        ((SAMSUNG,), (2025,), ("FY",), [0]),
        ((LG,), (2025,), ("FY",), [1]),
    ]
    assert all(f.rcept_nos == SPLIT_SNAPSHOT.rcept_nos for f, _ in groups)


def test_a_source_no_target_covers_is_left_unscored():
    q = question([_src(FILING), _src(Q3_FILING)])

    _, _, groups = resolved.resolved_groups(q, SPLIT_SNAPSHOT, record(periods=["2025FY"]))

    assert [idx for _, idx in groups] == [[0]]  # the 2026Q3 source was never searched: a miss


def test_a_target_covering_no_source_still_runs():
    q = question([_src(FILING)])

    _, _, groups = resolved.resolved_groups(q, SPLIT_SNAPSHOT, record(periods=["2024FY", "2025FY"]))

    assert [idx for _, idx in groups] == [[], [0]]


def test_an_event_range_covers_event_filings_filed_in_it():
    q = question([_src(EVENT_FILING)], type="event")
    r = record(periods=[], date_range=["2026-08-01", "2026-08-31"])

    _, _, groups = resolved.resolved_groups(q, SPLIT_SNAPSHOT, r)

    [(f, idx)] = groups
    assert (f.report_types, f.filed_from, f.filed_to, idx) == (
        ("주요사항보고서",),
        date(2026, 8, 1),
        date(2026, 8, 31),
        [0],
    )


def test_an_event_filed_outside_the_range_is_not_covered():
    q = question([_src(EVENT_FILING)], type="event")

    _, _, groups = resolved.resolved_groups(
        q, SPLIT_SNAPSHOT, record(periods=[], date_range=["2026-01-01", "2026-03-31"])
    )

    assert [idx for _, idx in groups] == [[]]


def test_a_written_basis_filters_and_the_default_does_not():
    q = question([_src(FILING)])

    _, _, [(default, _)] = resolved.resolved_groups(q, SPLIT_SNAPSHOT, record())
    _, _, [(written, _)] = resolved.resolved_groups(q, SPLIT_SNAPSHOT, record(form={"basis": "별도"}))

    assert (default.basis, written.basis) == (None, "별도")


def test_a_question_the_understand_node_did_not_proceed_on_is_not_searched():
    q = question([_src(FILING)])

    assert resolved.resolved_groups(q, SPLIT_SNAPSHOT, record(decision="ask_back"))[2] == []


def test_a_resolved_company_outside_the_snapshot_is_searched_nowhere():
    q = question([_src(FILING)])

    _, _, groups = resolved.resolved_groups(q, SPLIT_SNAPSHOT, record(companies=["999999", "005930"]))

    assert [f.corp_codes for f, _ in groups] == [(SAMSUNG,)]


def test_the_pipeline_search_merges_the_deduplicated_queries_under_each_targets_filters():
    calls = []

    def search(query, filters, k):
        calls.append((query, filters, k))
        return [hit(1), hit(2)]

    run = resolved.pipeline_search(search, {"질문": ("질문", "매출액")})
    out = run("질문", SearchFilters(corp_codes=(SAMSUNG,)), 10)

    assert [c[0] for c in calls] == ["질문", "매출액"]
    assert [h.chunk_id for h in out] == [1, 2]


def test_score_questions_scores_each_source_in_the_search_of_the_target_that_covers_it():
    q = question([_src(FILING)])
    pool = [_chunk(i) for i in range(10)]
    pool[4] = _chunk(4, "총 계 | 3,336,059")

    [rec] = score_questions(
        [q],
        SPLIT_SNAPSHOT,
        lambda text, f, k: pool,
        groups=resolved.grouper(SPLIT_SNAPSHOT, {"num-001": record(periods=["2024FY", "2025FY"])}),
    )

    assert rec["ranks"] == [5]
    assert rec["searches"] == 2


def test_a_question_not_searched_scores_zero_with_no_searches():
    q = question([_src(FILING)])

    [rec] = score_questions([q], SPLIT_SNAPSHOT, lambda text, f, k: [], groups=lambda q: ("", []))

    assert (rec["ranks"], rec["searches"], rec["recall"]["5"]) == ([None], 0, 0.0)


def test_reranking_in_resolved_mode_uses_the_standalone_question():
    from evals.rerank_eval import Reorder

    q = question([_src(FILING)])
    scorer = ScoreByContent()

    def groups(q):
        return "독립 질문", [(SearchFilters(), [0])]

    score_questions(
        [q], SPLIT_SNAPSHOT, lambda t, f, k: [_chunk(0)], groups=groups, reorder=Reorder(scorer, 50)
    )

    assert scorer.queries == ["독립 질문"]


def test_load_reads_the_development_records_and_needs_every_question(tmp_path):
    path = tmp_path / "u.json"
    path.write_text(
        json.dumps({"kind": "understand", "questions": [record(), record(id="pr-1", set="probe")]})
    )
    q = question([_src(FILING)])

    run = resolved.load(path, [q])

    assert set(run.records) == {"num-001"}
    assert run.settings()["file"].endswith("u.json")
    assert run.settings()["models"] == ["claude-haiku-5-5"]
    with pytest.raises(resolved.ResolvedMissing, match="text-009"):
        resolved.load(path, [q, question([_src(FILING)], id="text-009")])


def test_load_refuses_a_file_that_is_not_an_understand_run(tmp_path):
    path = tmp_path / "x.json"
    path.write_text(json.dumps({"questions": []}))

    with pytest.raises(resolved.ResolvedMissing, match="understand"):
        resolved.load(path, [])


def test_conflicting_queries_for_one_standalone_question_are_refused():
    q1 = question([_src(FILING)])
    q2 = question([_src(FILING)], id="num-002")
    records = {"num-001": record(), "num-002": record(id="num-002", queries=["다른 질의"])}

    with pytest.raises(resolved.ResolvedMissing, match="num-002"):
        resolved.queries_by_text([q1, q2], records)


@pytest.mark.parametrize(
    "argv",
    [
        ["--resolved", "u.json"],  # keyword layer
        ["--layer", "hybrid", "--resolved", "u.json", "--periods"],
        ["--layer", "hybrid", "--resolved", "u.json", "--split"],
        ["--layer", "hybrid", "--resolved", "u.json", "--rewrites", "r.json"],
    ],
)
def test_resolved_mode_needs_hybrid_and_takes_no_gold_filters_or_other_rewrites(argv, capsys):
    from evals.run import main

    assert main(argv) == 1
    assert "--resolved needs --layer hybrid" in capsys.readouterr().err


def test_resolved_mode_reranks_at_the_search_nodes_depth_only(capsys):
    """The run records the search node's settings, so it must search the way the node does."""
    from evals.run import main

    argv = ["--layer", "hybrid", "--resolved", "u.json", "--rerank", "--rerank-depth", "100"]
    assert main(argv) == 1
    assert "--rerank-depth" in capsys.readouterr().err
