"""The owner's check of Ragas answer accuracy, the AI score the v1–v2 comparison reports (task 9.4, ADR 0080).

    uv run python -m evals.hand_check sheet    # draws 20 saved answers into evals/hand_check/sheet.md
    uv run python -m evals.hand_check score    # once every mark is filled in: the agreement

No model is called. Fixed before the owner scored anything:

- **The draw:** checkpoint 6b's saved answers, 10 per pipeline: 3 the judge scored low, 3 middle, 4 high,
  with a fixed seed. No question twice, its English copy included.
- **The mapping:** the judge's score is two ratings (0 no match, 0.5 partial, 1 match) averaged. 0 and 0.25
  are read as wrong, 0.5 as partly, 0.75 and 1 as right, the bounds checkpoint 6b tested the metric with.
- **Blind:** the sheet has the question, the gold answer and the reply as the judge read it, less its
  citation marks, which would name the pipeline. The writing style still can.

There is no answer key on disk: `score` repeats the draw, and refuses a sheet whose text changed. The sample
is spread over the scores on purpose, so its agreement is not the rate over all answers.
"""

import argparse
import json
import random
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.lean.check import without_cut_note
from evals.answer import FILES
from evals.ragas_rescore import v1_reply
from evals.testset import Question, load_testset

EVALS = Path(__file__).parent
SHEET = EVALS / "hand_check" / "sheet.md"
RUNS = {
    "v1": EVALS / "results" / "2026-12-08T132126_answer_development-probe-both_rescored.json",
    "v2": EVALS / "results" / "2026-12-08T152259_answer_lean_development-probe_rescored.json",
}
SEED = 9
PER_MARK = {"wrong": 3, "partly": 3, "right": 4}

_ID = r"(?:\d{1,2}|[^\[\]\s,;]*[#:][^\[\]\s,;]*)"  # v1 writes [1], v2 the tools' ids
_CITATION = re.compile(rf"[ \t]*\[{_ID}(?:\s*[,;]\s*{_ID})*\](?!\()")
_FIELD = re.compile(r"^\*\*(Mark|Note):\*\*(.*)$", re.MULTILINE)

INTRO = """# Hand check: 20 answers

For each one, compare the reply with the gold answer and write `right`, `partly` or `wrong` after **Mark:**.
A note is optional. Change nothing else in this file.

- **right:** it gives what the question asked for, and it agrees with the gold answer. Rounding, other units
  and extra facts are fine, unless they contradict the gold answer.
- **partly:** some of what was asked is right, and some is missing or wrong.
- **wrong:** the main thing asked is wrong or missing.

Please don't look at the saved results until all 20 are marked.
"""


@dataclass(frozen=True)
class Item:
    id: str
    pipeline: str
    score: float
    question: str
    gold: str
    reply: str


def judge_mark(score: float) -> str:
    return "wrong" if score < 0.5 else "partly" if score < 0.75 else "right"


def without_citations(text: str) -> str:
    return _CITATION.sub("", text)


def _item(pipeline: str, r: Mapping[str, Any], q: Question) -> Item:
    reply = v1_reply(dict(r)) if pipeline == "v1" else without_cut_note(r["text"])
    asked = "\n".join([*(t.text for t in q.turns if t.role == "user"), q.question])  # as the judge read it
    return Item(r["id"], pipeline, r["ragas"]["answer_accuracy"], asked, q.answer, without_citations(reply))


def draw(runs: Mapping[str, Sequence[Mapping[str, Any]]], questions: Mapping[str, Question]) -> list[Item]:
    rng = random.Random(SEED)
    used: set[str] = set()
    items = []
    for mark, count in PER_MARK.items():
        for pipeline, records in runs.items():
            scored = [r for r in records if (r["ragas"] or {}).get("answer_accuracy") is not None]
            pool = [r for r in scored if judge_mark(r["ragas"]["answer_accuracy"]) == mark]
            rng.shuffle(pool)
            for _ in range(count):
                r = next(r for r in pool if (questions[r["id"]].duplicate_of or r["id"]) not in used)
                used.add(questions[r["id"]].duplicate_of or r["id"])
                items.append(_item(pipeline, r, questions[r["id"]]))
    rng.shuffle(items)
    return items


def _quote(text: str) -> str:
    return "\n".join(f"> {line}".rstrip() for line in text.splitlines())


def render(items: Sequence[Item]) -> str:
    parts = [INTRO]
    for n, i in enumerate(items, start=1):
        parts.append(
            f"---\n\n## {n} of {len(items)}\n\n**Question**\n\n{_quote(i.question)}\n\n"
            f"**Gold answer**\n\n{_quote(i.gold)}\n\n**Reply**\n\n{_quote(i.reply)}\n\n"
            "**Mark:**\n\n**Note:**\n"
        )
    return "\n".join(parts)


def _blank(sheet: str) -> list[str]:
    return [line.rstrip() for line in _FIELD.sub(r"**\1:**", sheet).strip().splitlines()]


def read_marks(sheet: str, items: Sequence[Item]) -> list[str]:
    if _blank(sheet) != _blank(render(items)):
        raise ValueError("the sheet's text changed: only the marks and notes may be filled in")
    marks = [value.strip().lower() for field, value in _FIELD.findall(sheet) if field == "Mark"]
    if todo := [str(n) for n, mark in enumerate(marks, start=1) if mark not in PER_MARK]:
        raise ValueError(f"still to mark as right, partly or wrong: {', '.join(todo)}")
    return marks


def agreement(items: Sequence[Item], marks: Sequence[str]) -> dict[str, Any]:
    pairs = list(zip(items, marks, strict=True))

    def count(some: Sequence[tuple[Item, str]]) -> tuple[int, int]:
        return sum(judge_mark(i.score) == mark for i, mark in some), len(some)

    return {
        "all": count(pairs),
        **{p: count([(i, m) for i, m in pairs if i.pipeline == p]) for p in RUNS},
        "disagreements": [(n, i, m) for n, (i, m) in enumerate(pairs, start=1) if judge_mark(i.score) != m],
    }


def load() -> tuple[dict[str, list[dict[str, Any]]], dict[str, Question]]:
    runs = {p: json.loads(path.read_text(encoding="utf-8"))["questions"] for p, path in RUNS.items()}
    files = (FILES["development"], FILES["probe"])
    return runs, {q.id: q for path in files for q in load_testset(path)}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m evals.hand_check", description="The owner's judge check."
    )
    parser.add_argument("command", choices=["sheet", "score"])
    parser.add_argument("--path", type=Path, default=SHEET)
    args = parser.parse_args(argv)
    items = draw(*load())
    if args.command == "sheet":
        if args.path.exists():
            parser.error(f"{args.path} exists")
        args.path.parent.mkdir(parents=True, exist_ok=True)
        args.path.write_text(render(items), encoding="utf-8")
        print(f"saved {args.path}")
        return 0
    try:
        marks = read_marks(args.path.read_text(encoding="utf-8"), items)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    result = agreement(items, marks)
    for name in ("all", *RUNS):
        print(f"{name}: {result[name][0]} of {result[name][1]} agree")
    for n, i, mark in result["disagreements"]:
        print(f"{n}. {i.id} ({i.pipeline}): owner {mark}, judge {judge_mark(i.score)} ({i.score})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
