"""The answer-level eval (task 6a.14): outcome, numbers against gold figures, citations in stored chunks,
gap statements, judge scores, the confidently-wrong rate, the oracle-evidence run and the run loop; fakes
only (no database, no network)."""

from __future__ import annotations

import json
import logging
from collections import Counter
from contextlib import nullcontext
from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import pytest

from backend.agent.citations import Registry, Source
from backend.agent.generate import Answer, Claim, Drop
from backend.agent.graph import Result
from backend.agent.retrieve import Retrieval, SearchResult
from backend.llm.call import BudgetExceeded
from backend.search.keyword import SearchFilters
from evals import answer as ae
from evals.testset import Figure, load_testset
from evals.testset import Source as GoldSource
from tests.test_hybrid import BASE

QUESTIONS = {q.id: q for path in ae.FILES.values() for q in load_testset(path)}
R = "20260310002820"


def q_with(**changes):
    return replace(QUESTIONS["num-002"], **changes)


def answer(outcome="answer", claims=(("삼성전자의 부채비율은 100.43%입니다.", (f"{R}#4",)),), missing=()):
    return Answer(
        outcome=outcome,
        claims=tuple(Claim(t, tuple(ids)) for t, ids in claims),
        text=" ".join(t for t, _ in claims),
        citations=(),
        numbers={},
        missing=tuple(missing),
        notes=(),
    )


def registry(*sources: Source) -> SimpleNamespace:
    reg = Registry()
    for s in sources:
        reg.add(s)
    return SimpleNamespace(registry=reg, texts={s.id: "본문" for s in sources})


def passage_source(i: str) -> Source:
    return Source(i, "passage", i.split("#")[0], "삼성전자", None, ())


def result(outcome="answer", ans=..., **changes) -> Result:
    ans = answer(outcome) if ans is ... else ans
    base = Result(
        outcome,
        ans.text if ans else "",
        answer=ans,
        drafted=ans,
        evidence=registry(passage_source(f"{R}#4")),
        spend={"spent_usd": 0.02, "fallbacks": {}},
        seconds=3.0,
    )
    return replace(base, **changes)


# ---------- numbers against gold figures (A5) ----------


def test_a_percentage_figure_matches_within_display_rounding():
    q = q_with(figures=(Figure("부채비율", 100.43, "%"),))
    assert ae.number_check(q, "부채비율은 100.4%입니다.") == {
        "figures": 1,
        "matched": 1,
        "asked": 1,
        "ok": True,
        "all_ok": True,
        "unmatched": [],
    }


def test_an_answer_more_precise_than_its_gold_figure_matches_at_the_golds_precision():
    q = q_with(figures=(Figure("영업이익률", 48.6, "%"), Figure("매출액", 3336, "조원")))
    assert (
        ae.number_check(q, "영업이익률은 48.59%, 매출액은 333조 6,059억원입니다.")["ok"] is False
    )  # 3336조 ≠
    assert ae.number_check(q_with(figures=q.figures[:1]), "영업이익률은 48.59%입니다.")["ok"] is True
    assert ae.number_check(q_with(figures=q.figures[:1]), "영업이익률은 48.49%입니다.")["ok"] is False


def test_a_shown_value_matches_up_to_half_a_unit_of_the_golds_last_digit():
    margin = q_with(figures=(Figure("휴젤 영업이익률(계산)", 47.2, "%"),))  # cmp-015
    assert ae.number_check(margin, "휴젤은 47.25%입니다.")["ok"] is True
    assert ae.number_check(margin, "휴젤은 47.15%입니다.")["ok"] is True
    for wrong in ("47.26%", "47.14%", "47.3%", "47.1%", "50.65%"):
        assert ae.number_check(margin, f"휴젤은 {wrong}입니다.")["ok"] is False, wrong
    ratio = q_with(figures=(Figure("부채비율(D/E)", 1.145, "배"),))  # a unit the amount reader skips
    assert ae.number_check(ratio, "부채비율은 1.1455배입니다.")["ok"] is True
    assert ae.number_check(ratio, "부채비율은 1.1456배입니다.")["ok"] is False


def test_a_number_followed_by_its_unit_in_brackets_is_read_with_that_unit():
    pay = q_with(figures=(Figure("1인평균급여액", 117, "백만원"),))  # num-005
    assert ae.number_check(pay, "합계 행에 117(단위: 백만원)로 나와 있습니다.")["ok"] is True
    assert ae.number_check(pay, "합계 행에 118(단위: 백만원)로 나와 있습니다.")["ok"] is False
    assert ae.number_check(pay, "합계 행에 117(단위: 천원)로 나와 있습니다.")["ok"] is False
    sales = q_with(figures=(Figure("북미 매출액", 631573, "백만원"),))  # un-006
    assert ae.number_check(sales, "북미 매출은 631,573 (단위: 백만원)입니다 [1].")["ok"] is True
    staff = q_with(figures=(Figure("직원 수", 2083, "명"),))
    assert ae.number_check(staff, "직원은 2,083 (단위: 명)입니다.")["ok"] is True


def test_a_money_figure_is_normalised_from_its_unit():
    q = q_with(figures=(Figure("매출액", 3336059, "억원"),))
    assert ae.number_check(q, "매출액은 333조 6,059억원입니다.")["ok"] is True
    assert ae.number_check(q, "매출액은 300조원입니다.")["ok"] is False


def test_a_won_figure_labelled_per_share_matches_only_a_per_share_amount():
    q = q_with(figures=(Figure("주당 현금배당금(보통주)", 12000, "원"),))
    assert ae.number_check(q, "주당 배당금은 12,000원입니다.")["ok"] is True
    assert ae.number_check(q, "12,000주를 취득했습니다.")["ok"] is False


def test_units_the_amount_reader_skips_match_a_plain_number_at_its_shown_precision():
    q = q_with(figures=(Figure("직원 수", 2083, "명"), Figure("부채비율(D/E)", 1.145, "배")))
    out = ae.number_check(q, "직원은 2,083명이고 부채비율은 1.15배입니다.")
    assert out["ok"] is True
    assert ae.number_check(q, "직원은 2,000명입니다.")["unmatched"] == ["직원 수", "부채비율(D/E)"]


def test_a_times_figure_matches_the_same_ratio_written_as_a_percentage():
    q = q_with(figures=(Figure("부채비율(D/E)", 1.145, "배"),))

    assert ae.number_check(q, "부채비율은 114.5%입니다.")["ok"] is True
    assert ae.number_check(q, "부채비율은 1.145%입니다.")["ok"] is False
    assert ae.number_check(q, "부채비율은 120.5%입니다.")["ok"] is False


def test_a5_counts_the_asked_figures_and_reports_every_figure_beside_them():
    q = QUESTIONS["rq-003"]  # three months asked; the year to date is context
    out = ae.number_check(q, "7~9월 영업이익은 2조 6,772억원입니다.")
    assert out["unmatched"] == ["영업이익 누적"]
    assert out["asked"] == 1 and out["ok"] is True and out["all_ok"] is False
    missed_asked = ae.number_check(q, "1~9월 누적 영업이익은 8조 428억원입니다.")
    assert missed_asked["ok"] is False and missed_asked["all_ok"] is False


def test_a_question_with_no_context_figures_needs_every_figure():
    q = QUESTIONS["num-001"]
    out = ae.number_check(q, "매출액은 3,368억원입니다.")
    assert out["asked"] == 2 and out["ok"] is False


def test_the_context_file_loads_and_every_entry_keeps_an_asked_figure():
    ctx = ae.load_context()
    assert ctx["rq-003"] == frozenset({"영업이익 누적"})
    for qid, labels in ctx.items():
        assert {f.label for f in QUESTIONS[qid].figures} - labels, qid


