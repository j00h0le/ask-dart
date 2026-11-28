"""The docs lint enforces CLAUDE.md's "one home per fact" rules and stays quiet on docs that follow them."""

from pathlib import Path

import docs_lint


def write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def rules(problems: list[docs_lint.Problem]) -> list[str]:
    return [p.rule for p in problems]


# ── state.md length


def test_state_within_limit_is_clean(tmp_path):
    write(tmp_path, ".ade/state.md", "\n".join(f"line {i}" for i in range(25)) + "\n")
    assert docs_lint.check_state(tmp_path) == []


def test_state_over_limit_is_flagged(tmp_path):
    write(tmp_path, ".ade/state.md", "\n".join(f"line {i}" for i in range(26)) + "\n")
    assert rules(docs_lint.check_state(tmp_path)) == ["state-too-long"]


# ── DECISIONS.md lines

ROW = "| [0001](adr/0001-x.md) | {text} | 2026-11-23 | accepted |"


def decisions(root: Path, *texts: str) -> None:
    head = "# Decisions\n\n| ADR | Decision | Date | Status |\n|---|---|---|---|\n"
    rows = [ROW.replace("0001", f"{i + 1:04d}").format(text=t) for i, t in enumerate(texts)]
    write(root, "docs/DECISIONS.md", head + "\n".join(rows) + "\n")
    for i in range(len(texts)):
        write(
            root, f"docs/adr/{i + 1:04d}-x.md", f"# ADR {i + 1:04d}\n\nDate: 2026-11-23 · Status: accepted\n"
        )


def test_decision_line_with_settings_is_clean(tmp_path):
    decisions(tmp_path, "Hybrid fusion is RRF with k = 40 over the top 50, on Python 3.13 and BGE-M3")
    assert docs_lint.check_decisions(tmp_path) == []


def test_decision_line_with_a_score_is_flagged(tmp_path):
    decisions(
        tmp_path,
        "Vector search kept: R@10 0.61 against keyword",
        "Fast enough: p95 42 ms",
        "Covers 86% of notes facts",
    )
    assert rules(docs_lint.check_decisions(tmp_path)) == ["decision-has-result"] * 3


def test_decision_line_too_long_is_flagged(tmp_path):
    decisions(tmp_path, "word " * 70)
    assert rules(docs_lint.check_decisions(tmp_path)) == ["decision-too-long"]


def test_adr_without_a_decisions_line_is_flagged(tmp_path):
    decisions(tmp_path, "One decision")
    write(tmp_path, "docs/adr/0002-y.md", "# ADR 0002\n\nDate: 2026-11-23 · Status: accepted\n")
    assert rules(docs_lint.check_decisions(tmp_path)) == ["adr-not-indexed"]


def test_decisions_line_without_an_adr_is_flagged(tmp_path):
    decisions(tmp_path, "One decision")
    (tmp_path / "docs/adr/0001-x.md").unlink()
    assert rules(docs_lint.check_decisions(tmp_path)) == ["broken-link", "index-without-adr"]


# ── todo.md


def test_todo_with_one_open_step_is_clean(tmp_path):
    write(tmp_path, "tasks/todo.md", "# Tasks\n\n## Build step 5: X\n\n- Done 2026-11-28: short note.\n")
    assert docs_lint.check_todo(tmp_path) == []


def test_todo_with_two_steps_is_flagged(tmp_path):
    write(tmp_path, "tasks/todo.md", "# Tasks\n\n## Build step 4: X\n\n## Build step 5: Y\n")
    assert rules(docs_lint.check_todo(tmp_path)) == ["todo-holds-done-steps"]


def test_long_done_note_is_flagged(tmp_path):
    write(
        tmp_path, "tasks/todo.md", "# Tasks\n\n## Build step 5: X\n\n- Done 2026-11-28: " + "x" * 600 + "\n"
    )
    assert rules(docs_lint.check_todo(tmp_path)) == ["done-note-too-long"]


# ── links


def test_links_that_resolve_are_clean(tmp_path):
    write(tmp_path, "docs/adr/0001-x.md", "x")
    write(
        tmp_path,
        "README.md",
        "See [ADR](docs/adr/0001-x.md#context), [site](https://example.com), [top](#top).\n",
    )
    assert docs_lint.check_links(tmp_path, ["README.md"]) == []


def test_broken_link_is_flagged(tmp_path):
    write(tmp_path, "README.md", "See [ADR](docs/adr/0099-missing.md).\n")
    problems = docs_lint.check_links(tmp_path, ["README.md"])
    assert rules(problems) == ["broken-link"]
    assert "0099-missing.md" in problems[0].detail


def test_links_inside_code_are_ignored(tmp_path):
    write(tmp_path, "README.md", "```\n[x](nowhere.md)\n```\nInline `[y](nowhere.md)` too.\n")
    assert docs_lint.check_links(tmp_path, ["README.md"]) == []


# ── accepted ADRs: only the status line changes, or an Outcome is appended

ADR = "# ADR 0007: X\n\nDate: 2026-11-23 · Status: accepted\n\n## Decision\n- one\n- two\n"


