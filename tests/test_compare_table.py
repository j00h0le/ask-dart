"""The comparison by question type (task 9.2): `evals.compare --by-type`."""

import json
from pathlib import Path

import pytest

from evals import compare

RESULTS = Path(compare.__file__).parent / "results"
V1 = RESULTS / "2026-12-08T132126_answer_development-probe-both_rescored.json"
V2 = RESULTS / "2026-12-08T152259_answer_lean_development-probe_rescored.json"


def question(qid, **changes):
    base = {"id": qid, "set": "held_out", "type": "number", "language": "ko", "expected": "answer"}
    scored = {"outcome_ok": True, "error": None, "numbers": {"ok": True}, "seconds": 2.0, "cost_usd": 0.001}
    return base | scored | changes


def run(*questions, **changes):
    shas = {"testset": {"sha256": "t"}, "snapshot": {"sha256": "s"}, "context_figures": {"sha256": "c"}}
    return {"kind": "answer", "questions": list(questions)} | shas | changes


def test_checkpoint_6bs_published_table_comes_out_of_its_saved_runs(capsys):
    assert compare.main([str(V1), str(V2), "--by-type"]) == 0
    rows = [line for line in capsys.readouterr().out.splitlines() if line.startswith("|")]
    published = (RESULTS / "README.md").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 11  # two header lines, six groups, all, and the two sets
    assert [r for r in rows if r not in published] == []


def test_a_question_only_one_run_has_is_left_out_and_said():
    a, b = run(question("q1"), question("q2")), run(question("q1"), complete=False)
    table, warnings = compare.by_type(a, b)
    assert "| Lookups (1) | 1 → 1 |" in table
    assert any("q2" in w for w in warnings) and any("incomplete" in w for w in warnings)


def test_an_error_is_a_miss_and_its_time_is_not_counted():
    a = run(question("q1"), question("q2", seconds=4.0))
    b = run(
        question("q1"), question("q2", error="Timeout", outcome_ok=False, numbers={"ok": False}, seconds=0.0)
    )
    table, _ = compare.by_type(a, b)
    assert "| Lookups (2) | 2 → 1 |" in table and "| 2.0 → 2.0 |" in table


def test_a_group_with_no_figures_shows_dashes_and_a_single_set_gets_no_row_of_its_own():
    refusal = question("q1", type="number", expected="refuse", numbers=None)
    table, _ = compare.by_type(run(refusal), run(refusal))
    assert "| Refusals and ask-backs (1) | 1 → 1 | +0.00 [+0.00, +0.00] | – | – |" in table
    assert "Lookups" not in table and "Held-out" not in table


def test_the_table_is_for_two_answer_runs(tmp_path):
    retrieval = tmp_path / "r.json"
    retrieval.write_text(json.dumps({"questions": []}), encoding="utf-8")
    with pytest.raises(SystemExit):
        compare.main([str(retrieval), str(retrieval), "--by-type"])