@pytest.mark.parametrize(
    ("context", "error"),
    [
        ({"no-such-id": ["x"]}, "no question"),
        ({"rq-003": ["없는 수치"]}, "no gold figure"),
        ({"rq-003": ["영업이익 3개월", "영업이익 누적"]}, "keeps no asked figure"),
    ],
)
def test_a_bad_context_file_is_refused(tmp_path, context, error):
    path = tmp_path / "context.json"
    path.write_text(json.dumps({"context": context}, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match=error):
        ae.load_context(path)


def test_rescore_keeps_the_recorded_matches_and_applies_todays_asked_figures(tmp_path, capsys):
    old = {"figures": 2, "matched": 1, "ok": False, "unmatched": ["영업이익 누적"]}  # an old record
    run = {"kind": "answer", "questions": [record(id="rq-003", numbers=old, text="no figures")]}
    out = ae.rescore(run, "run.json")
    (r,) = out["questions"]
    assert r["numbers"]["ok"] is True and r["numbers"]["all_ok"] is False
    assert out["rescored"]["from"] == "run.json" and len(out["rescored"]["context_figures"]["sha256"]) == 64
    assert out["summary"]["all"]["numbers"]["k"] == 1 and out["summary"]["all"]["numbers_all"]["k"] == 0
    path = tmp_path / "run.json"
    path.write_text(json.dumps(run, ensure_ascii=False), encoding="utf-8")
    assert ae.main(["rescore", str(path)]) == 0
    saved = json.loads((tmp_path / "run_rescored.json").read_text(encoding="utf-8"))
    assert saved["questions"][0]["numbers"]["ok"] is True
    assert "A5 asked 1.0 (1/1), all figures 0.0 (0/1)" in capsys.readouterr().out
    assert ae.main(["rescore"]) == 2


MISSED = {
    "figures": 1,
    "matched": 0,
    "asked": 1,
    "ok": False,
    "all_ok": False,
    "unmatched": ["1인평균급여액"],
}
PAY = "합계 행에 117(단위: 백만원)로 나와 있습니다."


def rescored_ok(**changes):
    run = {"kind": "answer", "questions": [record(id="num-005", numbers=MISSED, **changes)]}
    return ae.rescore(run, "run.json")["questions"][0]["numbers"]["ok"]


def test_rescore_reads_a_recorded_miss_again_in_the_published_claims():
    assert rescored_ok(text=f"{PAY}[1]\n\n출처:\n[1] 한 회사") is True
    # the source list and notes were never scored, nor was a refusal's or an error's text
    assert rescored_ok(text=f"급여는 공시되어 있습니다.[1]\n\n출처:\n[1] {PAY}") is False
    assert rescored_ok(text=PAY, outcome="refuse") is False
    assert rescored_ok(text=PAY, error="timeout") is False


def test_rescore_reads_a_lean_answer_whole_and_keeps_its_own_summary(tmp_path, capsys):
    lean = record(id="num-005", numbers=MISSED, text=f"요약입니다.\n\n{PAY}", mode="lean", ragas=None)
    path = tmp_path / "lean.json"
    path.write_text(json.dumps({"kind": "answer", "mode": "lean", "questions": [lean]}), encoding="utf-8")
    assert ae.main(["rescore", str(path)]) == 0
    saved = json.loads((tmp_path / "lean_rescored.json").read_text(encoding="utf-8"))
    assert saved["questions"][0]["numbers"]["ok"] is True
    assert saved["summary"]["all"]["numbers"] == 1.0 and "ragas" in saved["summary"]["all"]
    assert "A5 asked 1.0 (1/1), all figures 1.0 (1/1)" in capsys.readouterr().out


def test_rescore_takes_a_partial_where_a_refusal_is_expected_and_keeps_every_other_outcome():
    saved = [
        record(id="un-001", numbers=None, expected="refuse", outcome="partial", outcome_ok=False),
        record(id="un-003", numbers=None, expected="refuse", outcome="refuse", outcome_ok=True),
        record(id="un-007", numbers=None, expected="refuse", outcome="answer", outcome_ok=False),
        record(id="num-002", numbers=None, expected="answer", outcome="partial", outcome_ok=False),
        record(
            id="qu-005", numbers=None, expected="clarify", outcome="clarify", outcome_ok=False
        ),  # wrong candidates
    ]
    out = ae.rescore({"kind": "answer", "questions": saved}, "run.json")
    assert [r["outcome_ok"] for r in out["questions"]] == [True, True, False, False, False]
    assert out["summary"]["all"]["outcome"]["k"] == 2


def test_rescore_never_overwrites_a_file_and_can_name_a_new_one(tmp_path, capsys):
    path, first = tmp_path / "run.json", tmp_path / "run_rescored.json"
    path.write_text(
        json.dumps({"kind": "answer", "questions": [record(id="un-001", numbers=None)]}), encoding="utf-8"
    )
    first.write_text("scores added later", encoding="utf-8")
    assert ae.main(["rescore", str(path)]) == 1
    assert "run_rescored.json" in capsys.readouterr().err
    assert first.read_text(encoding="utf-8") == "scores added later"
    assert ae.main(["rescore", str(path), str(tmp_path / "new.json")]) == 0
    assert json.loads((tmp_path / "new.json").read_text(encoding="utf-8"))["rescored"]["from"] == "run.json"


def test_a_question_without_figures_has_no_number_check():
    assert ae.number_check(q_with(figures=()), "아무 숫자 100%") is None


# ---------- outcome, ask-back and refusals ----------


def test_an_ask_back_is_right_only_with_the_gold_candidates():
    q = QUESTIONS["qu-005"]  # LG: LG에너지솔루션 or LG화학
    assert ae.outcome_ok(q, "clarify", {"373220", "051910"}) is True
    assert ae.outcome_ok(q, "clarify", {"373220"}) is False
    assert ae.outcome_ok(q, "answer", set()) is False


def test_other_outcomes_compare_directly():
    assert ae.outcome_ok(QUESTIONS["un-004"], "partial", set()) is (QUESTIONS["un-004"].outcome == "partial")
    assert ae.outcome_ok(q_with(outcome="refuse"), "refuse", set()) is True


def test_an_expected_refusal_may_also_be_a_partial_but_nothing_else():
    """ "Not available, but here are related figures" is a partial (owner, task L.17)."""
    q = q_with(outcome="refuse")
    got = {o: ae.outcome_ok(q, o, set()) for o in ("refuse", "partial", "answer", "clarify", "error")}
    assert got == {"refuse": True, "partial": True, "answer": False, "clarify": False, "error": False}
    records = [record(id=o, expected="refuse", outcome=o, outcome_ok=ok) for o, ok in got.items()]
    s = ae.summarise(records)["all"]
    assert (s["refusal"]["k"], s["refusal"]["n"]) == (2, 5)
    assert ae.outcome_ok(q_with(outcome="partial"), "refuse", set()) is False  # not the other way round


def test_where_a_refusal_came_from_is_recorded():
    assert ae.refused_at(result("refuse", ans=None, reason="not_covered")) == "understand"
    empty = answer("refuse", claims=())
    assert ae.refused_at(result("refuse", ans=empty)) == "generate"
    assert ae.refused_at(result("refuse", ans=empty, drafted=answer())) == "verify"
    assert ae.refused_at(result("answer")) is None


# ---------- citations in stored chunks (A1) ----------


def test_cited_chunks_are_looked_up_and_structured_data_is_counted_apart():
    calc = Source("calc:1", "calculation", None, None, None, (), inputs=(f"{R}#40:r0c0", f"{R}#fin1:ytd"))
    ev = registry(
        passage_source(f"{R}#4"),
        Source(f"{R}#40:r0c0", "cell", R, "삼성전자", None, ()),
        Source(f"{R}#fin1:ytd", "dart_data", R, "삼성전자", None, ()),
        calc,
    )
    ans = answer(claims=(("a", (f"{R}#4", "calc:1")), ("b", (f"{R}#9",))))
    ev.registry.add(passage_source(f"{R}#9"))
    asked = []

    def stored(keys):
        asked.append(sorted(keys))
        return {(R, 4), (R, 40)}

    out = ae.citation_check(ans, ev, stored)
    assert asked == [[(R, 4), (R, 9), (R, 40)]]
    assert out == {
        "chunk_citations": 3, "stored": 2, "not_stored": [f"{R}#9"], "dart_data": 1, "report_facts": 0
    }  # fmt: skip


def test_report_facts_are_counted_apart_from_statement_data_and_chunks():
    fact = Source(f"{R}#empt:sm", "dart_data", R, "삼성전자", None, (), dataset="report_facts")
    ev = registry(Source(f"{R}#fin1:ytd", "dart_data", R, "삼성전자", None, ()), fact)
    ans = answer(claims=(("a", (f"{R}#fin1:ytd", f"{R}#empt:sm")),))

    out = ae.citation_check(ans, ev, lambda keys: set())

    assert out == {"chunk_citations": 0, "stored": 0, "not_stored": [], "dart_data": 1, "report_facts": 1}


def test_an_answer_without_claims_has_no_citations_to_check():
    assert ae.citation_check(answer(claims=()), registry(), lambda keys: set()) is None


def test_stored_chunks_query_the_database_once_within_the_snapshot():
    class Conn:
        def execute(self, sql, params):
            self.params = params
            return SimpleNamespace(fetchall=lambda: [(R, 4)])

    conn = Conn()
    assert ae.stored_chunks(conn, (R,))({(R, 4), (R, 9)}) == {(R, 4)}
    assert sorted(conn.params[0]) == [R, R] and sorted(conn.params[1]) == [4, 9] and conn.params[2] == [R]


# ---------- gap statements on partials ----------


def test_a_partial_states_its_gap_and_the_gold_terms_it_names_are_counted():
    q = QUESTIONS["par-001"]  # LG전자의 2025년 매출 (다루는 30개 회사에 없음)
    out = ae.gap_check(q, answer("partial", missing=["LG전자는 수록 대상이 아닙니다."]))
    assert out["stated"] is True and out["terms_found"] > 0
    assert ae.gap_check(q, answer("partial", missing=[]))["stated"] is False
    assert ae.gap_check(q_with(), answer()) is None


def test_a_gap_filed_as_a_note_is_counted_apart():
    q = QUESTIONS["par-001"]
    hidden = replace(answer("answer"), caveats=("LG전자는 수록 대상이 아닙니다.",))
    assert ae.gap_check(q, hidden)["terms_in_notes"] > 0
    assert ae.gap_check(q, answer("partial", missing=["LG전자 없음"]))["terms_in_notes"] == 0


# ---------- drops, confidently wrong ----------


def test_drops_are_counted_by_stage_and_reason():
    drops = (
        Drop("x", "cutoff", stage="cutoff"),
        Drop("y", "number_value", stage="verify"),
        Drop("z", "number_value", stage="verify"),
    )
    assert ae.drop_counts(drops) == {"cutoff:cutoff": 1, "verify:number_value": 2}


def test_an_answer_with_an_unsupported_claim_or_a_wrong_item_is_confidently_wrong():
    ok = {"support": [{"supported": True}], "correctness": {"verdict": "correct", "wrong": []}}
    assert ae.confidently_wrong("answer", ok) is False
    assert ae.confidently_wrong("answer", ok | {"support": [{"supported": False}]}) is True
    assert (
        ae.confidently_wrong("partial", ok | {"correctness": {"verdict": "partial", "wrong": ["x"]}}) is True
    )
    assert ae.confidently_wrong("answer", ok | {"correctness": {"verdict": "wrong", "wrong": []}}) is True


def test_refusals_are_never_confidently_wrong_and_unjudged_answers_are_unknown():
    assert ae.confidently_wrong("refuse", None) is False
    assert ae.confidently_wrong("answer", None) is None
    assert ae.confidently_wrong("answer", {"support": [{"supported": None}], "correctness": None}) is None


# ---------- one question's record ----------


def test_a_record_logs_every_verify_drop_in_full_and_only_counts_the_others():
    claim = "영업이익은 30조원입니다. " * 40
    r = result(
        drops=(
            Drop("P9", "cutoff", "rerank score 0.1", stage="cutoff", target="passage"),
            Drop(claim, "unsupported", "no passage says so", stage="verify", source_ids=("P1", "F2")),
        )
    )

    rec = ae.score(q_with(), r, judged=None, stored=lambda keys: set(keys))

    assert rec["verify_drops"] == [
        {
            "what": claim,
            "reason": "unsupported",
            "detail": "no passage says so",
            "target": "claim",
            "source_ids": ["P1", "F2"],
            "calc_inputs": {},
        }
    ]
    assert rec["drops"] == {"cutoff:cutoff": 1, "verify:unsupported": 1}


def test_a_verify_drop_citing_a_calculation_records_the_calculations_inputs():
    calc = Source(
        "calc:1", "calculation", None, "삼성전자", None, (), detail="a / b", inputs=(f"{R}#1", f"{R}#2")
    )
    r = result(
        drops=(Drop("x", "unsupported", stage="verify", source_ids=("calc:1", f"{R}#4")),),
        evidence=registry(calc, passage_source(f"{R}#4")),
    )

    rec = ae.score(q_with(), r, judged=None, stored=lambda keys: set(keys))

    assert rec["verify_drops"][0]["calc_inputs"] == {"calc:1": [f"{R}#1", f"{R}#2"]}


def test_a_record_holds_outcome_numbers_citations_judge_cost_and_drops():
    q = q_with(figures=(Figure("부채비율", 100.43, "%"),))
    search = SearchResult(("q",), (), (), 0, True, "x", True, None, None, 1.0, 1.0)
    r = result(
        drops=(Drop("x", "cutoff", stage="cutoff"),),
        retrieval=Retrieval((search,), ()),
        spend={"spent_usd": 0.03, "fallbacks": {"generate": 1}},
    )
    judged = {
        "support": [{"supported": True, "needed": {}}],
        "correctness": {"verdict": "correct", "wrong": []},
    }

    rec = ae.score(q, r, judged=judged, stored=lambda keys: set(keys))

    assert (rec["id"], rec["expected"], rec["outcome"], rec["outcome_ok"]) == (
        "num-002",
        "answer",
        "answer",
        True,
    )
    assert rec["numbers"]["ok"] is True and rec["citations"]["stored"] == 1
    assert rec["confidently_wrong"] is False and rec["drops"] == {"cutoff:cutoff": 1}
    assert (rec["cost_usd"], rec["llm_fallbacks"], rec["reranker_fallbacks"], rec["reranker_retries"]) == (
        0.03,
        1,
        1,
        1,
    )


def test_an_error_result_is_recorded_as_an_error():
    rec = ae.score(
        q_with(), Result("error", "x", "time_cap", seconds=60.0), judged=None, stored=lambda k: set()
    )
    assert rec["error"] == "time_cap" and rec["outcome_ok"] is False


# ---------- summaries ----------


def record(**changes):
    base = {
        "id": "a",
        "set": "development",
        "split": None,
        "language": "ko",
        "type": "number",
        "expected": "answer",
        "outcome": "answer",
        "outcome_ok": True,
        "error": None,
        "numbers": {"ok": True, "all_ok": True},
        "citations": {"chunk_citations": 2, "stored": 2, "not_stored": [], "dart_data": 1, "report_facts": 1},
        "judge": {"support": [{"supported": True}], "correctness": {"verdict": "correct", "wrong": []}},
        "confidently_wrong": False,
        "gap": None,
        "drops": {"cutoff:cutoff": 1},
        "cost_usd": 0.04,
        "seconds": 5.0,
        "llm_fallbacks": 0,
        "reranker_fallbacks": 0,
        "reranker_retries": 0,
        "refused_at": None,
    }
    return base | changes


def test_the_summary_reports_refusal_false_refusal_and_headline_rates_with_intervals():
    records = [
        record(),
        record(
            id="b",
            outcome="refuse",
            outcome_ok=False,
            numbers={"ok": False, "all_ok": False},
            judge=None,
            confidently_wrong=False,
            citations=None,
            refused_at="verify",
        ),
        record(
            id="c",
            expected="refuse",
            outcome="refuse",
            type="unanswerable",
            numbers=None,
            judge=None,
            citations=None,
            refused_at="understand",
        ),
        record(
            id="d",
            expected="refuse",
            outcome="answer",
            outcome_ok=False,
            type="unanswerable",
            numbers=None,
            confidently_wrong=True,
        ),
    ]
    s = ae.summarise(records)["all"]
    assert s["refusal"]["k"] == 1 and s["refusal"]["n"] == 2  # A3
    assert s["false_refusal"]["k"] == 1 and s["false_refusal"]["n"] == 2  # A4
    assert s["false_refusal_at"] == {"verify": 1}
    assert s["numbers"]["k"] == 1 and s["numbers"]["n"] == 2  # A5, a false refusal counts as a miss
    assert s["citations"] == {
        "chunk_citations": 4, "stored": 4, "rate": 1.0, "dart_data": 2, "report_facts": 2
    }  # A1  # fmt: skip
    assert s["support"]["n"] == 2 and s["confidently_wrong"]["k"] == 1
    assert s["outcome"]["ci"] is not None and s["drops"] == {"cutoff:cutoff": 4}
    assert s["cost_usd"]["total"] == pytest.approx(0.16) and s["seconds"]["p50"] == 5.0
    assert s["gap_in_notes"] == 0


def test_the_summary_counts_answers_the_judge_calls_correct_that_our_checks_mark_wrong():
    partial = {"outcome": "partial", "outcome_ok": False}
    no_number = {"numbers": {"ok": False, "all_ok": False}}
    judged_partial = {"judge": {"support": [], "correctness": {"verdict": "partial", "wrong": []}}}
    records = [record(), record(**partial), record(**no_number), record(**partial, **judged_partial)]

    s = ae.summarise_group(records)

    assert (s["marked_wrong"]["k"], s["marked_wrong"]["n"]) == (2, 3)  # of the 3 the judge calls correct


def test_the_summary_counts_expected_partials_answered_with_their_gap_in_a_note():
    hidden = record(
        id="h",
        expected="partial",
        outcome="answer",
        outcome_ok=False,
        gap={"stated": False, "terms_in_notes": 0.5},
    )
    said = record(id="s", expected="partial", outcome="partial", gap={"stated": False, "terms_in_notes": 0.5})
    assert ae.summarise([hidden, said])["all"]["gap_in_notes"] == 1


def test_errors_are_counted_and_kept_in_the_outcome_rate_as_misses():
    s = ae.summarise([record(), record(id="e", error="time_cap", outcome="error", outcome_ok=False)])["all"]
    assert s["errors"] == 1 and s["outcome"]["n"] == 2 and s["outcome"]["k"] == 1


def test_summaries_group_by_set_language_split_type_and_expected_outcome():
    groups = ae.summarise([record(), record(id="p", set="probe", split="judging", language="en")])
    assert {
        "all",
        "development",
        "probe",
        "probe:judging",
        "development:ko",
        "probe:en",
        "type:number",
        "expected:answer",
    } <= set(groups)


# ---------- the oracle-evidence run ----------


def chunk(i: int, content: str, **changes):
    fields = {"rcept_no": R, "corp_code": "00126380"} | changes
    return replace(BASE, chunk_index=i, content=content, **fields)


def test_gold_hits_are_the_chunks_holding_each_source_quote_including_a_split_quote():
    q = q_with(
        sources=(GoldSource(R, (), None, "부채비율 100.43"), GoldSource(R, (), None, "앞 부분 뒷 부분"))
    )
    chunks = {
        R: [chunk(1, "x"), chunk(2, "부채비율   100.43 %"), chunk(3, "끝 앞 부분"), chunk(4, "뒷 부분 끝")]
    }
    assert [h.chunk_index for h in ae.gold_hits(q, chunks)] == [2, 3, 4]


def test_an_alternative_location_stands_in_when_the_main_quote_is_not_stored():
    alt = GoldSource("20250310000001", (), None, "대체")
    q = q_with(sources=(GoldSource(R, (), None, "없는 문장", also=(alt,)),))
    chunks = {R: [chunk(1, "x")], alt.rcept_no: [chunk(7, "대체 문장", rcept_no=alt.rcept_no)]}
    assert [(h.rcept_no, h.chunk_index) for h in ae.gold_hits(q, chunks)] == [(alt.rcept_no, 7)]


def test_the_oracle_search_returns_the_gold_chunks_of_each_search_company():
    hits = [
        chunk(1, "a", fiscal_year=2025, period="FY", basis="연결"),
        chunk(2, "b", fiscal_year=2024, period="FY", basis="none"),
        chunk(3, "c", corp_code="00164779", fiscal_year=2025, period="FY"),
    ]
    search = ae.OracleSearch(hits)
    got = search(
        "q", SearchFilters(corp_codes=("00126380",), fiscal_years=(2025,), periods=("FY",), basis="별도"), 5
    )
    assert [h.chunk_index for h in got] == [1, 2]  # period and basis are not applied
    got = search("q", SearchFilters(corp_codes=("00126380",), rcept_nos=("other",)), 5)
    assert got == []  # the snapshot still is


def test_the_oracle_browsing_opens_only_gold_filings_and_logs_each_read(caplog):
    """ADR 0060 decision 6: in an oracle run the browsing tools see only the gold sources' filings."""
    from backend.agent.sections import Filing

    gold = Filing("G", "00126380", "r", "사업보고서", date(2026, 3, 1), 2025, "FY", None)
    other = Filing("X", "00126380", "r", "사업보고서", date(2025, 3, 1), 2024, "FY", None)

    class Real:
        def filings(self, conn, corp_code, rcept_nos=()):
            return [gold, other]

        def filing(self, conn, rcept_no):
            return {"G": gold, "X": other}[rcept_no]

        def sections(self, conn, rcept_no):
            return ["s"]

        def read(self, conn, rcept_no, path, limit, basis=None):
            return "read"

        def table(self, conn, rcept_no, chunk_index, limit, basis=None):
            return "table"

        def table_pieces(self, conn, keys):
            return {k: (1, 2) for k in keys}

    browse = ae.OracleBrowse(Real(), {"G"})
    with caplog.at_level(logging.INFO, logger="answer"):
        assert browse.filings(None, "00126380") == [gold]
        assert browse.filing(None, "X") is None and browse.filing(None, "G") == gold
        assert browse.read(None, "G", ("II",), 10) == "read"
        assert browse.read(None, "X", ("II",), 10).total == 0 and browse.sections(None, "X") == []
        assert browse.table(None, "G", 3, 10) == "table" and browse.table(None, "X", 3, 10).total == 0
        assert browse.table_pieces(None, [("G", 1)]) == {("G", 1): (1, 2)}
    logged = [r.fields for r in caplog.records if r.msg == "oracle_browse"]
    assert [f["call"] for f in logged] == [
        "filings",
        "filing",
        "filing",
        "read",
        "read",
        "sections",
        "table",
        "table",
    ]
    assert logged[0]["corp_code"] == "00126380" and logged[0]["returned"] == ["G"]
    assert [f["gold"] for f in logged[1:]] == [False, True, True, False, False, True, False]


def test_the_oracle_reranker_keeps_every_gold_chunk():
    scored = ae.OracleReranker().score("q", ["a", "b"])
    assert scored.scores == [1.0, 1.0] and scored.model == "oracle"


def test_misses_are_split_into_search_and_generation_by_the_oracle_run():
    normal = [
        record(id="a", outcome_ok=False, outcome="refuse", refused_at="generate"),
        record(id="b", outcome_ok=False, outcome="refuse", refused_at="verify"),
        record(id="c", outcome_ok=False, outcome="refuse", refused_at="understand"),
        record(id="d"),
    ]
    oracle = [
        record(id="a"),
        record(id="b", outcome_ok=False, outcome="refuse", refused_at="verify"),
        record(id="c", outcome_ok=False, outcome="refuse", refused_at="understand"),
        record(id="d"),
    ]
    out = ae.miss_split(normal, oracle)
    assert out["misses"] == {"a": "search", "b": "generation_or_verify", "c": "understand"}
    assert out["false_refusals"] == {"a": "search", "b": "generation_or_verify", "c": "understand"}
    assert out["counts"] == {"search": 1, "generation_or_verify": 1, "understand": 1}


# ---------- the run loop ----------


class FakeJudge:
    def __init__(self, stop_after=None):
        self.calls, self.stop_after = 0, stop_after

    def __call__(self, q, r):
        self.calls += 1
        if self.stop_after is not None and self.calls > self.stop_after:
            raise BudgetExceeded("run budget: spend cap")
        return {"support": [], "correctness": None}

    spent_usd = 0.01
    budget = SimpleNamespace(summary=lambda: {"label": "judge", "spent_usd": 0.01})


def test_the_run_answers_judges_and_logs_progress(caplog):
    qs = [q_with(), q_with(id="num-x")]
    with caplog.at_level("INFO", logger="answer"):
        records, stopped = ae.run(qs, lambda q: result(), FakeJudge(), stored=lambda k: set(k), max_spend=1.0)
    assert [r["id"] for r in records] == ["num-002", "num-x"] and stopped is None
    assert [json.loads(m)["event"] for m in caplog.messages] == ["answer_scored", "answer_scored"]


def test_the_run_stops_before_a_question_could_pass_the_spend_cap():
    qs = [q_with(id=f"q{i}") for i in range(5)]
    records, stopped = ae.run(
        qs, lambda q: result(spend={"spent_usd": 0.1}), FakeJudge(), stored=lambda k: set(), max_spend=0.14
    )
    # before q1: 0.1 spent + 0.01 judged + a question's 0.04 cap would pass 0.14
    assert len(records) == 1 and "spend cap" in stopped


def test_an_agent_run_keeps_agent_modes_larger_question_cap_free():
    qs = [q_with(id=f"q{i}") for i in range(5)]
    records, stopped = ae.run(
        qs, lambda q: result(), None, stored=lambda k: set(), max_spend=0.07, question_usd=0.08
    )
    # agent mode's $0.08 question cap doesn't fit under $0.07, so nothing runs
    assert records == [] and "spend cap" in stopped


def test_a_judge_stop_ends_the_run_with_what_was_scored():
    qs = [q_with(id=f"q{i}") for i in range(3)]
    records, stopped = ae.run(
        qs, lambda q: result(), FakeJudge(stop_after=1), stored=lambda k: set(), max_spend=5
    )
    assert len(records) == 2 and records[1]["judge"] is None and "spend cap" in stopped


def test_without_a_judge_records_carry_no_judge_scores():
    records, _ = ae.run([q_with()], lambda q: result(), None, stored=lambda k: set(k), max_spend=1.0)
    assert records[0]["judge"] is None and records[0]["confidently_wrong"] is None


def test_questions_are_chosen_by_set_ids_and_limit_and_never_the_held_out_set():
    assert {q.set for q in ae.select(["development", "probe"])} == {"development", "probe"}
    assert [q.id for q in ae.select(["probe"], ids=["pr-a1-t"])] == ["pr-a1-t"]
    assert len(ae.select(["development"], limit=10)) == 10
    with pytest.raises(ValueError, match="held-out"):
        ae.select(["held_out"])


def test_the_held_out_set_opens_only_for_the_run_it_is_for_and_only_alone():
    held = ae.select(["held_out"], held_out_run="step9")
    assert len(held) == 20 and {q.set for q in held} == {"held_out"}
    with pytest.raises(ValueError, match="held-out"):
        ae.select(["development", "held_out"], held_out_run="step9")  # never merged with other scores
    with pytest.raises(ValueError, match="held-out"):
        ae.select(["development"], held_out_run="step9")  # the flag would do nothing


def test_naming_a_held_out_question_does_not_open_the_set():
    held_id = ae.select(["held_out"], held_out_run="step9")[0].id
    with pytest.raises(ValueError, match=held_id):
        ae.select(list(ae.FILES.keys() - {"held_out"}), ids=[held_id])


# ---------- the command line, on fakes ----------


class FakeConn:
    """Answers the stored-chunk lookup and the filing-chunk load; a context manager like a connection."""

    def __init__(self, rows=()):
        self.rows, self.sql = list(rows), []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params):
        self.sql.append(sql)
        rows = self.rows if "public.filings" in sql else [(R, 4)]
        return SimpleNamespace(fetchall=lambda: rows)


