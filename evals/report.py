"""Render the layer table in `evals/results/README.md` from the saved runs, so its numbers can't drift.

    uv run python -m evals.report            # rewrite the table between the report markers
    uv run python -m evals.report --check    # exit 1 if the table differs from the runs (check.sh task)

Which runs make a row, and their labels, live in `evals/results/rows.json` (row, label, file, style:
"target" for the rows a target is read on, "historical" for superseded runs, or "plain"). Every number
comes from the run's own `summary` (Korean questions; English duplicates in their own column) and
`latency` (per search, recorded since task 4.7); a run without a value leaves the cell empty.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

RESULTS_DIR = Path(__file__).parent / "results"
START = "<!-- report:layers start -->"
END = "<!-- report:layers end -->"
K_VALUES = ("5", "10", "20", "50")
STYLES = {"target": "**{}**", "historical": "*{}*", "plain": "{}"}

HEADER = (
    "| Layer | Run | n | R@5 | R@10 | R@20 | R@50 | English R@10 (n) | Search median / p95 ms |\n"
    "|---|---|---|---|---|---|---|---|---|\n"
)


def _cell(stats: dict | None, interval: bool = True) -> str:
    if not stats:
        return ""
    mean = f"{stats['mean']:.2f}"
    return f"{mean} [{stats['ci_low']:.2f}–{stats['ci_high']:.2f}]" if interval else mean


def _all(summary: dict, language: str, k: str) -> dict | None:
    return summary.get(language, {}).get(k, {}).get("all")


def _row(spec: dict, results: Path) -> str:
    style = spec.get("style", "plain")
    if style not in STYLES:
        raise ValueError(f"row {spec['row']}: unknown style {style!r} (use {', '.join(STYLES)})")
    run = json.loads((results / spec["file"]).read_text(encoding="utf-8"))
    summary = run["summary"]
    ko10 = _all(summary, "ko", "10")
    en10 = _all(summary, "en", "10")
    lat = run.get("latency") or {}
    timing = f"{lat['median_ms']:.0f} / {lat['p95_ms']:.0f}" if lat.get("median_ms") is not None else ""
    english = f"{_cell(en10, interval=False)} ({en10['n']})" if en10 else ""
    cells = [
        STYLES[style].format(f"{spec['row']}. {spec['label']}"),
        f"`{spec['file']}`",
        str(ko10["n"]) if ko10 else "",
        *(_cell(_all(summary, "ko", k)) for k in K_VALUES),
        english,
        timing,
    ]
    return "| " + " | ".join(cells) + " |"


def render(rows: list[dict], results: Path = RESULTS_DIR) -> str:
    return HEADER + "".join(_row(spec, results) + "\n" for spec in rows)


def update(doc: str, table: str) -> str:
    if START not in doc or END not in doc:
        raise ValueError(f"the README needs the report markers {START} and {END}")
    head, rest = doc.split(START, 1)
    _, tail = rest.split(END, 1)
    return f"{head}{START}\n{table}{END}{tail}"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.report", description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if the README table is out of date")
    parser.add_argument("--results", type=Path, default=RESULTS_DIR)
    parser.add_argument("--readme", type=Path, default=None)
    args = parser.parse_args(argv)
    readme = args.readme or args.results / "README.md"
    rows = json.loads((args.results / "rows.json").read_text(encoding="utf-8"))
    doc = readme.read_text(encoding="utf-8")
    new = update(doc, render(rows, args.results))
    if args.check:
        if new != doc:
            print(f"{readme}: layer table out of date; run `uv run python -m evals.report`", file=sys.stderr)
            return 1
        return 0
    readme.write_text(new, encoding="utf-8")
    print(f"wrote {len(rows)} rows to {readme}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
