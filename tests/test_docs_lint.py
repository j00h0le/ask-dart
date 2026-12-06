"""The docs lint flags a long state file, ADRs and index lines out of step, and broken links."""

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


# ── DECISIONS.md index

ROW = "| [0001](adr/0001-x.md) | {text} | 2026-11-23 | accepted |"


def decisions(root: Path, *texts: str) -> None:
    head = "# Decisions\n\n| ADR | Decision | Date | Status |\n|---|---|---|---|\n"
    rows = [ROW.replace("0001", f"{i + 1:04d}").format(text=t) for i, t in enumerate(texts)]
    write(root, "docs/DECISIONS.md", head + "\n".join(rows) + "\n")
    for i in range(len(texts)):
        write(
            root, f"docs/adr/{i + 1:04d}-x.md", f"# ADR {i + 1:04d}\n\nDate: 2026-11-23 · Status: accepted\n"
        )


def test_index_in_step_with_the_adrs_is_clean(tmp_path):
    decisions(tmp_path, "One decision", "A long line with a score of 0.61 is fine now " * 10)
    assert docs_lint.check_decisions(tmp_path) == []


def test_adr_without_a_decisions_line_is_flagged(tmp_path):
    decisions(tmp_path, "One decision")
    write(tmp_path, "docs/adr/0002-y.md", "# ADR 0002\n\nDate: 2026-11-23 · Status: accepted\n")
    assert rules(docs_lint.check_decisions(tmp_path)) == ["adr-not-indexed"]


def test_decisions_line_without_an_adr_is_flagged(tmp_path):
    decisions(tmp_path, "One decision")
    (tmp_path / "docs/adr/0001-x.md").unlink()
    assert rules(docs_lint.check_decisions(tmp_path)) == ["broken-link", "index-without-adr"]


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


# ── the real repo


def test_main_on_the_repo_passes():
    assert docs_lint.main([]) == 0


def test_main_refuses_arguments():
    assert docs_lint.main(["--base", "main"]) == 2