def test_filing_chunks_load_as_hits_grouped_by_filing():
    row = tuple(getattr(chunk(3, "본문"), f) for f in BASE.__dataclass_fields__)
    out = ae.load_filing_hits(FakeConn([row]), [R, R])
    assert [(h.rcept_no, h.chunk_index, h.content) for h in out[R]] == [(R, 3, "본문")]


def fake_deps(conn, pool=None):
    return SimpleNamespace(base=None, search=None, reranker=None, research=None, db=pool, browse=None)


def run_cli(tmp_path, monkeypatch, *extra, asked=None, deps_for=fake_deps, modes=None):
    def answer_question(question, turns, *, deps, mode="pipeline"):
        if asked is not None:
            asked.append((question, turns, deps))
        if modes is not None:
            modes.append(mode)
        return result(mode=mode)

    monkeypatch.setattr("backend.agent.graph.answer_question", answer_question)
    monkeypatch.setattr(ae, "replace", lambda obj, **kw: SimpleNamespace(**(vars(obj) | kw)))
    argv = ["--set", "development", "--ids", "num-002", "fu-001", "--out", str(tmp_path), *extra]
    return ae.main(
        argv,
        connect=FakeConn,
        deps_for=deps_for,
        judge_factory=lambda spend, as_of: FakeJudge(),
        open_pool=lambda: nullcontext("pool"),
    )


