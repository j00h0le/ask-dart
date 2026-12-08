#!/usr/bin/env python3
"""Floor guard: look at this branch's changes for moves that lower the quality bar.

Port of the agent-skills floor-guard reference (constraint-driven-development) to Python.
It reads the diff between the merge base and the working tree (including new, untracked
files) and flags:

  silenced-checker   a new suppression comment (# noqa, # type: ignore, pragma: no cover, ...)
  unfinished-work    a stub, an except that swallows the error, a TODO/FIXME
  test-made-easier   a new skip or xfail
  test-deleted       a test file deleted
  assertion-removed  an assert removed from a test file that still exists, unless an assert was added
                     in its place (same hunk). Replacements are listed, not failed: no script can tell
                     a stricter assert from a weaker one, so review checks them (CONSTRAINTS.md)
  new-exception      a new row in the CONSTRAINTS.md Exceptions table
  locked-eval-edited a line changed or removed in a locked eval file (test set, corpus snapshot,
                     probe set, notes set)
                     (adding the file is fine; editing it needs the owner's OK, CLAUDE.md)
  rule-removed / threshold-loosened / threshold-removed / threshold-changed
                     a rule in CONSTRAINTS.md weakened or dropped

Tightening is silent; loosening is loud. A loosening the owner approved is listed in
scripts/floor_guard_approved.txt as "<rule> <file>" (one per line, # comments) and reported, not
failed; entries are removed once the change is on main.
Exit 0 clean, 1 violations, 2 could not run.
Usage: python scripts/floor_guard.py [--base <ref>]   (default: $CHECK_BASE or main)
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import PurePosixPath

# Pattern checks apply to code only: docs (CONSTRAINTS.md, tasks) mention these words on purpose.
CODE_SUFFIXES = {".py", ".pyi", ".sh", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".sql", ".yml", ".yaml"}
# This file and its tests contain the patterns as data.
SELF = {"scripts/floor_guard.py", "tests/test_floor_guard.py"}

SUPPRESSIONS = re.compile(
    r"#\s*noqa|#\s*type:\s*ignore|#\s*pyright:\s*ignore|pragma:\s*no\s*cover|nosemgrep|gitleaks:allow"
    r"|@ts-ignore|@ts-nocheck|@ts-expect-error|eslint-disable|biome-ignore|istanbul ignore|Stryker disable"
)
STUBS = re.compile(
    r"raise\s+NotImplementedError|^\s*except\b[^:]*:\s*(pass|\.\.\.)\s*$|\b(TODO|FIXME|XXX)\b"
    r"|throw new Error\(.*[Nn]ot implemented|catch\s*(\(\w*\))?\s*\{\s*\}"
)
SKIPS = re.compile(
    r"pytest\.mark\.(skip|skipif|xfail)|pytest\.(skip|xfail)\(|\bunittest\.skip|\.(skip|todo)\(|\bxit\("
)
ASSERTION = re.compile(r"\bassert\b|pytest\.raises|pytest\.approx|\bexpect\(")
LOCKED_EVAL = {
    "evals/testset.jsonl",
    "evals/corpus_snapshot.json",
    "evals/probes.jsonl",  # task 6a.2a
    "evals/notes_set.jsonl",  # task 6a.2b
    "evals/report_set.jsonl",  # task L.10
    "evals/research_set.jsonl",  # task L.18
}
EXCEPTION_ROW = re.compile(r"^\|\s*[WE]\d+\s*\|")
APPROVED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "floor_guard_approved.txt")

MIN_BEFORE = re.compile(r"(>=|>|≥|at least|minimum|\bmin\b|no less than|not fall|not drop)\s*$")
MAX_BEFORE = re.compile(r"(<=|<|≤|at most|maximum|\bmax\b|no more than|under|below|not grow|not exceed)\s*$")
MIN_AFTER = re.compile(r"^\s*\S*\s*(?:\|\s*)?(or more|or higher|must not fall|must not drop)")
MAX_AFTER = re.compile(r"^\s*\S*\s*(?:\|\s*)?(or less|or lower|must not grow|must not exceed)")


@dataclass
class Line:
    file: str
    text: str
    hunk: int = 0  # the diff hunk (@@) it's in: removed and added lines in one hunk replace each other


@dataclass
class Finding:
    rule: str
    file: str
    text: str


class GuardError(Exception):
    pass


def git(*args: str, diff_exit: bool = False) -> str:
    """Run git; with diff_exit, exit status 1 (files differ) still returns the output."""
    proc = subprocess.run(["git", *args], capture_output=True, text=True)
    if proc.returncode == 0 or (diff_exit and proc.returncode == 1):
        return proc.stdout
    raise GuardError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")


def collect_diff(base: str) -> str:
    top = git("rev-parse", "--show-toplevel").strip()
    os.chdir(top)
    try:
        merge_base = git("merge-base", base, "HEAD").strip()
    except GuardError as e:
        raise GuardError(f"no merge base against {base}") from e
    tracked = git("diff", "--unified=0", merge_base, "--")
    untracked = [
        git("diff", "--no-index", "--unified=0", "/dev/null", f, diff_exit=True)
        for f in git("ls-files", "--others", "--exclude-standard").splitlines()
        if f
    ]
    return tracked + "\n" + "\n".join(untracked)


def parse_diff(diff: str) -> tuple[list[Line], list[Line], list[str]]:
    """Split a unified diff into added lines, removed lines and deleted files.

    `---`/`+++` are headers only between a file's `diff` line and its first `@@` hunk.
    """
    added: list[Line] = []
    removed: list[Line] = []
    deleted: list[str] = []
    file = old_file = ""
    in_header = False
    hunk = 0

    def path_of(s: str) -> str:
        return re.sub(r"^[ab]/", "", s.strip())

    for line in diff.split("\n"):
        if line.startswith("diff "):
            in_header = True
        elif line.startswith("@@"):
            in_header = False
            hunk += 1
        elif in_header:
            if line.startswith("--- "):
                old_file = path_of(line[4:])
            elif line.startswith("+++ "):
                new_file = path_of(line[4:])
                file = old_file if new_file == "/dev/null" else new_file
                if new_file == "/dev/null":
                    deleted.append(file)
        elif line.startswith("+"):
            added.append(Line(file, line[1:], hunk))
        elif line.startswith("-"):
            removed.append(Line(file, line[1:], hunk))
    return added, removed, deleted


def is_code(f: str) -> bool:
    return PurePosixPath(f).suffix in CODE_SUFFIXES and f not in SELF


def is_test(f: str) -> bool:
    p = PurePosixPath(f)
    return f.startswith("tests/") or p.name.startswith("test_") or p.stem.endswith("_test")


def is_constraints(f: str) -> bool:
    return f.endswith("CONSTRAINTS.md")


def rule_key(text: str) -> str | None:
    s = text.strip()
    if s.startswith("|"):
        cells = [c.strip() for c in s.split("|") if c.strip()]
        return cells[0] if cells and not set(cells[0]) <= set("-: ") else None
    if re.match(r"^[-*] ", s):
        return s[2:].split(":")[0].strip()
    return None  # prose, headings, dates: not a rule


def thresholds(text: str) -> list[tuple[float, str | None]]:
    out = []
    for m in re.finditer(r"\d+(?:\.\d+)?", text):
        before = text[max(0, m.start() - 24) : m.start()].lower()
        after = text[m.end() : m.end() + 40].lower()
        if MIN_BEFORE.search(before) or MIN_AFTER.search(after):
            direction = "min"
        elif MAX_BEFORE.search(before) or MAX_AFTER.search(after):
            direction = "max"
        else:
            direction = None
        out.append((float(m.group()), direction))
    return out


def threshold_verdict(old: str, new: str) -> str | None:
    before, after = thresholds(old), thresholds(new)
    for direction in ("min", "max", None):
        was = [n for n, d in before if d == direction]
        now = [n for n, d in after if d == direction]
        for i, b in enumerate(was):
            if i >= len(now):
                return "threshold-removed"
            n = now[i]
            if n == b:
                continue
            if direction == "min" and n < b:
                return "threshold-loosened"
            if direction == "max" and n > b:
                return "threshold-loosened"
            if direction is None:
                return "threshold-changed"
    return None


def _test_assertions(lines: list[Line], deleted: list[str]) -> list[Line]:
    return [
        ln
        for ln in lines
        if is_test(ln.file) and ln.file not in deleted and ln.file not in SELF and ASSERTION.search(ln.text)
    ]


def pair_assertions(
    added: list[Line], removed: list[Line], deleted: list[str] = ()
) -> tuple[list[tuple[Line, Line]], list[Line]]:
    """Pair each removed test assertion with an assertion added in the same hunk, in order.
    Returns (replacements as (old, new), removed assertions with nothing in their place)."""
    pool: dict[tuple[str, int], list[Line]] = {}
    for ln in _test_assertions(added, list(deleted)):
        pool.setdefault((ln.file, ln.hunk), []).append(ln)
    pairs, unmatched = [], []
    for ln in _test_assertions(removed, list(deleted)):
        candidates = pool.get((ln.file, ln.hunk))
        if candidates:
            pairs.append((ln, candidates.pop(0)))
        else:
            unmatched.append(ln)
    return pairs, unmatched


def replaced_assertions(
    added: list[Line], removed: list[Line], deleted: list[str] = ()
) -> list[tuple[Line, Line]]:
    return pair_assertions(added, removed, deleted)[0]


def check(added: list[Line], removed: list[Line], deleted: list[str]) -> list[Finding]:
    findings: list[Finding] = []

    def flag(rule: str, file: str, text: str) -> None:
        findings.append(Finding(rule, file, text.strip()[:120]))

    for ln in added:
        if is_code(ln.file):
            if SUPPRESSIONS.search(ln.text):
                flag("silenced-checker", ln.file, ln.text)
            if STUBS.search(ln.text):
                flag("unfinished-work", ln.file, ln.text)
            if SKIPS.search(ln.text):
                flag("test-made-easier", ln.file, ln.text)
        if is_constraints(ln.file) and EXCEPTION_ROW.match(ln.text.strip()):
            flag("new-exception", ln.file, ln.text)

    for f in deleted:
        if is_test(f) and f not in SELF:
            flag("test-deleted", f, "file deleted")
    for ln in pair_assertions(added, removed, deleted)[1]:
        flag("assertion-removed", ln.file, ln.text)

    for f in sorted({ln.file for ln in removed if ln.file in LOCKED_EVAL}):
        flag(
            "locked-eval-edited",
            f,
            "changed or removed lines: needs the owner's OK, with the reason recorded",
        )

    removed_rules = [ln for ln in removed if is_constraints(ln.file) and rule_key(ln.text) is not None]
    added_rules = [ln for ln in added if is_constraints(ln.file) and rule_key(ln.text) is not None]
    for r in removed_rules:
        match = next((a for a in added_rules if rule_key(a.text) == rule_key(r.text)), None)
        if match is None:
            if not EXCEPTION_ROW.match(r.text.strip()):  # dropping an exception tightens the bar
                flag("rule-removed", r.file, r.text)
            continue
        verdict = threshold_verdict(r.text, match.text)
        if verdict:
            flag(verdict, r.file, f"{r.text.strip()}  ->  {match.text.strip()}")
    return findings


def load_approved(path: str = APPROVED) -> set[tuple[str, str]]:
    """(rule, file) pairs the owner approved; a missing file approves nothing."""
    if not os.path.exists(path):
        return set()
    pairs = set()
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            parts = raw.split("#", 1)[0].split()
            if len(parts) == 2:
                pairs.add((parts[0], parts[1]))
    return pairs


def split_approved(
    findings: list[Finding], approved: set[tuple[str, str]]
) -> tuple[list[Finding], list[Finding]]:
    """(still failing, approved by the owner)."""
    kept = [f for f in findings if (f.rule, f.file) not in approved]
    return kept, [f for f in findings if (f.rule, f.file) in approved]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default=os.environ.get("CHECK_BASE", "main"))
    args = parser.parse_args()
    try:
        added, removed, deleted = parse_diff(collect_diff(args.base))
    except GuardError as e:
        print(f"floor-guard: {e}", file=sys.stderr)
        return 2
    findings, allowed = split_approved(check(added, removed, deleted), load_approved())
    if allowed:
        print(f"floor-guard: {len(allowed)} owner-approved loosening(s) (scripts/floor_guard_approved.txt):")
        for f in allowed:
            print(f"  [{f.rule}] {f.file}: {f.text}")
    replaced = replaced_assertions(added, removed, deleted)
    if replaced:
        print(
            f"floor-guard: {len(replaced)} assertion(s) replaced in place;"
            " review checks each is equal or stricter:"
        )
        for old, new in replaced:
            print(f"  {old.file}: {old.text.strip()[:100]}\n    -> {new.text.strip()[:100]}")
    if not findings:
        print("floor-guard: clean")
        return 0
    print(f"floor-guard: {len(findings)} floor violation(s):", file=sys.stderr)
    for f in findings:
        print(f"  [{f.rule}] {f.file}: {f.text}", file=sys.stderr)
    if any(f.rule == "rule-removed" for f in findings):
        print(
            "\nrule-removed can also mean a rule's label changed: rename in one commit, "
            "change thresholds in another.",
            file=sys.stderr,
        )
    print(
        "\nEach is a move that lowers the bar. Fix the code, or route it through an Exceptions row "
        "in CONSTRAINTS.md with the owner's OK.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
