#!/usr/bin/env python3
"""Turn a Semgrep JSON report into a pass/fail verdict.

`semgrep scan` can exit 0 even with findings, and a scan that errored can look clean.
Port of the agent-skills quality-gate (semgrep half).
Exit 0: nothing at high or above; 1: blocking findings; 2: unusable or incomplete report.
Usage: python scripts/semgrep_gate.py <semgrep-report.json> [--allow-empty]
"""

from __future__ import annotations

import json
import sys

ALLOWED = {"INFO", "WARNING", "ERROR", "LOW", "MEDIUM", "HIGH", "CRITICAL"}
BLOCKING = {"ERROR", "HIGH", "CRITICAL"}  # ERROR is the legacy name for high


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    allow_empty = "--allow-empty" in argv  # a diff with no code files scans nothing, legitimately
    if len(args) != 1:
        print("semgrep-gate: usage: semgrep_gate.py <report.json> [--allow-empty]", file=sys.stderr)
        return 2
    try:
        with open(args[0], encoding="utf-8") as fh:
            report = json.load(fh)
        results, errors = report["results"], report["errors"]
        scanned = report["paths"]["scanned"]
        if not isinstance(results, list) or errors or (not scanned and not allow_empty):
            raise ValueError("incomplete scan")
        levels = [r["extra"]["severity"] for r in results]
        if any(level not in ALLOWED for level in levels):
            raise ValueError("unknown severity")
    except (OSError, ValueError, KeyError, TypeError):
        print(
            "semgrep-gate: unreadable, incomplete or unsupported report; check the scanner output",
            file=sys.stderr,
        )
        return 2
    blocking = [r for r in results if r["extra"]["severity"] in BLOCKING]
    print(f"semgrep: {len(levels)} findings, {len(blocking)} blocking")
    for r in blocking:
        print(
            f"  [{r['extra']['severity']}] {r['path']}:{r['start']['line']} {r['check_id']}", file=sys.stderr
        )
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
