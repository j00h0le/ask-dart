"""The floor guard flags each move that lowers the bar, and stays quiet on clean or tightening changes."""

import subprocess

import pytest

import floor_guard


def diff(path: str, added=(), removed=(), deleted=False) -> str:
    lines = [
        f"diff --git a/{path} b/{path}",
        f"--- a/{path}",
        "+++ /dev/null" if deleted else f"+++ b/{path}",
    ]
    lines.append("@@ -1 +1 @@")
    lines += [f"-{t}" for t in removed] + [f"+{t}" for t in added]
    return "\n".join(lines) + "\n"


def rules(*diffs: str) -> list[str]:
    return [f.rule for f in floor_guard.check(*floor_guard.parse_diff("".join(diffs)))]


@pytest.mark.parametrize(
    "line",
    [
        "x = foo()  # noqa: E501",
        "y: int = bar()  # type: ignore",
        "if debug:  # pragma: no cover",
        "eval(s)  # nosemgrep",
        'KEY = "abc"  # gitleaks:allow',
    ],
)
def test_new_suppression_is_flagged(line):
    assert rules(diff("backend/x.py", added=[line])) == ["silenced-checker"]


@pytest.mark.parametrize(
    "line",
    [
        "    raise NotImplementedError",
        "    except Exception: pass",
        "    except ValueError: ...",
        "# TODO later",
    ],
)
def test_unfinished_work_is_flagged(line):
    assert rules(diff("backend/x.py", added=[line])) == ["unfinished-work"]


@pytest.mark.parametrize(
    "line", ["@pytest.mark.skip(reason='flaky')", "@pytest.mark.xfail", "    pytest.skip('no')"]
)
def test_new_skip_is_flagged(line):
    assert rules(diff("tests/test_x.py", added=[line])) == ["test-made-easier"]


def test_deleted_test_file_is_flagged():
    assert rules(diff("tests/test_x.py", removed=["def test_a(): assert 1"], deleted=True)) == [
        "test-deleted"
    ]


def test_removed_assertion_is_flagged():
    assert rules(diff("tests/test_x.py", removed=["    assert total == 3"])) == ["assertion-removed"]


def test_assertion_edited_in_place_is_not_flagged_but_listed_for_review():
    edit = diff(
        "tests/test_x.py", removed=["    assert calls == [(q, 20)]"], added=["    assert calls == [(q, 50)]"]
    )
    added, removed, _ = floor_guard.parse_diff(edit)

    assert floor_guard.check(added, removed, []) == []
    assert [
        (old.text.strip(), new.text.strip()) for old, new in floor_guard.replaced_assertions(added, removed)
    ] == [("assert calls == [(q, 20)]", "assert calls == [(q, 50)]")]


def test_fewer_assertions_after_an_edit_flags_the_ones_left_over():
    edit = diff(
        "tests/test_x.py",
        removed=["    assert a == 1", "    assert b == 2"],
        added=["    assert a == 1 and b == 2"],
    )
    findings = floor_guard.check(*floor_guard.parse_diff(edit))
    assert [(f.rule, f.text) for f in findings] == [("assertion-removed", "assert b == 2")]


def test_an_assertion_added_elsewhere_does_not_cover_one_removed():
    two_hunks = (
        "diff --git a/tests/test_x.py b/tests/test_x.py\n"
        "--- a/tests/test_x.py\n"
        "+++ b/tests/test_x.py\n"
        "@@ -3 +2,0 @@\n"
        "-    assert total == 3\n"
        "@@ -40,0 +40 @@\n"
        "+    assert other is not None\n"
    )
    assert rules(two_hunks) == ["assertion-removed"]


def test_an_assertion_replaced_by_plain_code_is_flagged():
    edit = diff("tests/test_x.py", removed=["    assert total == 3"], added=["    print(total)"])
    assert rules(edit) == ["assertion-removed"]


def test_docs_may_mention_patterns():
    assert rules(diff("CONSTRAINTS.md", added=["- No new `# noqa` or TODO stubs"])) == []


