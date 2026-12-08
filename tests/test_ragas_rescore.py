"""Ragas rescored from a saved run (checkpoint 6b): what each pipeline's answer is read as, and that only
the metrics asked for change; fakes only (no network, no database)."""

from __future__ import annotations

import json
from contextlib import nullcontext

import pytest

from backend.agent.verify import DROPPED_LINE
from backend.lean.tools import Registry, Source
from evals import ragas_rescore as rr
from evals import ragas_scores

OLD = dict.fromkeys(ragas_scores.METRICS, 0.1) | {"factual_correctness": 0.0}
OLD.pop("answer_accuracy")
CITED = "20260310002820#1"


def saved(mode, **over):
    graded = {
        "id": "num-002",
        "outcome": "answer",
        "text": f"부채비율은 100.43%입니다 [{CITED}].",
        "calls": [{"name": "search_filings", "args": {"query": "부채비율"}, "ok": True}],
        "ragas": dict(OLD),
        "caveats": [],
        "missing": [],
        "sources": 1,
    }
    refused = {"id": "un-001", "outcome": "refuse", "text": "없습니다.", "calls": [], "ragas": None}
    return {
        "mode": mode,
        "record": {"models": {"ragas": {"model": "old"}}},
        "questions": [graded | over, refused],
    }


class FakeToolbox:
    def __init__(self, found=CITED):
        self.registry, self.found = Registry(), found

    def search_filings(self, query):
        self.registry.add(
            Source(self.found, "passage", "삼성전자", "1", "사업보고서", "재무", "부채비율 100.43%")
        )


@pytest.fixture
def scorers(monkeypatch):
    """Every Ragas scorer made, each scoring 0.9 at $0.50 an answer."""
    made = []

    class FakeRagas:
        def __init__(self, only):
            self.only, self.usd = only, 0.0
            made.append(self)

        def __call__(self, given):
            self.usd += 0.5
            return dict.fromkeys(self.only, 0.9)

    monkeypatch.setattr(ragas_scores, "RagasScorer", FakeRagas)
    monkeypatch.setattr(rr, "real_toolboxes", lambda: nullcontext(FakeToolbox))
    return made


def test_v1_is_read_without_its_notes_source_list_and_dropped_claim_line():
    r = {
        "text": "답입니다.[1]\n\n- 연결 기준입니다.\n\n출처:\n[1] https://dart.example",
        "caveats": ["정책이 바뀌었습니다."],
        "missing": ["2023년 수치", DROPPED_LINE["ko"]],
    }
    assert rr.v1_reply(r) == (
        "답입니다.[1]\n\n참고:\n- 정책이 바뀌었습니다.\n\n공시에서 찾지 못한 부분:\n- 2023년 수치"
    )


def test_replaying_the_saved_calls_gives_each_source_with_its_company_and_report():
    contexts, problems = rr.replay(saved("lean")["questions"][0], FakeToolbox())
    assert contexts == ["삼성전자 · 사업보고서 · 재무\n부채비율 100.43%"] and problems == []


def test_a_replay_that_loses_a_cited_source_says_so():
    _, problems = rr.replay(saved("lean")["questions"][0], FakeToolbox(found="20260310002820#2"))
    assert problems == [f"cited but not found again: {CITED}"]


@pytest.mark.parametrize(
    ("mode", "changed"),
    [
        ("pipeline", {"answer_accuracy"}),
        ("lean", {"answer_accuracy", "faithfulness", "context_precision", "context_recall"}),
    ],
)
def test_only_the_rescored_metrics_change_and_the_run_says_which(
    tmp_path, monkeypatch, scorers, mode, changed
):
    monkeypatch.setattr(rr, "summary_of", lambda run, records: {"n": len(records)})
    source, out = tmp_path / "run.json", tmp_path / "out.json"
    source.write_text(json.dumps(saved(mode)), encoding="utf-8")
    assert rr.main([str(source), "--out", str(out)]) == 0
    done = json.loads(out.read_text(encoding="utf-8"))
    scores = done["questions"][0]["ragas"]
    assert set(scores) == set(ragas_scores.METRICS)
    assert {m for m, v in scores.items() if v == 0.9} == changed
    assert done["questions"][1]["ragas"] is None
    assert done["record"]["models"]["ragas"] == ragas_scores.SETTINGS
    assert set(done["ragas_rescored"]["metrics"]) == changed


def test_a_saved_file_is_never_overwritten(tmp_path):
    source = tmp_path / "run.json"
    source.write_text(json.dumps(saved("pipeline")), encoding="utf-8")
    with pytest.raises(SystemExit):
        rr.main([str(source), "--out", str(source)])


def test_past_the_spend_limit_nothing_is_written(tmp_path, scorers):
    run = saved("pipeline")
    run["questions"].append(run["questions"][0] | {"id": "num-001"})
    source, out = tmp_path / "run.json", tmp_path / "out.json"
    source.write_text(json.dumps(run), encoding="utf-8")
    assert rr.main([str(source), "--out", str(out), "--max-spend", "0.4"]) == 1
    assert not out.exists()


def test_a_replay_only_run_scores_nothing(tmp_path, scorers):
    source, out = tmp_path / "run.json", tmp_path / "out.json"
    source.write_text(json.dumps(saved("lean")), encoding="utf-8")
    assert rr.main([str(source), "--out", str(out), "--replay-only"]) == 0
    assert scorers == [] and not out.exists()