def test_a_run_saves_its_records_summary_and_run_record(tmp_path, monkeypatch, capsys):
    asked = []
    assert run_cli(tmp_path, monkeypatch, asked=asked) == 0
    saved = json.loads(next(tmp_path.glob("*_answer_development.json")).read_text())
    assert saved["kind"] == "answer" and saved["complete"] and not saved["oracle"]
    assert [r["id"] for r in saved["questions"]] == ["num-002", "fu-001"]
    assert saved["record"]["reranker"]["cutoffs"] and saved["testset"]["sha256"]
    assert asked[0][2].base.rcept_nos  # searches stay inside the snapshot
    follow_up = QUESTIONS["fu-001"]
    assert len(asked[1][1]) == len(follow_up.turns) > 0  # its recorded turns are the history
    assert "outcome" in capsys.readouterr().out


def test_a_held_out_run_needs_the_flag_and_records_it(tmp_path, monkeypatch):
    held_id = next(q.id for q in load_testset(ae.FILES["development"]) if q.set == "held_out")
    asked = []
    args = ["--set", "held_out", "--ids", held_id, "--no-judge"]
    with pytest.raises(ValueError, match="held-out"):
        run_cli(tmp_path, monkeypatch, *args, asked=asked)
    assert asked == [] and not list(tmp_path.iterdir())
    run_cli(tmp_path, monkeypatch, *args, "--held-out-run", "step9")
    saved = json.loads(next(tmp_path.glob("*_answer_held_out.json")).read_text())
    assert saved["held_out_run"] == "step9" and [r["set"] for r in saved["questions"]] == ["held_out"]


def test_an_oracle_run_answers_from_gold_chunks(tmp_path, monkeypatch):
    asked = []
    assert run_cli(tmp_path, monkeypatch, "--oracle", "--no-judge", asked=asked) == 0
    saved = json.loads(next(tmp_path.glob("*_answer_oracle_development.json")).read_text())
    assert saved["oracle"] and not saved["judged"]
    deps = asked[0][2]
    assert isinstance(deps.search, ae.OracleSearch) and isinstance(deps.reranker, ae.OracleReranker)
    assert isinstance(deps.browse, ae.OracleBrowse)


def test_split_reads_a_normal_and_an_oracle_run(tmp_path, capsys):
    same = {"testset": {"sha256": "t"}, "snapshot": {"sha256": "s"}}
    miss = record(id="a", outcome_ok=False, outcome="refuse", refused_at="verify")
    normal = same | {"oracle": False, "questions": [miss]}
    oracle = same | {
        "oracle": True,
        "search": {"unlocated_gold_sources": {"a": ["x"]}},
        "questions": [record(id="a")],
    }
    (tmp_path / "n.json").write_text(json.dumps(normal))
    (tmp_path / "o.json").write_text(json.dumps(oracle))
    assert ae.main(["split", str(tmp_path / "n.json"), str(tmp_path / "o.json")]) == 0
    out = capsys.readouterr().out
    assert "a: search (false refusal)" in out and "no chunk for some gold sources" in out
    assert ae.main(["split", str(tmp_path / "o.json"), str(tmp_path / "n.json")]) == 1
    assert ae.main(["split", str(tmp_path / "n.json")]) == 2