def test_new_exception_row_is_flagged():
    row = "| W1 | coverage | backend/x.py | reason | The owner | 2027-02-21 |"
    assert rules(diff("CONSTRAINTS.md", added=[row])) == ["new-exception"]


def test_removing_an_exception_is_silent():
    row = "| W1 | coverage | backend/x.py | reason | The owner | 2027-02-21 |"
    assert rules(diff("CONSTRAINTS.md", removed=[row])) == []


def test_lowered_minimum_is_flagged():
    old = "| Changed-line coverage | at least 80% of changed lines | diff-cover | task end |"
    new = "| Changed-line coverage | at least 70% of changed lines | diff-cover | task end |"
    assert rules(diff("CONSTRAINTS.md", removed=[old], added=[new])) == ["threshold-loosened"]


def test_raised_maximum_is_flagged():
    old = "| Task check time | under 90 seconds | check.sh task | task end |"
    new = "| Task check time | under 300 seconds | check.sh task | task end |"
    assert rules(diff("CONSTRAINTS.md", removed=[old], added=[new])) == ["threshold-loosened"]


def test_tightening_is_silent():
    old = "| Changed-line coverage | at least 80% of changed lines | diff-cover | task end |"
    new = "| Changed-line coverage | at least 90% of changed lines | diff-cover | task end |"
    assert rules(diff("CONSTRAINTS.md", removed=[old], added=[new])) == []


def test_removed_rule_is_flagged():
    old = "| Secrets | no secrets in source | gitleaks | every edit |"
    assert rules(diff("CONSTRAINTS.md", removed=[old])) == ["rule-removed"]


@pytest.mark.parametrize(
    "path",
    [
        "evals/testset.jsonl",
        "evals/corpus_snapshot.json",
        "evals/probes.jsonl",
        "evals/notes_set.jsonl",
        "evals/report_set.jsonl",
        "evals/research_set.jsonl",
    ],
)
def test_editing_the_locked_eval_files_is_flagged(path):
    edit = diff(path, added=['{"id": "q1", "answer": "new"}'], removed=['{"id": "q1", "answer": "old"}'])
    assert rules(edit) == ["locked-eval-edited"]
    assert rules(diff(path, removed=['{"id": "q1"}'], deleted=True)) == ["locked-eval-edited"]


def test_creating_the_locked_eval_files_is_silent():
    assert rules(diff("evals/testset.jsonl", added=['{"id": "q1"}'])) == []


def test_header_like_content_lines_are_content():
    # Inside a hunk, "+++x" is an added line "++x", not a file header.
    text = "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n+++x  # noqa\n"
    assert rules(text) == ["silenced-checker"]


def test_clean_change_passes():
    assert (
        rules(diff("backend/x.py", added=["def f():", "    return 1"], removed=["def f(): return 0"])) == []
    )


def test_no_merge_base_exits_2(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["floor_guard.py", "--base", "nonexistent"])
    assert floor_guard.main() == 2


def test_owner_approved_findings_are_reported_not_failed(tmp_path):
    approved = tmp_path / "approved.txt"
    approved.write_text("# owner, 2026-12-07\nrule-removed CONSTRAINTS.md\n", encoding="utf-8")
    findings = [
        floor_guard.Finding("rule-removed", "CONSTRAINTS.md", "| Coverage: project | ..."),
        floor_guard.Finding("rule-removed", "other.md", "| X | ..."),
        floor_guard.Finding("test-deleted", "CONSTRAINTS.md", "file deleted"),
    ]
    kept, allowed = floor_guard.split_approved(findings, floor_guard.load_approved(str(approved)))
    assert [(f.rule, f.file) for f in kept] == [
        ("rule-removed", "other.md"),
        ("test-deleted", "CONSTRAINTS.md"),
    ]
    assert [(f.rule, f.file) for f in allowed] == [("rule-removed", "CONSTRAINTS.md")]


def test_a_missing_approved_file_approves_nothing(tmp_path):
    assert floor_guard.load_approved(str(tmp_path / "none.txt")) == set()
