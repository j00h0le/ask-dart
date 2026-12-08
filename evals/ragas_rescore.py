"""Ragas scored again from a saved answer run, without asking either pipeline again (checkpoint 6b).

    uv run --group embed python -m evals.ragas_rescore <run>.json --out <new file>.json
        [--replay-only] [--max-spend 2]

- **v1:** answer accuracy, from the saved answer.
- **v2:** answer accuracy, and the three metrics that read sources (faithfulness, context precision and
  recall). A run saves its tool calls, not its sources, so the calls are replayed on the corpus snapshot
  (local stack, BGE-M3, reranks from the disk cache where it has them) to rebuild them.

Every other score stays as saved. `--replay-only` replays and lists the differences, with no model call. A
source the answer cites that the replay doesn't find stops the rescore. Run `evals.answer rescore` first for
the figure check; this reads its output too. Never overwrites a file, and writes nothing past `--max-spend`.

Checkpoint 6b's `*_rescored.json` files were made by one-off scripts with this method; Ragas's judge is a
model, so a new rescore lands near their scores, not exactly on them.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

from backend.agent.verify import is_drop_line
from backend.lean.check import without_cut_note
from backend.lean.tools import Toolbox
from evals import ragas_scores
from evals.answer import FILES
from evals.lean import REPO, _context, real_toolboxes
from evals.testset import load_testset

FROM_ANSWER = ("answer_accuracy",)
FROM_SOURCES = ("faithfulness", "context_precision", "context_recall")
_CITED = re.compile(r"\[([^\[\]]+)\]")
_SOURCE_ID = re.compile(r"\d{14}#|calc:|expr:")


def v1_reply(r: dict[str, Any]) -> str:
    """A saved v1 answer as `evals.answer.ragas_inputs` gives it: claims, caveats and gaps, without the
    lines code adds or the source list."""
    english = "\n\nSources:\n" in r["text"]
    parts = [r["text"].split("\n\n", 1)[0]]
    gaps = [m for m in r["missing"] if not is_drop_line(m)]
    for head, lines in (
        ("Note:" if english else "참고:", r["caveats"]),
        ("Not found in the filings:" if english else "공시에서 찾지 못한 부분:", gaps),
    ):
        if lines:
            parts.append(head + "\n" + "\n".join(f"- {line}" for line in lines))
    return "\n\n".join(parts)


def replay(r: dict[str, Any], toolbox: Toolbox) -> tuple[list[str], list[str]]:
    """The sources a saved v2 answer's tool calls return, as Ragas reads them, and what went wrong."""
    problems = []
    for call in r["calls"]:
        try:
            getattr(toolbox, call["name"])(**call["args"])
        except Exception as e:  # a call that failed in the run fails here too
            if call["ok"]:
                problems.append(f"{call['name']} failed: {type(e).__name__}: {str(e)[:150]}")
    registry = toolbox.registry
    cited = {i.strip() for group in _CITED.findall(r["text"]) for i in group.split(",")}
    lost = sorted(i for i in cited if _SOURCE_ID.match(i) and registry.get(i) is None)
    problems += [f"cited but not found again: {i}" for i in lost]
    return [_context(s) for i in registry.ids() if (s := registry.get(i)) is not None], problems


def summary_of(run: dict[str, Any], records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    from evals import answer, lean

    return (lean if run.get("mode") == "lean" else answer).summarise(records)


def main(argv: Sequence[str] | None = None) -> int:
    from dotenv import load_dotenv

    parser = argparse.ArgumentParser(
        prog="python -m evals.ragas_rescore", description="Score a saved run with Ragas again."
    )
    parser.add_argument("run", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="a new file")
    parser.add_argument("--replay-only", action="store_true", help="v2: rebuild the sources, score nothing")
    parser.add_argument("--max-spend", type=float, default=2.0, help="Ragas, in dollars")
    args = parser.parse_args(argv)
    if args.out.exists():
        parser.error(f"{args.out} exists")
    load_dotenv(REPO / ".env")
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr, format="%(levelname)s %(name)s %(message)s")
    run = json.loads(args.run.read_text(encoding="utf-8"))
    lean = run.get("mode") == "lean"
    if args.replay_only and not lean:
        parser.error("only a v2 run has tool calls to replay")
    graded = [r for r in run["questions"] if r.get("ragas")]

    contexts: dict[str, list[str]] = {}
    if lean:
        failed = False
        with real_toolboxes() as new_toolbox:
            for r in graded:
                contexts[r["id"]], problems = replay(r, new_toolbox())
                failed = failed or bool(problems)
                if len(contexts[r["id"]]) != r["sources"]:
                    problems.append(f"{r['sources']} sources in the run, {len(contexts[r['id']])} now")
                for problem in problems:
                    print(f"{r['id']}: {problem}")
        print(f"replayed {len(graded)} answers")
        if failed or args.replay_only:
            return int(failed)

    names = FROM_ANSWER + (FROM_SOURCES if lean else ())
    questions = {q.id: q for path in FILES.values() for q in load_testset(path)}
    ragas = ragas_scores.RagasScorer(only=names)
    for r in graded:
        if ragas.usd >= args.max_spend:
            print(f"stopped at ${ragas.usd:.2f}: nothing written", file=sys.stderr)
            return 1
        reply = without_cut_note(r["text"]) if lean else v1_reply(r)
        given = ragas_scores.inputs(questions[r["id"]], r["outcome"], reply, contexts.get(r["id"], []))
        scores = r["ragas"] | (ragas(given) or dict.fromkeys(names))
        r["ragas"] = {m: scores.get(m) for m in ragas_scores.METRICS}
    run["record"]["models"]["ragas"] = ragas_scores.SETTINGS
    run["ragas_rescored"] = {"from": args.run.name, "on": date.today().isoformat(), "metrics": list(names)}
    run["summary"] = summary_of(run, run["questions"])
    args.out.write_text(json.dumps(run, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"saved {args.out} (${ragas.usd:.2f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
