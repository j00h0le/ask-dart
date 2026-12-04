#!/usr/bin/env python3
"""Docs lint: enforce CLAUDE.md's "one home per fact" rules, so the docs don't drift again.

Flags:
  state-too-long         .ade/state.md over 25 lines (it holds current status only)
  decision-has-result    a docs/DECISIONS.md line carrying a measurement (0.61, R@10, 86%, 42 ms):
                         results live in evals/results/README.md
  decision-too-long      a DECISIONS.md line over 300 characters (one sentence each)
  adr-not-indexed        an ADR file with no DECISIONS.md line
  index-without-adr      a DECISIONS.md line whose ADR file is missing
  todo-holds-done-steps  tasks/todo.md holding more than one build step (done steps go to tasks/done.md)
  done-note-too-long     a done note in tasks/todo.md over 500 characters (about 3 lines)
  broken-link            a relative markdown link to a file that doesn't exist
  accepted-adr-edited    an accepted ADR changed anywhere but its status line ("Date: … · Status: …"),
                         or added to at its end without an "## Outcome" section (the result of a test
                         the ADR fixed in advance). A changed decision gets a new ADR instead.
  adr-deleted            an ADR file removed

ADR edits are read against HEAD (the task's uncommitted change, when check.sh task runs) and, with
--base, also against the merge base with that ref (edits already committed on the branch, which is
all CI sees), or against the commit that added this linter if that came later on the branch. An edit
both catch is reported once.
Exit 0 clean, 1 problems, 2 could not run.
Usage: python scripts/docs_lint.py [--base <ref>]   (check.sh passes $CHECK_BASE, default main)
"""

from __future__ import annotations

import difflib
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

STATE_MAX_LINES = 25
DECISION_MAX_CHARS = 300
DONE_NOTE_MAX_CHARS = 500

# Docs whose links are checked (DECISIONS.md is checked with the index, ADRs are globbed).
LINKED_DOCS = (
    "CLAUDE.md",
    "docs/COMMANDS.md",
    "README.md",
    "SPEC.md",
    "CONSTRAINTS.md",
    ".ade/state.md",
    "tasks/plan.md",
    "tasks/todo.md",
    "evals/README.md",
    "evals/results/README.md",
)

RESULT_PATTERNS = (
    re.compile(r"(?<![\d.])0\.\d+"),  # a recall-like score (Python 3.13 is not one)
    re.compile(r"R@\d"),
    re.compile(r"\d\s*%"),
    re.compile(r"\d\s*ms\b"),
)
ROW = re.compile(r"^\|\s*\[(\d{4})\]\(([^)]+)\)\s*\|(.*?)\|[^|]*\|[^|]*\|\s*$")
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
FENCE = re.compile(r"^(```|~~~).*?^\1", re.MULTILINE | re.DOTALL)
INLINE_CODE = re.compile(r"`[^`\n]*`")
ADR_FILE = re.compile(r"^(\d{4})-.+\.md$")


@dataclass(frozen=True)
class Problem:
    rule: str
    path: str
    detail: str

    def __str__(self) -> str:
        return f"  [{self.rule}] {self.path}: {self.detail}"


@dataclass(frozen=True)
class Hunk:
    old_start: int  # 0-based index into the old lines
    old_lines: list[str]
    new_lines: list[str]


def check_state(root: Path) -> list[Problem]:
    path = root / ".ade/state.md"
    if not path.exists():
        return []
    n = len(path.read_text(encoding="utf-8").splitlines())
    if n > STATE_MAX_LINES:
        return [Problem("state-too-long", ".ade/state.md", f"{n} lines, limit {STATE_MAX_LINES}")]
    return []


def check_decisions(root: Path) -> list[Problem]:
    rel = "docs/DECISIONS.md"
    path = root / rel
    if not path.exists():
        return []
    problems = check_links(root, [rel])
    indexed: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        m = ROW.match(line)
        if not m:
            continue
        number, target, text = m.group(1), m.group(2), m.group(3).strip()
        indexed[number] = target
        if len(text) > DECISION_MAX_CHARS:
            problems.append(
                Problem(
                    "decision-too-long", rel, f"ADR {number}: {len(text)} chars, limit {DECISION_MAX_CHARS}"
                )
            )
        hits = [p.search(text).group(0) for p in RESULT_PATTERNS if p.search(text)]
        if hits:
            problems.append(
                Problem("decision-has-result", rel, f"ADR {number}: {', '.join(hits)} (link the results)")
            )
    files = {m.group(1): f.name for f in (root / "docs/adr").glob("*.md") if (m := ADR_FILE.match(f.name))}
    for number in sorted(files.keys() - indexed.keys()):
        problems.append(
            Problem("adr-not-indexed", f"docs/adr/{files[number]}", "no line in docs/DECISIONS.md")
        )
    for number in sorted(indexed.keys() - files.keys()):
        problems.append(Problem("index-without-adr", rel, f"ADR {number} has no file"))
    return problems


def check_todo(root: Path) -> list[Problem]:
    rel = "tasks/todo.md"
    path = root / rel
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    problems = []
    steps = [line for line in lines if line.startswith("## Build step")]
    if len(steps) > 1:
        problems.append(
            Problem(
                "todo-holds-done-steps", rel, f"{len(steps)} build steps; move finished ones to tasks/done.md"
            )
        )
    for line in lines:
        if line.startswith("- Done") and len(line) > DONE_NOTE_MAX_CHARS:
            problems.append(
                Problem(
                    "done-note-too-long", rel, f"{len(line)} chars, limit {DONE_NOTE_MAX_CHARS}: {line[:60]}…"
                )
            )
    return problems