def test_the_model_judge_scores_answers_only(monkeypatch):
    from evals import judge
    from evals.judge import ClaimScore, Correctness

    monkeypatch.setattr(judge, "judge_support", lambda claims, **kw: [ClaimScore(True, {f"{R}#4": True})])
    verdict = Correctness(verdict="correct", missing=[], wrong=[], reason="")
    monkeypatch.setattr(judge, "judge_correctness", lambda *a, **kw: verdict)
    model = ae.ModelJudge({}, 1.0, "2026-11-30")

    out = model(q_with(), result())

    assert out["support"][0]["supported"] is True and out["correctness"]["verdict"] == "correct"
    assert model(q_with(), result("refuse", ans=None)) is None and model.spent_usd == 0.0


# ---------- paired comparison of two answer runs ----------


def answer_run(*records):
    return {
        "kind": "answer",
        "testset": {"sha256": "t"},
        "snapshot": {"sha256": "s"},
        "questions": list(records),
    }


def test_two_answer_runs_compare_question_by_question_on_the_metric_asked():
    from evals.compare import answer_scores, compare

    a = answer_run(record(id="x", outcome_ok=False), record(id="y"), record(id="z", error="time_cap"))
    b = answer_run(record(id="x"), record(id="y"), record(id="z"))

    assert answer_scores(a, "outcome") == {"x": 0.0, "y": 1.0, "z": 0.0}  # an error is a miss
    result, warnings = compare(a, b, k=10, metric="outcome")
    assert (result.n, result.better, warnings) == (3, ["x", "z"], [])


def test_correctness_and_numbers_score_from_the_judge_and_the_number_check():
    from evals.compare import answer_scores

    run = answer_run(
        record(id="p", judge={"support": [], "correctness": {"verdict": "partial", "wrong": []}}),
        record(id="q", numbers=None, judge=None),
    )
    assert answer_scores(run, "correct") == {"p": 0.5, "q": None}
    assert answer_scores(run, "number") == {"p": 1.0, "q": None}
    assert answer_scores(run, "outcome", language="en") == {}


def test_number_runs_under_different_context_figure_lists_are_flagged():
    # ok counts asked figures only since task 6a.20; an older run counted every figure (review, 6a)
    from evals.compare import compare

    new = answer_run(record(id="x")) | {"context_figures": {"sha256": "c2"}}
    old = answer_run(record(id="x"))
    rescored = old | {"rescored": {"from": "old.json", "context_figures": {"sha256": "c2"}}}
    assert any("context-figure" in w for w in compare(old, new, k=10, metric="number")[1])
    assert not any("context-figure" in w for w in compare(rescored, new, k=10, metric="number")[1])
    assert not any("context-figure" in w for w in compare(old, new, k=10, metric="outcome")[1])


def test_a_retrieval_and_an_answer_run_do_not_compare():
    from evals.compare import compare

    with pytest.raises(ValueError, match="kind"):
        compare(answer_run(record()), {"testset": {}, "snapshot": {}, "questions": []}, k=10)


# ---------- doubt review fixes (task 6a.14) ----------


def test_citation_markers_and_years_never_stand_in_for_a_plain_figure():
    q = q_with(figures=(Figure("부채비율(D/E)", 1.145, "배"), Figure("직원 수", 2025, "명")))
    out = ae.number_check(q, "LG화학의 부채비율은 높습니다 [1]. 2025년 기준 직원은 2,024명입니다 [2].")
    assert out["unmatched"] == ["부채비율(D/E)", "직원 수"]
    assert ae.number_check(q, "부채비율은 1.15배, 직원은 2,025명입니다 [1].")["ok"] is True


def test_a_per_share_figure_matches_when_the_per_share_word_sits_further_back():
    q = q_with(
        figures=(
            Figure("주당 현금배당금(보통주)", 12000, "원"),
            Figure("주당 현금배당금(우선주)", 12100, "원"),
        )
    )
    assert ae.number_check(q, "주당 현금배당금은 보통주 12,000원, 우선주 12,100원입니다 [1].")["ok"] is True


def test_the_pipelines_own_display_of_a_small_amount_matches():
    q = q_with(figures=(Figure("영업손실", -754, "백만원"),))
    assert ae.number_check(q, "영업손실은 -7.5억원입니다.")["ok"] is True
    assert ae.number_check(q, "영업손실은 -7억원입니다.")["ok"] is False  # 7% off: not a display rounding


def test_a_provider_stop_in_the_pipeline_ends_the_run_incomplete():
    qs = [q_with(id=f"q{i}") for i in range(3)]
    stop = Result("error", "x", "provider_stop", seconds=1.0)
    records, stopped = ae.run(qs, lambda q: stop, None, stored=lambda k: set(), max_spend=5)
    assert len(records) == 1 and records[0]["error"] == "provider_stop" and "provider" in stopped


def test_a_judge_stop_keeps_the_question_unjudged():
    records, stopped = ae.run(
        [q_with(id="a"), q_with(id="b")],
        lambda q: result(),
        FakeJudge(stop_after=0),
        stored=lambda k: set(),
        max_spend=5,
    )
    assert [r["id"] for r in records] == ["a"] and records[0]["judge"] is None and stopped


def test_errors_count_against_the_rates_instead_of_leaving_them():
    err = record(
        id="e",
        error="time_cap",
        outcome="error",
        outcome_ok=False,
        numbers={"ok": False, "all_ok": False},
        citations=None,
    )
    s = ae.summarise([record(), err])["all"]
    assert s["outcome"]["n"] == 2 and s["numbers"]["n"] == 2 and s["errors"] == 1
    assert s["unanswered"]["k"] == 1 and s["unanswered"]["n"] == 2  # an error on an answerable question
    assert s["false_refusal"]["k"] == 0


def test_an_error_record_scores_its_figures_as_unmatched():
    rec = ae.score(
        q_with(figures=(Figure("부채비율", 100.43, "%"),)),
        Result("error", "x", "time_cap"),
        judged=None,
        stored=lambda k: set(),
    )
    assert rec["numbers"]["ok"] is False


def test_verifys_generic_dropped_line_is_not_a_gap_statement():
    from backend.agent.verify import DROPPED_LINE

    out = ae.gap_check(QUESTIONS["par-001"], answer("partial", missing=[DROPPED_LINE["ko"]]))
    assert out["stated"] is False


@pytest.mark.parametrize("refused", [False, True])
def test_verifys_named_dropped_line_is_not_a_gap_statement_either(refused):
    from backend.agent.verify import DROPPED_ABOUT

    line = DROPPED_ABOUT["ko"][int(refused)].format(about="삼성전자 2024년")
    out = ae.gap_check(QUESTIONS["par-001"], answer("partial", missing=[line]))
    assert out["stated"] is False and out["terms_found"] in (0, None)


def test_an_unknown_cited_id_counts_as_not_stored_instead_of_crashing():
    out = ae.citation_check(answer(claims=(("a", ("nope#1",)),)), registry(), lambda keys: set())
    assert out["not_stored"] == ["nope#1"]


def test_the_oracle_search_ignores_period_filters_and_keeps_the_company():
    hits = [chunk(1, "a", fiscal_year=2023, period="FY"), chunk(2, "b", corp_code="00164779")]
    got = ae.OracleSearch(hits)("q", SearchFilters(corp_codes=("00126380",), fiscal_years=(2024,)), 5)
    assert [h.chunk_index for h in got] == [1]


def test_unlocated_gold_sources_are_listed():
    q = q_with(sources=(GoldSource(R, (), None, "없는 문장"),))
    assert ae.unlocated_sources(q, {R: [chunk(1, "x")]}) == [f"{R}: 없는 문장"]


def test_the_split_names_answered_refusals_wrong_answers_and_unstable_understanding():
    normal = [
        record(id="r", expected="refuse", outcome="answer", outcome_ok=False),
        record(id="w", confidently_wrong=True),
        record(
            id="u", outcome_ok=False, outcome="refuse", refused_at="generate", resolved={"companies": ["1"]}
        ),
    ]
    oracle = [
        record(id="r", expected="refuse", outcome="refuse"),
        record(id="w"),
        record(id="u", resolved={"companies": ["2"]}),
    ]
    out = ae.miss_split(normal, oracle)
    assert out["misses"] == {"r": "generation_or_verify", "w": "search", "u": "unstable_understand"}


def test_the_judge_reads_a_follow_ups_earlier_turns():
    q = QUESTIONS["fu-001"]
    text = ae.judge_question(q)
    assert q.question in text and q.turns[0].text in text


def test_a_refusal_of_an_answerable_question_scores_zero_correctness_in_a_comparison():
    from evals.compare import answer_scores

    run = answer_run(
        record(id="a", outcome="refuse", outcome_ok=False, judge=None),
        record(id="b", expected="refuse", outcome="refuse", judge=None),
        record(id="c", error="time_cap", outcome="error", outcome_ok=False, judge=None),
    )
    assert answer_scores(run, "correct") == {"a": 0.0, "b": 1.0, "c": 0.0}
    assert answer_scores(run, "outcome")["c"] == 0.0


def test_comparing_runs_warns_on_an_incomplete_run_or_a_different_judge():
    from evals.compare import compare

    a = answer_run(record()) | {
        "complete": False,
        "record": {"models": {"judge": "x"}, "prompts": {"sha": 1}},
    }
    b = answer_run(record()) | {"complete": True, "record": {"models": {"judge": "y"}, "prompts": {"sha": 1}}}
    _, warnings = compare(a, b, k=10)
    assert any("incomplete" in w for w in warnings) and any("models" in w for w in warnings)


def test_the_testset_hash_does_not_depend_on_set_order_and_unknown_ids_fail():
    assert ae.testset_sha256(["probe", "development"]) == ae.testset_sha256(["development", "probe"])
    with pytest.raises(ValueError, match="nope"):
        ae.select(["development"], ids=["num-001", "nope"])
    assert len(ae.select(["development"], limit=0)) == 0


# ---------- notes facts (task 6a.15) ----------


def test_a_facts_run_reads_notes_facts_and_records_the_code_that_read_them(tmp_path, monkeypatch):
    asked = []
    assert run_cli(tmp_path, monkeypatch, "--facts", "--no-judge", asked=asked) == 0
    saved = json.loads(next(tmp_path.glob("*_answer_facts_development.json")).read_text())
    assert saved["facts"]["on"] and len(saved["facts"]["module_sha256"]) == 64
    from backend.agent.facts import get_facts

    assert asked[0][2].get_facts is get_facts


