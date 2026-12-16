"""The lean agent's eval (task L.5): per-question records in the answer-run format `evals.compare`
reads, Ragas inputs and scores, Ragas spend, and the run loop. Fake agent results and fake metrics: no
network, no database."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from ragas.messages import AIMessage as RagasAI
from ragas.messages import HumanMessage as RagasHuman
from ragas.messages import ToolMessage as RagasTool

from backend.lean.agent import Result, ToolStep
from backend.lean.check import Problem, cut
from backend.lean.tools import Registry, Source
from evals import compare, lean, ragas_scores
from evals.answer import FILES
from evals.testset import load_testset

QUESTIONS = {q.id: q for name in ("development", "probe") for q in load_testset(FILES[name])}


def result(answer="삼성전자의 부채비율은 100.43%입니다 [p1].", outcome="answer", **kw):
    reg = Registry()
    reg.add(Source("p1", "passage", "삼성전자", "r", "사업보고서", "재무", "부채비율 100.43%"))
    messages = (
        HumanMessage("q"),
        AIMessage("", tool_calls=[{"name": "search_filings", "args": {"query": "부채비율"}, "id": "t1"}]),
        ToolMessage("<passages>[p1] 부채비율 100.43%</passages>", tool_call_id="t1"),
        AIMessage(answer),
    )
    base = {
        "answer": answer,
        "stop": None,
        "trace": (ToolStep("search_filings", {"query": "부채비율"}, True),),
        "registry": reg,
        "usd": 0.05,
        "seconds": 12.0,
        "steps": 2,
        "outcome": outcome,
        "messages": messages,
    }
    return Result(**(base | kw))


# ---------------------------------------------------------------- per question


def test_an_answer_is_scored_on_outcome_and_gold_figures():
    rec = lean.record(QUESTIONS["num-002"], result(), ragas=None)
    assert rec["outcome"] == "answer" and rec["outcome_ok"] is True and rec["error"] is None
    assert rec["numbers"]["ok"] is True
    assert (rec["mode"], rec["judge"], rec["cost_usd"], rec["tool_calls"]) == ("lean", None, 0.05, 1)


def test_a_wrong_figure_misses_the_number_check():
    rec = lean.record(QUESTIONS["num-002"], result("부채비율은 90.1%입니다 [p1]."), ragas=None)
    assert rec["numbers"]["ok"] is False


def test_a_refusal_matches_no_figure_and_is_right_only_where_refusal_is_expected():
    refused = result("찾지 못했습니다.", outcome="refuse")
    assert lean.record(QUESTIONS["num-002"], refused, ragas=None)["numbers"]["ok"] is False
    assert lean.record(QUESTIONS["pr-a1-j"], refused, ragas=None)["outcome_ok"] is True


def test_an_ask_back_is_right_only_with_the_gold_candidates_named():
    q = QUESTIONS["pr-e1-t"]
    right = result("어느 현대인가요?", outcome="clarify", candidates=("현대자동차", "현대위아", "현대백화점"))
    short = replace(right, candidates=("현대자동차",))
    assert lean.record(q, right, ragas=None)["outcome_ok"] is True
    assert lean.record(q, short, ragas=None)["outcome_ok"] is False
    assert lean.record(q, right, ragas=None)["candidates"] == ["005380", "011210", "069960"]


def test_a_turn_with_no_reply_is_an_error():
    rec = lean.record(QUESTIONS["num-002"], result("", outcome="error", stop="model_error"), ragas=None)
    assert rec["error"] == "model_error" and rec["outcome_ok"] is False


def test_a_record_keeps_the_cut_sentences_and_each_tool_calls_arguments():
    trace = (
        ToolStep("search_filings", {"query": "부채비율"}, True),
        ToolStep("calculate_metric", {"expression": "[x] / 2"}, False),
    )
    rec = lean.record(
        QUESTIONS["num-002"], result(trace=trace, cut_sentences=("이익은 50조원이다.",)), ragas=None
    )
    assert rec["cut"] == 1 and rec["cut_sentences"] == ["이익은 50조원이다."]
    assert rec["calls"] == [
        {"name": "search_filings", "args": {"query": "부채비율"}, "ok": True},
        {"name": "calculate_metric", "args": {"expression": "[x] / 2"}, "ok": False},
    ]


# ---------------------------------------------------------------- Ragas inputs and scores


def test_ragas_inputs_hold_the_answer_the_tool_texts_the_gold_answer_and_ragas_messages():
    q = QUESTIONS["num-002"]
    inputs = lean.ragas_inputs(q, result())
    assert inputs["user_input"] == q.question and inputs["reference"] == q.answer
    assert inputs["response"].startswith("삼성전자의 부채비율") and inputs["retrieved_contexts"] == [
        "삼성전자 · 사업보고서 · 재무\n부채비율 100.43%"
    ]
    kinds = [type(m) for m in inputs["messages"]]
    assert kinds == [RagasHuman, RagasAI, RagasTool, RagasAI]
    assert inputs["messages"][1].tool_calls[0].name == "search_filings"


def test_ragas_reads_each_source_with_the_company_and_report_the_agent_saw():
    # a figure's own line names no company, so a right answer about KB금융 scored 0 on faithfulness
    registry = Registry()
    figure = "[1#2:r0c0] 2025FY · 순이자이익 (연결) · 누적 · 13.07조원"
    registry.add(Source("1#2:r0c0", "figure", "KB금융", "1", "", "순이자이익", figure, "2025FY", "연결"))
    registry.add(
        Source("1#3", "passage", "KB금융", "1", "사업보고서 (2025.12)", "II. 사업의 내용", "본문", "2025FY")
    )
    given = lean.ragas_inputs(QUESTIONS["num-002"], replace(result(), registry=registry))
    assert given["retrieved_contexts"] == [
        f"KB금융 · 2025FY · 순이자이익 · 연결\n{figure}",
        "KB금융 · 사업보고서 (2025.12) · 2025FY · II. 사업의 내용\n본문",
    ]


@pytest.mark.parametrize("english", [False, True])
def test_the_line_code_adds_for_removed_sentences_is_not_graded(english):
    kept, bad = "부채비율은 100.43%입니다.", "이익은 50조원입니다."
    problem = Problem(bad, (), ("50조원",), ((),))
    shown = cut(f"{kept} {bad}", [problem], english=english)
    assert shown != kept
    inputs = lean.ragas_inputs(QUESTIONS["num-002"], result(shown))
    assert inputs["response"] == kept and inputs["messages"][-1].content == kept


def test_a_follow_ups_ragas_question_carries_its_earlier_user_turns():
    q = QUESTIONS["fu-001"]
    earlier = [t.text for t in q.turns if t.role == "user"]
    assert lean.ragas_inputs(q, result())["user_input"] == "\n".join([*earlier, q.question])


def test_ragas_scores_only_answers_and_partials_where_one_is_expected():
    assert lean.ragas_inputs(QUESTIONS["pr-a1-j"], result()) is None  # a refusal was expected
    assert lean.ragas_inputs(QUESTIONS["num-002"], result("못 찾음", outcome="refuse")) is None


class Metric:
    def __init__(self, value=None, error=None):
        self.value, self.error, self.seen = value, error, None

    async def ascore(self, **kwargs):
        self.seen = kwargs
        if self.error:
            raise self.error
        return type("MetricResult", (), {"value": self.value})()


def test_each_metric_gets_only_the_inputs_it_takes_and_a_failure_scores_none():
    inputs = lean.ragas_inputs(QUESTIONS["num-002"], result())
    metrics = {"faithfulness": Metric(0.9), "answer_relevancy": Metric(error=ValueError("bad json"))}
    scores = asyncio.run(ragas_scores.score_ragas(inputs, metrics))
    assert scores == {"faithfulness": 0.9, "answer_relevancy": None}
    assert set(metrics["faithfulness"].seen) == {"user_input", "response", "retrieved_contexts"}


def test_a_metric_that_returns_no_number_scores_none():
    given = lean.ragas_inputs(QUESTIONS["num-002"], result())  # answer accuracy: nan when no judge rated
    assert asyncio.run(ragas_scores.score_ragas(given, {"answer_accuracy": Metric(float("nan"))})) == {
        "answer_accuracy": None
    }


def test_the_agent_metrics_read_the_messages_as_user_input():
    inputs = lean.ragas_inputs(QUESTIONS["num-002"], result())
    metric = Metric(1.0)
    asyncio.run(ragas_scores.score_ragas(inputs, {"agent_goal_accuracy": metric}))
    assert set(metric.seen) == {"user_input", "reference"} and metric.seen["user_input"] == inputs["messages"]


def test_the_metric_set_has_no_tool_call_accuracy():
    assert "tool_call_accuracy" not in ragas_scores.METRICS  # the locked set has no gold tool calls (owner)
    assert set(ragas_scores.METRICS) == {
        "faithfulness",
        "answer_accuracy",
        "context_precision",
        "context_recall",
        "answer_relevancy",
        "agent_goal_accuracy",
    }


def test_ragas_spend_is_priced_from_each_replys_usage_at_haiku_rates():
    meter = ragas_scores.Meter()
    meter.add({"input_tokens": 1_000_000, "output_tokens": 0})
    meter.add({"input_tokens": 0, "output_tokens": 1_000_000, "cache_read_input_tokens": 0})
    assert meter.usd == 0.10 + 0.50 and meter.calls == 2


# ---------------------------------------------------------------- the run


def test_a_run_reads_in_compare_on_outcome_and_numbers_but_not_correctness():
    qs = [QUESTIONS["num-002"], QUESTIONS["pr-a1-j"]]
    answers = {"num-002": result(), "pr-a1-j": result("다루지 않는 회사입니다.", outcome="refuse")}
    records, stopped = lean.run(qs, lambda q: answers[q.id], lambda q, r: {"faithfulness": 1.0}, max_spend=5)
    run = lean.result_file(records, stopped, total=len(qs), meta={})
    assert stopped is None and run["complete"] is True and run["kind"] == "answer" and run["judged"] is False
    assert compare.answer_scores(run, "outcome") == {"num-002": 1.0, "pr-a1-j": 1.0}
    assert compare.answer_scores(run, "number") == {"num-002": 1.0, "pr-a1-j": None}
    try:
        compare.compare_arms([run], [run], "correct")
    except ValueError:
        pass
    else:
        raise AssertionError("an unjudged run must not be read on correctness")


def test_the_run_stops_before_a_question_once_the_spend_limit_is_reached():
    qs = [QUESTIONS["num-002"], QUESTIONS["pr-a1-j"]]
    records, stopped = lean.run(qs, lambda q: result(usd=0.6), lambda q, r: None, max_spend=0.5)
    assert len(records) == 1 and stopped is not None
    assert lean.result_file(records, stopped, total=2, meta={})["complete"] is False


def test_a_crash_on_one_question_is_recorded_and_the_run_goes_on():
    qs = [QUESTIONS["num-002"], QUESTIONS["pr-a1-j"]]

    def ask(q):
        if q.id == "num-002":
            raise RuntimeError("db down")
        return result("다루지 않는 회사입니다.", outcome="refuse")

    records, _ = lean.run(qs, ask, lambda q, r: None, max_spend=5)
    assert records[0]["error"] == "RuntimeError" and records[1]["outcome_ok"] is True


# ---------------------------------------------------------------- the real pieces, offline


def test_the_real_metrics_take_the_inputs_this_module_gives_them(monkeypatch):
    import inspect

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-key")
    monkeypatch.setenv("OPENAI_API_KEY", "test-not-a-key")
    metrics = ragas_scores.real_metrics(ragas_scores.Meter())  # builds clients only: no request is made
    assert set(metrics) == set(ragas_scores.METRICS)
    assert ragas_scores.INPUTS["answer_accuracy"] == ("user_input", "response", "reference")
    for name, metric in metrics.items():
        params = set(inspect.signature(metric.ascore).parameters)
        want = {"user_input" if k == "messages" else k for k in ragas_scores.INPUTS[name]}
        assert want <= params, (name, params)


def test_main_saves_a_run_that_compare_reads(monkeypatch, tmp_path):
    import contextlib
    import json

    @contextlib.contextmanager
    def fake_ask():
        yield lambda q: result()

    monkeypatch.setattr(lean, "real_ask", fake_ask)
    code = lean.main(["--set", "development", "--ids", "num-002", "--no-ragas", "--out", str(tmp_path)])
    saved = json.loads(next(tmp_path.glob("*_answer_lean_development.json")).read_text(encoding="utf-8"))
    assert code == 0 and saved["complete"] is True and saved["mode"] == "lean"
    assert saved["record"]["models"]["ragas"] is None and saved["testset"]["sha256"]
    assert saved["record"]["prompts"]["files"]["backend/lean/prompt.md"]
    assert compare.answer_scores(saved, "number") == {"num-002": 1.0}


def test_a_held_out_run_needs_the_flag_and_records_it(monkeypatch, tmp_path):
    import contextlib
    import json

    asked = []

    @contextlib.contextmanager
    def fake_ask():
        yield lambda q: asked.append(q.set) or result()

    monkeypatch.setattr(lean, "real_ask", fake_ask)
    args = ["--set", "held_out", "--limit", "1", "--no-ragas", "--out", str(tmp_path)]
    with pytest.raises(ValueError, match="held-out"):
        lean.main(args)
    assert asked == [] and not list(tmp_path.iterdir())
    assert lean.main([*args, "--held-out-run", "step9"]) == 0
    saved = json.loads(next(tmp_path.glob("*_answer_lean_held_out.json")).read_text(encoding="utf-8"))
    assert saved["held_out_run"] == "step9" and asked == ["held_out"]