def _link_target(raw: str) -> str | None:
    if raw.startswith(("http://", "https://", "mailto:", "#")):
        return None
    target = raw.split("#", 1)[0]
    return re.sub(r":\d+(-\d+)?$", "", target) or None  # file.py:42 links open at a line


def check_links(root: Path, rels: list[str]) -> list[Problem]:
    problems = []
    for rel in rels:
        path = root / rel
        if not path.exists():
            continue
        text = INLINE_CODE.sub("", FENCE.sub("", path.read_text(encoding="utf-8")))
        for raw in LINK.findall(text):
            target = _link_target(raw)
            if target and not (path.parent / target).exists():
                problems.append(Problem("broken-link", rel, f"{raw} does not exist"))
    return problems


def diff_hunks(old: str, new: str) -> list[Hunk]:
    a, b = old.splitlines(), new.splitlines()
    return [
        Hunk(i1, a[i1:i2], b[j1:j2])
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes()
        if tag != "equal"
    ]


def _status_line(lines: list[str]) -> str:
    return next((line for line in lines if line.startswith("Date:")), "")


def adr_edit_problems(rel: str, old: str, new: str) -> list[Problem]:
    old_lines = old.splitlines()
    status = _status_line(old_lines)
    if "proposed" in status and "accepted" not in status:
        return []
    has_outcome = any(line.startswith("## Outcome") for line in old_lines)
    for h in diff_hunks(old, new):
        if h.old_lines and all(line.startswith("Date:") for line in h.old_lines + h.new_lines):
            continue  # the status line
        if not h.old_lines and h.old_start == len(old_lines):
            first = next((line for line in h.new_lines if line.strip()), "")
            if has_outcome or first.startswith("## Outcome"):
                continue  # an Outcome appended at the end
        where = f"line {h.old_start + 1}"
        return [
            Problem(
                "accepted-adr-edited", rel, f"{where} changed; only the status line or an appended Outcome"
            )
        ]
    return []


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)


def check_adr_edits(root: Path, base: str | None = None) -> list[Problem]:
    """Accepted ADRs edited against HEAD and, with `base`, against its merge base with HEAD."""
    refs = ["HEAD"]
    if base:
        merge_base = _git(root, "merge-base", base, "HEAD")
        if merge_base.returncode != 0:
            raise RuntimeError(f"no merge base against {base}: {merge_base.stderr.strip()}")
        refs.append(_rules_start(root, merge_base.stdout.strip()))
    problems: list[Problem] = []
    seen: set[tuple[str, str]] = set()
    for ref in refs:
        for problem in _adr_edits_since(root, ref):
            if (problem.rule, problem.path) not in seen:
                seen.add((problem.rule, problem.path))
                problems.append(problem)
    return problems


def _rules_start(root: Path, merge_base: str) -> str:
    """The merge base, or the commit that added this linter when that came later on the branch:
    edits made before the rules existed aren't judged by them."""
    added = _git(root, "log", "--diff-filter=A", "--format=%H", "--", "scripts/docs_lint.py")
    first = added.stdout.split()[-1] if added.returncode == 0 and added.stdout.split() else None
    if first and first != merge_base:
        after = _git(root, "merge-base", "--is-ancestor", merge_base, first)
        if after.returncode == 0:
            return first
    return merge_base


def _adr_edits_since(root: Path, ref: str) -> list[Problem]:
    listed = _git(root, "ls-tree", "--name-only", ref, "docs/adr/")
    if listed.returncode != 0:
        raise RuntimeError(listed.stderr.strip())
    problems = []
    for rel in listed.stdout.splitlines():
        path = root / rel
        if not path.exists():
            problems.append(Problem("adr-deleted", rel, "ADRs are superseded, never removed"))
            continue
        old = _git(root, "show", f"{ref}:{rel}").stdout
        new = path.read_text(encoding="utf-8")
        if old != new:
            problems += adr_edit_problems(rel, old, new)
    return problems


def run(root: Path, base: str | None = None) -> list[Problem]:
    adrs = sorted(str(p.relative_to(root)) for p in (root / "docs/adr").glob("*.md"))
    return (
        check_state(root)
        + check_decisions(root)
        + check_todo(root)
        + check_links(root, [*LINKED_DOCS, *adrs])
        + check_adr_edits(root, base)
    )


def main(argv: list[str]) -> int:
    base = None
    if argv[:1] == ["--base"] and len(argv) == 2:
        base = argv[1]
    elif argv:
        print(__doc__.split("Usage:")[1].strip(), file=sys.stderr)
        return 2
    top = _git(Path.cwd(), "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        print("docs-lint: not in a git repository", file=sys.stderr)
        return 2
    try:
        problems = run(Path(top.stdout.strip()), base)
    except RuntimeError as e:
        print(f"docs-lint: could not run: {e}", file=sys.stderr)
        return 2
    if problems:
        print(f'docs-lint: {len(problems)} problem(s) (CLAUDE.md, "One home per fact"):')
        for p in problems:
            print(p)
        return 1
    print("docs-lint: clean")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