def test_a_run_without_facts_says_so(tmp_path, monkeypatch):
    assert run_cli(tmp_path, monkeypatch, "--no-judge") == 0
    saved = json.loads(next(tmp_path.glob("*_answer_development.json")).read_text())
    assert saved["facts"] == {"on": False, "module_sha256": None}


def test_the_research_set_holds_six_questions_of_each_type_one_of_them_partial():
    qs = ae.select(["research"])
    kinds = Counter(q.type for q in qs)
    partial = Counter(q.type for q in qs if q.outcome == "partial")

    assert kinds == {"grid": 6, "find_explain": 6, "what_why": 6, "event_trace": 6}
    assert partial == dict.fromkeys(kinds, 1) and {q.outcome for q in qs} == {"answer", "partial"}
    assert all(len({s.rcept_no for s in q.sources}) >= 2 for q in qs)
    assert max(Counter(c for q in qs for c in q.query.companies).values()) <= 4


def test_the_notes_set_can_be_selected():
    qs = ae.select(["notes"])
    assert qs and {q.set for q in qs} == {"notes"}


def test_cited_facts_are_counted_with_loose_ones_apart():
    from backend.agent.facts import FactsResult
    from tests.test_generate import note_fact

    mapped, loose = note_fact(), note_fact(mapped=False)
    facts = FactsResult((mapped, loose), ())
    ans = replace(answer(), claims=(Claim("원재료", (mapped.source_id, loose.source_id)),))
    ev = registry(
        Source(mapped.source_id, "cell", R, "x", None, ()),
        Source(loose.source_id, "dart_data", R, "x", None, ()),
    )
    assert ae.fact_check(ans, ev, facts) == {"read": 2, "cited": 2, "cited_loose": 1, "missing": []}
    assert ae.fact_check(ans, ev, None) is None
    summary = ae._facts_summary(
        [{"read": 2, "cited": 2, "cited_loose": 1}, {"read": 0, "cited": 0, "cited_loose": 0}]
    )
    assert summary == {
        "questions_read": 1,
        "answers_citing": 1,
        "answers_citing_loose": 1,
        "cited": 2,
        "cited_loose": 1,
    }


# ---------- English answers (checkpoint 6a: A5 missed figures written in English) ----------


def en(*figures):
    return q_with(figures=figures, language="en")


def test_an_english_headcount_matches_its_people_word():
    q = en(Figure("2023년 직원 수", 2083, "명"), Figure("2024년 직원 수", 2390, "명"))
    text = "Samyang Foods had 2,083 Employees as of December 31, 2023. It had 2,390 full-time staff in 2024."
    assert ae.number_check(q, text)["ok"] is True
    assert ae.number_check(q, "Samyang Foods had 2,083 stores and 2,390 trucks.")["matched"] == 0
    assert (
        ae.number_check(en(Figure("소액주주 수", 125000, "명")), "125,000 minority shareholders")["ok"]
        is True
    )


def test_a_won_amount_without_a_scale_word_matches():
    q = en(Figure("취득예정금액", 53453142300, "원"))
    assert ae.number_check(q, "for a planned amount of 53,453,142,300 won.[1]")["ok"] is True
    assert ae.number_check(q, "for a planned amount of 53,453,142,300 KRW.")["ok"] is True
    assert ae.number_check(q, "for a planned amount of 53,453,142,300 Korean won.")["ok"] is True
    assert ae.number_check(q, "for a planned amount of 53,453,142,300.[1]")["ok"] is False  # no unit


def test_an_english_amount_with_its_unit_in_brackets_is_read_with_that_unit():
    pay = q_with(figures=(Figure("1인평균급여액", 117, "백만원"),), language="en")  # num-005-en
    assert ae.number_check(pay, "The average was 117 (in millions of won) [1].")["ok"] is True
    for wrong in ("118 (in millions of won)", "117 (in billions of won)", "117 (in millions of dollars)"):
        assert ae.number_check(pay, f"The average was {wrong} [1].")["ok"] is False, wrong


HEADCOUNT = q_with(figures=(Figure("2024년 직원 수", 2390, "명"),), language="en")  # my-001-en


def test_an_english_headcount_in_a_table_is_read_by_its_column_header():
    table = "| Year-end | {} |\n|---|---|\n| 2023 | 2,083 [1#empt:sm] |\n| 2024 | {} [2#empt:sm] |"
    assert ae.number_check(HEADCOUNT, table.format("Total employees", "2,390"))["ok"] is True
    assert ae.number_check(HEADCOUNT, table.format("Headcount", "2,390"))["ok"] is True
    for header, cell in (
        ("Total employees", "2,391"),
        ("Revenue (KRW million)", "2,390"),
        ("Pay per employee", "2,390"),
        ("Average salary of employees", "2,390"),
        ("Employees (%)", "2,390"),
    ):
        assert ae.number_check(HEADCOUNT, table.format(header, cell))["ok"] is False, (header, cell)


def test_an_english_headcount_stated_as_a_change_is_read_at_both_ends():
    said = "Samyang Foods' {} rose from {} at December 31, 2023 to {} at December 31, 2025 [1][3]."
    assert ae.number_check(HEADCOUNT, said.format("headcount", "2,083", "2,390"))["ok"] is True
    assert ae.number_check(HEADCOUNT, said.format("headcount", "2,390", "3,025"))["ok"] is True
    assert ae.number_check(HEADCOUNT, said.format("headcount", "2,083", "2,391"))["ok"] is False
    assert ae.number_check(HEADCOUNT, said.format("revenue", "2,083", "2,390"))["ok"] is False
    year = q_with(figures=(Figure("직원 수", 2025, "명"),), language="en")
    assert ae.number_check(year, "Headcount rose from 2023 to 2025.")["ok"] is False


def test_a_per_share_won_amount_in_english_matches():
    q = en(Figure("2024 dividend per share", 995, "원"), Figure("2023 dividend per share", 855, "원"))
    text = "The dividend per common share rose to 995 won in 2024 from 855 won in the prior year."
    assert ae.number_check(q, text)["ok"] is True


def test_a_total_after_a_per_share_amount_stays_money():
    q = en(Figure("배당금총액", 53453142300, "원"))
    assert ae.number_check(q, "995 won per share, totaling 53,453,142,300 won.")["ok"] is True
    assert ae.number_check(q, "995 won per share, 53,453,142,300 won in total.")["ok"] is True
    assert ae.number_check(q, "53,453,142,300 won per share")["ok"] is False  # a per-share amount


def test_shares_with_a_qualifier_between_the_number_and_shares_match():
    q = en(Figure("처분예정주식", 28600, "주"), Figure("취득예정주식", 1686219, "주"))
    text = "dispose of 28,600 treasury common shares and buy back 1,686,219 common shares."
    assert ae.number_check(q, text)["ok"] is True


@pytest.mark.parametrize(
    "text, value",
    [
        ("28,600 employees own shares.", 28600),
        ("holds 10 percent of shares.", 10),
        ("a dividend of 995 won per share.", 995),
        ("In FY2023 treasury shares were cancelled.", 2023),
        ("On March 5, 2024 treasury shares were cancelled.", 2024),
        ("As of December 31 treasury shares totaled 28,600.", 31),
        ("1.5 million shares", 1.5),
    ],
)
def test_a_number_near_shares_is_not_a_share_count(text, value):
    assert ae.number_check(en(Figure("주식수", value, "주")), text)["ok"] is False


def test_a_year_is_never_won_or_people():
    assert ae.number_check(en(Figure("수상", 2024, "원")), "In 2024 won the award.")["ok"] is False
    assert (
        ae.number_check(en(Figure("직원 수", 2024, "명")), "As of 2024 staff numbered 2,390.")["ok"] is False
    )


def test_english_unit_words_leave_korean_scoring_as_it_was():
    q = q_with(figures=(Figure("직원 수", 2083, "명"), Figure("취득예정주식", 1686219, "주")))
    assert q.language == "ko"
    assert ae.number_check(q, "직원 2,083 staff, 1,686,219 common shares")["matched"] == 0


# ---------- doubt review, cycle 2 ----------


def test_verbs_that_start_like_a_month_do_not_hide_an_amount():
    assert ae.number_check(
        en(Figure("2024 dividend per share", 995, "원")), "It declared 995 won per share."
    )["ok"]
    assert ae.number_check(en(Figure("처분예정주식", 28600, "주")), "It decided 28,600 treasury shares")["ok"]


def test_a_total_after_a_krw_per_share_price_stays_money():
    q = en(Figure("취득예정금액", 53453142300, "원"))
    text = "buy back 1,686,219 shares at KRW 31,700 per share, 53,453,142,300 won in total"
    assert ae.number_check(q, text)["ok"] is True


def test_a_scaled_amount_followed_by_krw_matches():
    q = en(Figure("H1 2025 revenue", 1803369024709, "원"))
    assert ae.number_check(q, "revenue of 1.80 trillion KRW")["ok"] is True
    assert ae.number_check(q, "revenue of 1.80 trillion Korean won")["ok"] is True


@pytest.mark.parametrize("text", ["995 won per common share", "a dividend per share of 995 won"])
def test_a_money_only_figure_does_not_match_a_per_share_amount(text):
    assert ae.number_check(en(Figure("배당금", 995, "원")), text)["ok"] is False


@pytest.mark.parametrize(
    "text",
    ["added 307 more employees", "pay of the 307 highest-paid employees", "held 307 shareholders' meetings"],
)
def test_a_number_beside_people_that_is_not_a_headcount_does_not_match(text):
    assert ae.number_check(en(Figure("직원 수", 307, "명")), text)["ok"] is False


def test_share_class_words_include_own_and_stock():
    q = en(Figure("처분예정주식", 28600, "주"))
    assert ae.number_check(q, "28,600 treasury stock shares")["ok"] is True


# ---------- agent mode beside pipeline mode (task 6b.7) ----------


def outcome_of_research(**changes):
    from backend.agent.retrieve import Retrieval
    from backend.agent.tools import ResearchOutcome, ToolCounts

    base = ResearchOutcome(
        retrieval=Retrieval((), ()),
        financials=None,
        loops=2,
        tool_calls={
            "search_filings": ToolCounts(calls=3, ok=2, empty=1),
            "calculate": ToolCounts(calls=1, refused=1),
        },
        caps_hit=("turns",),
        best_effort=True,
    )
    return replace(base, **changes)


