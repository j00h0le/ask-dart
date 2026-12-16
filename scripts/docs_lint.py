#!/usr/bin/env python3
"""Docs lint: a few checks that keep the docs consistent (CLAUDE.md, "One home per fact").

Flags:
  state-too-long     .ade/state.md over 25 lines (it holds current status only)
  adr-not-indexed    an ADR file with no docs/DECISIONS.md line
  index-without-adr  a DECISIONS.md line whose ADR file is missing
  broken-link        a relative markdown link to a file that doesn't exist

Format rules (ADR length, one-sentence index lines, one step in tasks/todo.md, done-note length,
accepted ADRs left unedited) were dropped on 2026-12-07 (owner: CLAUDE.md's framework-first rule).
Exit 0 clean, 1 problems, 2 could not run.
Usage: python scripts/docs_lint.py
"""

from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

STATE_MAX_LINES = 25

# Docs whose links are checked (DECISIONS.md is checked with the index, ADRs are globbed).
LINKED_DOCS = (
    "CLAUDE.md",
    "docs/COMMANDS.md",
    "README.md",
    "docs/COMPARISON.md",
    "SPEC.md",
    "CONSTRAINTS.md",
    ".ade/state.md",
    "tasks/plan.md",
    "tasks/todo.md",
    "evals/README.md",
    "evals/results/README.md",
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
    indexed = {m.group(1) for line in path.read_text(encoding="utf-8").splitlines() if (m := ROW.match(line))}
    files = {m.group(1): f.name for f in (root / "docs/adr").glob("*.md") if (m := ADR_FILE.match(f.name))}
    for number in sorted(files.keys() - indexed):
        problems.append(
            Problem("adr-not-indexed", f"docs/adr/{files[number]}", "no line in docs/DECISIONS.md")
        )
    for number in sorted(indexed - files.keys()):
        problems.append(Problem("index-without-adr", rel, f"ADR {number} has no file"))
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


def run(root: Path) -> list[Problem]:
    adrs = sorted(str(p.relative_to(root)) for p in (root / "docs/adr").glob("*.md"))
    return check_state(root) + check_decisions(root) + check_links(root, [*LINKED_DOCS, *adrs])


def main(argv: list[str]) -> int:
    if argv:
        print(__doc__.split("Usage:")[1].strip(), file=sys.stderr)
        return 2
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if top.returncode != 0:
        print("docs-lint: not in a git repository", file=sys.stderr)
        return 2
    problems = run(Path(top.stdout.strip()))
    if problems:
        print(f"docs-lint: {len(problems)} problem(s):")
        for p in problems:
            print(p)
        return 1
    print("docs-lint: clean")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
