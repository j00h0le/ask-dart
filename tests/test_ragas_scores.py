"""Ragas for both pipelines (task L.8): v1's answers scored with v2's metrics and settings, the run's spend
limit, and the paired read in `evals.compare`; fakes only (no network)."""

from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from backend.agent.citations import Registry, Source
from backend.agent.verify import DROPPED_LINE
from evals import answer as ae
from evals import compare, ragas_scores
from tests.test_answer_eval import QUESTIONS, R, answer, q_with, result, run_cli


class FakeRagas:
    """Scores every gradable answer the same."""

    settings = ragas_scores.SETTINGS
    calls = 0
    usd = 0.0

    def __init__(self, usd=0.01, value=0.5):
        self.each, self.value, self.seen = usd, value, []

    def __call__(self, inputs):
        if inputs is None:
            return None
        self.seen.append(inputs)
        self.usd += self.each
        return dict.fromkeys(ragas_scores.METRICS, self.value)


# ---------- what v1 gives the metrics ----------


def test_v1_is_scored_on_its_reply_without_the_source_list_and_on_what_it_read():
    ans = replace(
        answer(missing=("2023년 부채비율",)), citations=("[1] 삼성전자 사업보고서 https://dart.example",)
    )
    inputs = ae.ragas_inputs(QUESTIONS["num-002"], result(ans=ans))
    assert inputs["response"].startswith("삼성전자의 부채비율은 100.43%입니다.")
    assert "2023년 부채비율" in inputs["response"] and "dart.example" not in inputs["response"]
    assert inputs["retrieved_contexts"] == ["본문"] and inputs["reference"] == QUESTIONS["num-002"].answer


def test_v1s_code_written_lines_are_not_graded_but_the_models_caveats_and_gaps_are():
    ans = replace(
        answer(missing=("2023년 부채비율", DROPPED_LINE["ko"])),
        notes=("재무 수치는 연결 기준입니다.",),
        caveats=("회계정책이 바뀌었습니다.",),
    )
    response = ae.ragas_inputs(QUESTIONS["num-002"], result(ans=ans))["response"]
    assert "연결 기준입니다" not in response and DROPPED_LINE["ko"] not in response
    assert "회계정책이 바뀌었습니다." in response and "2023년 부채비율" in response


def test_v1s_calculations_are_in_its_contexts_as_v2s_are():
    reg = Registry()
    reg.add(Source("calc:1", "calculation", None, "삼성전자", None, (), detail="130.62 ÷ 436.32 = 29.94%"))
    operand = SimpleNamespace(basis="연결", period="2025FY")
    evidence = SimpleNamespace(
        registry=reg, texts={f"{R}#4": "본문"}, ledger=SimpleNamespace(get=lambda i: operand)
    )
    ans = replace(answer(), calculations=(SimpleNamespace(id="calc:1"),))
    contexts = ae.ragas_inputs(QUESTIONS["num-002"], result(ans=ans, evidence=evidence))["retrieved_contexts"]
    assert contexts[0] == "본문" and "29.94%" in contexts[1]


def test_v1s_goal_accuracy_reads_the_question_and_the_final_reply():
    q = QUESTIONS["fu-001"]
    inputs = ae.ragas_inputs(q, result())
    asked = "\n".join([*(t.text for t in q.turns if t.role == "user"), q.question])
    assert [m.content for m in inputs["messages"]] == [asked, inputs["response"]]


def test_v1_refusals_and_questions_that_expect_one_are_not_graded():
    assert ae.ragas_inputs(QUESTIONS["pr-a1-j"], result()) is None
    assert ae.ragas_inputs(QUESTIONS["num-002"], result("refuse")) is None
    assert ae.ragas_inputs(QUESTIONS["num-002"], result("error", ans=None)) is None


# ---------- v1's run ----------


def test_a_v1_run_with_ragas_saves_the_scores_settings_and_spend_and_skips_our_judge(tmp_path, monkeypatch):
    monkeypatch.setattr(ragas_scores, "RagasScorer", FakeRagas)
    monkeypatch.setattr(ae, "ragas_inputs", lambda q, r: {"user_input": q.question})
    assert run_cli(tmp_path, monkeypatch, "--ragas") == 0
    saved = json.loads(next(tmp_path.glob("*_answer_development.json")).read_text())
    assert saved["judged"] is False and saved["questions"][0]["judge"] is None
    assert saved["questions"][0]["ragas"]["faithfulness"] == 0.5
    assert saved["summary"]["all"]["ragas"]["faithfulness"] == {"mean": 0.5, "n": 2}
    assert saved["record"]["models"]["ragas"] == ragas_scores.SETTINGS
    assert saved["spend"]["ragas_usd"] == 0.02


def test_ragas_spend_counts_toward_a_v1_runs_limit():
    qs = [q_with(id=f"q{i}") for i in range(5)]
    records, stopped = ae.run(
        qs, lambda q: result(), None, stored=lambda k: set(), max_spend=0.2, ragas=FakeRagas(usd=0.2)
    )
    assert len(records) == 1 and "spend cap" in stopped


# ---------- the paired read ----------


def ragas_run(scores, settings=ragas_scores.SETTINGS):
    return {
        "kind": "answer",
        "testset": {"sha256": "t"},
        "snapshot": {"sha256": "s"},
        "record": {"models": {"ragas": settings}},
        "questions": [
            {"id": i, "expected": "answer", "outcome": "answer", "ragas": s and {"faithfulness": s}}
            for i, s in scores.items()
        ],
    }


def test_compare_pairs_a_ragas_metric_on_the_questions_both_runs_scored():
    a, b = ragas_run({"x": 0.5, "y": 0.5, "z": None}), ragas_run({"x": 1.0, "y": 0.5, "z": 1.0})
    paired, _ = compare.compare(a, b, 10, metric="faithfulness")
    assert paired.n == 2 and paired.mean_difference == pytest.approx(0.25)
    assert paired.only_in_one == ["z"]
    arms, _ = compare.compare_arms([a], [b], "faithfulness")
    assert arms.paired.n == 2


@pytest.mark.parametrize(
    "other",
    [
        None,  # run without Ragas
        {k: v for k, v in ragas_scores.SETTINGS.items() if k != "factual_correctness"},  # before L.8: F1
        ragas_scores.SETTINGS | {"model": "another"},
    ],
)
def test_compare_refuses_ragas_scores_made_with_different_settings(other):
    a, b = ragas_run({"x": 0.5}, other), ragas_run({"x": 1.0})
    for read in (lambda: compare.compare(a, b, 10, metric="faithfulness"),
                 lambda: compare.compare_arms([a], [b], "faithfulness")):  # fmt: skip
        with pytest.raises(ValueError, match="Ragas"):
            read()


# ---------- both probe halves, for the checkpoint's runs ----------


def test_both_probe_halves_run_only_when_asked_for(tmp_path, monkeypatch):
    def halves(*extra):
        argv = ("--set", "probe", "--ids", *extra)
        out = tmp_path / "-".join(extra)
        run_cli(out, monkeypatch, *argv)
        return len(json.loads(next(out.glob("*.json")).read_text())["questions"])

    assert halves("pr-a1-t") == 1
    with pytest.raises(ValueError):
        halves("pr-a1-j")  # the judging half isn't read by default
    assert halves("pr-a1-t", "pr-a1-j", "--half", "both") == 2