def test_a_pipeline_record_names_its_mode_and_carries_no_agent_fields():
    rec = ae.score(q_with(), result(), judged=None, stored=lambda k: set(k))

    assert rec["mode"] == "pipeline" and rec["agent"] is None


def test_an_agent_record_carries_loops_tool_calls_caps_and_best_effort():
    r = result(mode="agent", research=outcome_of_research())

    rec = ae.score(q_with(), r, judged=None, stored=lambda k: set(k))

    assert rec["mode"] == "agent"
    assert rec["agent"] == {
        "loops": 2,
        "tool_calls": {"search_filings": 3, "calculate": 1},
        "tool_outcomes": {"ok": 2, "empty": 1, "refused": 1, "invalid": 0, "failed": 0},
        "caps_hit": ["turns"],
        "best_effort": True,
        "evidence": [],
        "evidence_retries": 0,
        "route": "simple",
        "planner": "simple",
    }


def test_an_agent_question_that_never_reached_research_has_empty_agent_fields():
    rec = ae.score(
        q_with(), result(outcome="refuse", ans=None, mode="agent"), judged=None, stored=lambda k: set()
    )

    assert rec["agent"] == {
        "loops": 0,
        "tool_calls": {},
        "tool_outcomes": {},
        "caps_hit": [],
        "best_effort": False,
        "evidence": [],
        "evidence_retries": 0,
        "route": None,
        "planner": None,
    }


def test_the_summary_adds_up_the_agent_fields():
    recs = [
        ae.score(q_with(), result(mode="agent", research=outcome_of_research()), judged=None, stored=set),
        ae.score(
            q_with(id="b"),
            result(mode="agent", research=outcome_of_research(caps_hit=(), best_effort=False, loops=1)),
            judged=None,
            stored=set,
        ),
    ]

    agent = ae.summarise_group(recs)["agent"]

    assert agent["questions"] == 2
    assert agent["loops"] == {"mean": 1.5, "max": 2}
    assert agent["tool_calls"] == {"search_filings": 6, "calculate": 2}
    assert agent["tool_outcomes"]["refused"] == 2
    assert (agent["caps_hit_questions"], agent["best_effort_questions"]) == (1, 1)


def test_agent_records_are_also_summarised_by_route():
    simple = outcome_of_research(loops=1)
    complex_ = outcome_of_research(loops=3, route="complex", planner="planner")
    recs = [
        ae.score(q_with(), result(mode="agent", research=simple), judged=None, stored=set),
        ae.score(q_with(id="b"), result(mode="agent", research=complex_), judged=None, stored=set),
        ae.score(q_with(id="c"), result(mode="agent", research=complex_), judged=None, stored=set),
    ]

    groups = ae.summarise(recs)

    assert groups["route:simple"]["n"] == 1 and groups["route:complex"]["n"] == 2
    assert groups["route:complex"]["agent"]["loops"] == {"mean": 3.0, "max": 3}
    assert "seconds" in groups["route:complex"] and "cost_usd" in groups["route:complex"]


def test_an_agent_question_stopped_before_research_reported_keeps_its_route():
    from backend.agent.graph import Result
    from tests.test_retrieve import HYNIX, SAMSUNG, understanding

    u = understanding(companies=(SAMSUNG, HYNIX))
    r = Result("error", "x", "time_cap", mode="agent", understanding=u)

    assert ae.agent_fields(r)["route"] == "complex"


def test_a_pipeline_run_has_no_route_groups():
    groups = ae.summarise([ae.score(q_with(), result(), judged=None, stored=set)])

    assert not any(k.startswith("route:") for k in groups)


def test_a_run_saved_before_agent_mode_still_summarises_and_rescores(tmp_path):
    old = ae.score(q_with(), result(), judged=None, stored=set)
    for key in ("mode", "agent"):
        old.pop(key)

    s = ae.summarise_group([old])

    assert s["agent"] is None and s["n"] == 1


def test_an_agent_run_records_its_mode_cutoffs_and_tags_its_file(tmp_path, monkeypatch):
    modes = []

    def agent_deps(conn, pool=None):
        return SimpleNamespace(base=None, search=None, reranker=None, research=lambda *a, **k: None, db=pool)

    assert run_cli(tmp_path, monkeypatch, "--agent", "--no-judge", deps_for=agent_deps, modes=modes) == 0

    saved = json.loads(next(tmp_path.glob("*_answer_agent_development.json")).read_text())
    assert modes == ["agent", "agent"]
    assert saved["mode"] == "agent" and saved["search"]["mode"] == "agent"
    assert saved["record"]["reranker"]["cutoffs_by_mode"]["agent"]
    assert saved["record"]["mode"] == "agent"
    assert [r["mode"] for r in saved["questions"]] == ["agent", "agent"]
    assert saved["table_render"] == ae.TABLE_RENDER


def test_an_agent_run_takes_and_records_the_table_render(tmp_path, monkeypatch):
    asked = []

    def agent_deps(conn, pool=None):
        return SimpleNamespace(base=None, search=None, reranker=None, research=lambda *a, **k: None, db=pool)

    args = ("--agent", "--no-judge", "--table-render", "off")
    assert run_cli(tmp_path, monkeypatch, *args, deps_for=agent_deps, asked=asked) == 0

    assert asked[0][2].table_render == "off"
    saved = json.loads(next(tmp_path.glob("*_answer_agent_development.json")).read_text())
    assert saved["table_render"] == "off"


def test_an_agent_run_borrows_connections_from_a_pool(tmp_path, monkeypatch):
    asked = []

    def agent_deps(conn, pool=None):
        return SimpleNamespace(base=None, search=None, reranker=None, research=lambda *a, **k: None, db=pool)

    run_cli(tmp_path, monkeypatch, "--agent", "--no-judge", deps_for=agent_deps, asked=asked)

    assert asked[0][2].db == "pool"


def test_a_pipeline_run_records_its_mode(tmp_path, monkeypatch):
    modes = []
    assert run_cli(tmp_path, monkeypatch, "--no-judge", modes=modes) == 0
    saved = json.loads(next(tmp_path.glob("*_answer_development.json")).read_text())
    assert saved["mode"] == "pipeline" and modes == ["pipeline", "pipeline"]
    assert saved["table_render"] is None


def test_agent_mode_without_a_research_loop_stops_before_any_question(tmp_path, monkeypatch, capsys):
    asked = []

    assert run_cli(tmp_path, monkeypatch, "--agent", asked=asked) == 2

    assert asked == [] and "research loop" in capsys.readouterr().err
    assert not list(tmp_path.glob("*.json"))


def test_agent_mode_with_notes_facts_is_refused_before_any_question(tmp_path, monkeypatch, capsys):
    asked = []

    assert run_cli(tmp_path, monkeypatch, "--agent", "--facts", asked=asked) == 2

    assert asked == [] and "--facts is pipeline mode only" in capsys.readouterr().err


def test_split_warns_when_the_runs_used_different_modes(tmp_path, capsys):
    same = {"testset": {"sha256": "t"}, "snapshot": {"sha256": "s"}, "search": {}}
    normal = same | {"oracle": False, "mode": "agent", "questions": [record(id="a")]}
    oracle = same | {"oracle": True, "questions": [record(id="a")]}  # saved before modes: pipeline
    (tmp_path / "n.json").write_text(json.dumps(normal))
    (tmp_path / "o.json").write_text(json.dumps(oracle))

    assert ae.main(["split", str(tmp_path / "n.json"), str(tmp_path / "o.json")]) == 0
    assert "different modes (agent, pipeline)" in capsys.readouterr().err


# ---------- several runs per arm (task 6b.7, ADR 0060 decisions 1, 3 and 4) ----------

JUDGE_RECORD = {
    "git": {"commit": "c1", "dirty": False},
    "models": {"judge": {"primary": {"model": "claude-sonnet-5-5"}}},
    "prompts": {
        "files": {"evals/prompts/judge_answer.md": "j1", "evals/prompts/judge_support.md": "j2"},
        "data_rule_sha256": "d1",
    },
}


def arm_run(verdicts: dict[str, str | None], *, mode="pipeline", commit="c1", judge_prompt="j1", **extra):
    """An answer run whose question `id` got correctness `verdict` (None: the judge left it unscored)."""
    record_ = json.loads(json.dumps(JUDGE_RECORD))
    record_["git"]["commit"] = commit
    record_["prompts"]["files"]["evals/prompts/judge_answer.md"] = judge_prompt
    questions = [
        record(id=qid, judge={"support": [], "correctness": {"verdict": v} if v else None})
        for qid, v in verdicts.items()
    ]
    return (
        answer_run(*questions) | {"mode": mode, "judged": True, "complete": True, "record": record_} | extra
    )


def test_each_arm_scores_a_question_by_its_mean_over_the_runs():
    from evals.compare import compare_arms

    a = [arm_run({"x": "wrong", "y": "correct"}), arm_run({"x": "correct", "y": "correct"})]
    b = [
        arm_run({"x": "correct", "y": "partial"}, mode="agent"),
        arm_run({"x": "correct", "y": "correct"}, mode="agent"),
    ]

    out, warnings = compare_arms(a, b, metric="correct")

    # x: 0.5 → 1.0 (+0.5); y: 1.0 → 0.75 (−0.25)
    assert out.paired.n == 2 and out.paired.mean_difference == pytest.approx(0.125)
    assert (out.paired.better, out.paired.worse) == (["x"], ["y"])
    assert out.run_means == ([0.5, 1.0], [0.75, 1.0])
    assert out.modes == (["pipeline"], ["agent"]) and warnings == []


def test_a_missing_verdict_scores_0_for_that_run():
    # ADR 0060 decision 1: the eval re-judges once; still missing, it counts 0 for that run
    from evals.compare import compare_arms

    a = [arm_run({"x": "correct"}), arm_run({"x": None})]
    b = [arm_run({"x": "correct"}), arm_run({"x": "correct"})]

    out, _ = compare_arms(a, b, metric="correct")

    assert out.paired.mean_difference == pytest.approx(0.5)
    assert out.unscored == (1, 0)