def hunks(old: str, new: str) -> list[docs_lint.Hunk]:
    return docs_lint.diff_hunks(old, new)


def test_status_line_change_is_allowed():
    new = ADR.replace("Status: accepted", "Status: accepted · Superseded by ADR 0042")
    assert docs_lint.adr_edit_problems("docs/adr/0007-x.md", ADR, new) == []


def test_appended_outcome_is_allowed():
    new = ADR + "\n## Outcome (task 5.3)\n- passed\n"
    assert docs_lint.adr_edit_problems("docs/adr/0007-x.md", ADR, new) == []


def test_body_edit_of_accepted_adr_is_flagged():
    new = ADR.replace("- one", "- one, changed")
    assert rules(docs_lint.adr_edit_problems("docs/adr/0007-x.md", ADR, new)) == ["accepted-adr-edited"]


def test_append_without_outcome_heading_is_flagged():
    new = ADR + "- three\n"
    assert rules(docs_lint.adr_edit_problems("docs/adr/0007-x.md", ADR, new)) == ["accepted-adr-edited"]


def test_title_edit_is_flagged():
    new = ADR.replace("# ADR 0007: X", "# ADR 0007: Y")
    assert rules(docs_lint.adr_edit_problems("docs/adr/0007-x.md", ADR, new)) == ["accepted-adr-edited"]


def test_proposed_adr_may_change_freely():
    old = ADR.replace("accepted", "proposed")
    new = old.replace("- one", "- one, changed")
    assert docs_lint.adr_edit_problems("docs/adr/0007-x.md", old, new) == []


def test_insertion_in_the_middle_is_flagged():
    new = ADR.replace("- one\n", "- one\n- inserted\n")
    assert rules(docs_lint.adr_edit_problems("docs/adr/0007-x.md", ADR, new)) == ["accepted-adr-edited"]


def test_hunks_report_appends_at_the_end():
    (h,) = hunks("a\nb\n", "a\nb\nc\n")
    assert (h.old_start, h.old_lines, h.new_lines) == (2, [], ["c"])


# ── the whole run


def test_main_on_the_repo_passes():
    """The real docs follow the rules (without --base, ADR edits are read against HEAD only)."""
    assert docs_lint.main([]) == 0


# ── committed ADR edits, read against the merge base (what CI sees)


def _repo(root: Path) -> None:
    import subprocess

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.invalid")
    git("config", "user.name", "t")
    write(root, "docs/adr/0007-x.md", ADR)
    git("add", ".")
    git("commit", "-q", "-m", "adr")
    git("checkout", "-q", "-b", "step")
    write(root, "docs/adr/0007-x.md", ADR.replace("- one", "- one, changed"))
    git("commit", "-q", "-am", "edit an accepted adr")


def test_a_committed_edit_passes_against_head_but_not_against_the_merge_base(tmp_path):
    _repo(tmp_path)

    assert docs_lint.check_adr_edits(tmp_path) == []  # HEAD: the tree is clean
    assert rules(docs_lint.check_adr_edits(tmp_path, base="main")) == ["accepted-adr-edited"]


def test_an_edit_is_reported_once_when_both_head_and_the_base_see_it(tmp_path):
    _repo(tmp_path)
    write(tmp_path, "docs/adr/0007-x.md", ADR.replace("- two", "- two, changed too"))

    assert rules(docs_lint.check_adr_edits(tmp_path, base="main")) == ["accepted-adr-edited"]


def test_an_adr_new_on_the_branch_is_read_against_head_only(tmp_path):
    _repo(tmp_path)
    write(tmp_path, "docs/adr/0008-y.md", ADR.replace("0007", "0008"))

    problems = docs_lint.check_adr_edits(tmp_path, base="main")

    assert [(p.rule, p.path) for p in problems] == [("accepted-adr-edited", "docs/adr/0007-x.md")]


def test_an_unknown_base_cannot_run(tmp_path):
    import pytest

    _repo(tmp_path)
    with pytest.raises(RuntimeError, match="merge base"):
        docs_lint.check_adr_edits(tmp_path, base="no-such-ref")


def test_main_takes_a_base(monkeypatch):
    seen = {}
    monkeypatch.setattr(docs_lint, "run", lambda root, base=None: seen.setdefault("base", base) and [])

    assert docs_lint.main(["--base", "main"]) == 0
    assert seen["base"] == "main"


def test_edits_committed_before_the_linter_existed_are_not_judged_by_it(tmp_path):
    import subprocess

    _repo(tmp_path)  # the accepted ADR was edited on the branch, then the linter arrived
    write(tmp_path, "scripts/docs_lint.py", "# the linter\n")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "add the linter"], cwd=tmp_path, check=True)

    assert docs_lint.check_adr_edits(tmp_path, base="main") == []

    write(tmp_path, "docs/adr/0007-x.md", ADR.replace("- two", "- two, changed after"))
    subprocess.run(["git", "commit", "-q", "-am", "edit after the linter"], cwd=tmp_path, check=True)
    assert rules(docs_lint.check_adr_edits(tmp_path, base="main")) == ["accepted-adr-edited"]