def test_the_99_percent_interval_is_wider_than_the_95_percent_one():
    from evals.compare import compare_arms

    ids = [f"q{i}" for i in range(30)]
    a = [arm_run({q: ("correct" if i % 3 else "wrong") for i, q in enumerate(ids)})]
    b = [arm_run({q: ("correct" if i % 2 else "partial") for i, q in enumerate(ids)})]

    p95, _ = compare_arms(a, b, metric="correct", confidence=0.95)
    p99, _ = compare_arms(a, b, metric="correct", confidence=0.99)

    assert p99.paired.ci_low < p95.paired.ci_low and p99.paired.ci_high > p95.paired.ci_high
    assert p99.confidence == 0.99


def test_a_run_with_no_judge_record_does_not_skip_the_check_on_the_others():
    from evals.compare import compare_arms

    old = arm_run({"x": "correct"}) | {"record": {"git": {"commit": "c1", "dirty": False}}}
    with pytest.raises(ValueError, match="different judge"):
        compare_arms(
            [old, arm_run({"x": "correct"})], [arm_run({"x": "correct"}, judge_prompt="j9")], metric="correct"
        )


def test_a_run_with_no_judge_record_is_warned_about():
    from evals.compare import compare_arms

    old = arm_run({"x": "correct"}) | {"record": {"git": {"commit": "c1", "dirty": False}}}
    _, warnings = compare_arms([old], [arm_run({"x": "correct"})], metric="correct")

    assert any("records no judge" in w for w in warnings)


def test_arms_judged_with_different_judge_prompts_are_refused():
    from evals.compare import compare_arms

    with pytest.raises(ValueError, match="judge"):
        compare_arms(
            [arm_run({"x": "correct"})], [arm_run({"x": "correct"}, judge_prompt="j9")], metric="correct"
        )


def test_an_unjudged_run_cannot_be_read_on_correctness():
    from evals.compare import compare_arms

    with pytest.raises(ValueError, match="judged"):
        compare_arms([arm_run({"x": "correct"}, judged=False)], [arm_run({"x": "correct"})], metric="correct")


def test_arms_on_different_commits_or_a_dirty_tree_are_flagged():
    from evals.compare import compare_arms

    dirty = arm_run({"x": "correct"})
    dirty["record"]["git"]["dirty"] = True
    _, warnings = compare_arms(
        [arm_run({"x": "correct"})], [arm_run({"x": "correct"}, commit="c2")], metric="correct"
    )
    assert any("commit" in w for w in warnings)
    _, warnings = compare_arms([arm_run({"x": "correct"})], [dirty], metric="correct")
    assert any("uncommitted" in w for w in warnings)


def test_an_arm_mixing_modes_or_an_incomplete_run_is_flagged():
    from evals.compare import compare_arms

    a = [arm_run({"x": "correct"}), arm_run({"x": "correct"}, mode="agent")]
    _, warnings = compare_arms(a, [arm_run({"x": "correct"}, complete=False)], metric="correct")
    assert any("mixes modes" in w for w in warnings) and any("incomplete" in w for w in warnings)


def test_an_arm_whose_questions_have_different_run_counts_is_flagged_and_uses_each_mean():
    from evals.compare import compare_arms

    a = [arm_run({"x": "correct", "y": "wrong"}), arm_run({"x": "wrong"})]  # y ran once
    out, warnings = compare_arms(a, [arm_run({"x": "correct", "y": "correct"})], metric="correct")

    assert any("different numbers of runs" in w for w in warnings)
    # x: 0.5 → 1.0, y: 0.0 → 1.0
    assert out.paired.n == 2 and out.paired.mean_difference == pytest.approx(0.75)


def test_a_run_saved_before_modes_counts_as_pipeline():
    from evals.compare import compare_arms

    old = arm_run({"x": "correct"})
    old.pop("mode")
    out, _ = compare_arms([old], [arm_run({"x": "correct"}, mode="agent")], metric="outcome")
    assert out.modes == (["pipeline"], ["agent"])


def test_numbers_stay_unscored_where_no_figure_was_asked():
    from evals.compare import compare_arms

    a = [answer_run(record(id="x", numbers=None), record(id="y")) | {"judged": False}]
    b = [answer_run(record(id="x", numbers=None), record(id="y", numbers={"ok": False})) | {"judged": False}]
    out, _ = compare_arms(a, b, metric="number")
    assert out.paired.n == 1 and out.paired.worse == ["y"]


def test_the_compare_command_reads_several_runs_per_arm(tmp_path, capsys):
    from evals.compare import main

    paths = {}
    for name, run in {
        "a1": arm_run({"x": "wrong"}),
        "a2": arm_run({"x": "correct"}),
        "b1": arm_run({"x": "correct"}, mode="agent"),
        "b2": arm_run({"x": "correct"}, mode="agent"),
    }.items():
        paths[name] = tmp_path / f"{name}.json"
        paths[name].write_text(json.dumps(run))

    code = main(
        [
            "--a",
            str(paths["a1"]),
            str(paths["a2"]),
            "--b",
            str(paths["b1"]),
            str(paths["b2"]),
            "--metric",
            "correct",
            "--confidence",
            "0.99",
        ]
    )

    out = capsys.readouterr().out
    assert code == 0
    assert "2 runs (pipeline) vs 2 runs (agent)" in out and "99% CI" in out
    assert "run means: A [0.000, 1.000] · B [1.000, 1.000]" in out


def test_the_compare_command_refuses_runs_given_both_ways(tmp_path, capsys):
    from evals.compare import main

    p = tmp_path / "a.json"
    p.write_text(json.dumps(arm_run({"x": "correct"})))
    with pytest.raises(SystemExit):
        main([str(p), str(p), "--a", str(p), "--b", str(p)])
    with pytest.raises(SystemExit):
        main([str(p)])


# ---------- one re-judge of a missing verdict (task 6b.7, ADR 0060 decision 1) ----------


def test_a_missing_verdict_is_judged_once_more(monkeypatch):
    from evals import judge
    from evals.judge import ClaimScore, Correctness

    verdict = Correctness(verdict="correct", missing=[], wrong=[], reason="")
    replies = iter([None, verdict])
    monkeypatch.setattr(judge, "judge_support", lambda claims, **kw: [ClaimScore(True, {f"{R}#4": True})])
    monkeypatch.setattr(judge, "judge_correctness", lambda *a, **kw: next(replies))

    out = ae.ModelJudge({}, 1.0, "2026-11-30")(q_with(), result())

    assert out["correctness"]["verdict"] == "correct" and out["rejudged"] == ["correctness"]


def test_a_verdict_missing_twice_stays_missing(monkeypatch):
    from evals import judge
    from evals.judge import ClaimScore

    calls = []
    monkeypatch.setattr(
        judge, "judge_support", lambda claims, **kw: calls.append("s") or [ClaimScore(None, {})]
    )
    monkeypatch.setattr(judge, "judge_correctness", lambda *a, **kw: calls.append("c"))

    out = ae.ModelJudge({}, 1.0, "2026-11-30")(q_with(), result())

    assert out["correctness"] is None and out["rejudged"] == ["support", "correctness"]
    assert calls == ["s", "s", "c", "c"]


def test_a_judged_run_records_its_cache_hits(tmp_path, monkeypatch):
    class CachingJudge(FakeJudge):
        cache = SimpleNamespace(hits=3, misses=1)

    monkeypatch.setattr("backend.agent.graph.answer_question", lambda q, t, *, deps, mode: result())
    monkeypatch.setattr(ae, "replace", lambda obj, **kw: SimpleNamespace(**(vars(obj) | kw)))
    argv = ["--set", "development", "--ids", "num-002", "--out", str(tmp_path)]
    ae.main(argv, connect=FakeConn, deps_for=fake_deps, judge_factory=lambda s, a: CachingJudge())

    saved = json.loads(next(tmp_path.glob("*.json")).read_text())
    assert saved["spend"]["judge_cache"] == {"hits": 3, "misses": 1}


# ---- the agent's own searches for the cutoff rule (task 6b.9) ----------------------------------------


def test_half_keeps_only_that_half_of_the_probes():
    qs = ae.select(["development", "probe"], half="tuning")

    assert {q.split for q in qs if q.set == "probe"} == {"tuning"}
    assert any(q.set == "development" for q in qs)


@pytest.mark.parametrize(
    ("argv", "half"),
    [
        ([], "tuning"),
        (["--set", "probe"], "tuning"),
        (["--set", "probe", "--half", "judging"], "judging"),
        (["--set", "development"], None),
    ],
)
def test_the_probe_set_runs_its_tuning_half_unless_judging_is_asked_for(monkeypatch, argv, half):
    # ADR 0060 decision 11: a run with the default sets must not read the judging half
    seen = {}

    def fake_run_main(args, *rest):
        seen["half"] = args.half
        return 0

    monkeypatch.setattr(ae, "run_main", fake_run_main)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: None)

    assert ae.main(argv) == 0
    assert seen["half"] == half


def test_an_agent_record_carries_its_searches_for_the_cutoff_rule():
    from backend.agent.tools import ResearchOutcome
    from evals.snapshot import load_snapshot
    from tests.test_cutoff import agent_search

    q = QUESTIONS["num-002"]
    company = __import__("backend.agent.resolve", fromlist=["Company"]).Company(
        "005930", "00126380", "삼성전자"
    )
    s = agent_search(company, "2025FY", kept=[(1, 0.9)])
    research = ResearchOutcome(ae_retrieval((s,)), None, 1, {})
    r = result(mode="agent", research=research, retrieval=research.retrieval)

    rec = ae.score(q, r, judged=None, stored=lambda keys: set(keys), snapshot=load_snapshot())

    cut = rec["rerank"]
    assert (cut["id"], cut["outcome"], cut["sources"]) == (q.id, q.outcome, len(q.sources))
    assert cut["rerank_language"] == "ko" and len(cut["rerank_scores"]) == 1
    assert cut["rerank_scores"][0]["top5"] == [0.9]


def test_a_pipeline_record_carries_no_cutoff_record():
    rec = ae.score(q_with(), result(), judged=None, stored=lambda keys: set(keys))

    assert rec["rerank"] is None


def ae_retrieval(results):
    from backend.agent.retrieve import Retrieval

    return Retrieval(tuple(results), ())
