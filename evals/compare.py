"""Compare two saved eval runs on the same questions (paired, ADR 0024): B minus A.

    uv run python -m evals.compare evals/results/A.json evals/results/B.json [--k 10] [--language ko]
        [--metric outcome|correct|number]

Prints the mean recall@k difference with a bootstrap interval, the sign test over the questions
that changed, and which questions got better or worse. Two answer runs (`evals.answer`, task 6a.14)
compare on `--metric` instead: the expected outcome (1 or 0), the judge's correctness (correct 1,
partial 0.5, wrong 0; a refusal, ask-back or error on an answerable question scores 0, and on a
question to refuse or ask back the outcome decides) or the number check (every figure the question
asked for found, ADR 0057; a run saved before task 6a.20 and not rescored counted every gold figure). An
error scores 0, so a run that fails more can't look better; a question the judge left unscored is left
out. A warning names an incomplete run, runs with different models, prompts or judge, and for
`--metric number` runs scored under different context-figure lists.

Headline claims come from this, on the whole development set; per-type numbers in a single run are
description only. --language keeps one language's questions (ko: the Korean questions; en: the
English ones, mostly duplicates of Korean questions).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from evals.scoring import Paired, paired


def recalls(result: dict, k: int, language: str | None = None) -> dict[str, float | None]:
    scored = list(result["questions"][0]["recall"])
    if str(k) not in scored:
        raise ValueError(f"recall@{k} was not scored in this run; it has {scored}")
    return {
        q["id"]: q["recall"][str(k)]
        for q in result["questions"]
        if language is None or q.get("language") == language
    }


CORRECTNESS = {"correct": 1.0, "partial": 0.5, "wrong": 0.0}
ANSWER_METRICS = ("outcome", "correct", "number")


def _answer_value(r: dict, metric: str) -> float | None:
    if metric == "outcome":
        return 0.0 if r.get("error") else float(r["outcome_ok"])
    if metric == "number":
        return None if r.get("numbers") is None else float(r["numbers"]["ok"])
    if r["expected"] not in ("answer", "partial"):
        return float(r["outcome_ok"])
    if r.get("error") or r["outcome"] not in ("answer", "partial"):
        return 0.0
    verdict = ((r.get("judge") or {}).get("correctness") or {}).get("verdict")
    return CORRECTNESS.get(verdict) if verdict else None


def answer_scores(result: dict, metric: str, language: str | None = None) -> dict[str, float | None]:
    """One score per question of an answer run on `metric` (None: not scored)."""
    if metric not in ANSWER_METRICS:
        raise ValueError(f"metric must be one of {ANSWER_METRICS}, got {metric!r}")
    return {
        r["id"]: _answer_value(r, metric)
        for r in result["questions"]
        if language is None or r.get("language") == language
    }


def _context(run: dict) -> str | None:
    """The context-figure list a run's number check used: a rescore's own, else the run's."""
    for holder in (run.get("rescored") or {}, run):
        if sha := (holder.get("context_figures") or {}).get("sha256"):
            return sha
    return None


def compare(
    a: dict, b: dict, k: int, language: str | None = None, metric: str = "outcome"
) -> tuple[Paired, list[str]]:
    """The paired comparison and any warnings (the runs differ in test set or snapshot)."""
    if (a.get("kind") == "answer") != (b.get("kind") == "answer"):
        raise ValueError("an answer run and a retrieval run don't compare (different result kinds)")
    warnings = [
        f"the runs used different {what}; only shared question ids are compared"
        for what in ("testset", "snapshot")
        if a[what]["sha256"] != b[what]["sha256"]
    ]
    if a.get("kind") == "answer":
        warnings += [f"run {name} is incomplete (stopped early)" for name, r in (("A", a), ("B", b))
                     if r.get("complete") is False]  # fmt: skip
        ra, rb = a.get("record") or {}, b.get("record") or {}
        warnings += [f"the runs used different {what}" for what in ("models", "prompts")
                     if ra.get(what) != rb.get(what)]  # fmt: skip
        if metric == "number" and (_context(a) != _context(b) or _context(a) is None):
            warnings.append("the runs counted asked figures under different context-figure lists"
                            " (or one predates them, task 6a.20): rescore the older run first")  # fmt: skip
        return paired(answer_scores(a, metric, language), answer_scores(b, metric, language)), warnings
    return paired(recalls(a, k, language), recalls(b, k, language)), warnings


def report(result: Paired, k: int, language: str | None = None, label: str | None = None) -> str:
    lines = [
        f"{label or f'recall@{k}'}, B − A, on {result.n} questions"
        + (f" (language {language})" if language else "")
        + ":",
        f"  mean difference {result.mean_difference:+.3f}"
        f"  95% CI [{result.ci_low:+.3f}, {result.ci_high:+.3f}]",
        f"  better {len(result.better)}, worse {len(result.worse)}, same {result.same}"
        f"  (sign test p = {result.sign_test_p:.3f})",
    ]
    if result.better:
        lines.append(f"  better: {', '.join(result.better)}")
    if result.worse:
        lines.append(f"  worse:  {', '.join(result.worse)}")
    if result.only_in_one:
        lines.append(f"  left out (scored in one run only): {', '.join(result.only_in_one)}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.compare", description=__doc__.split("\n")[0])
    parser.add_argument("a", type=Path, help="baseline result")
    parser.add_argument("b", type=Path, help="new result")
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--language", choices=["ko", "en"], help="compare one language's questions only")
    parser.add_argument("--metric", choices=ANSWER_METRICS, default="outcome", help="answer runs only")
    args = parser.parse_args(argv)
    a, b = (json.loads(p.read_text(encoding="utf-8")) for p in (args.a, args.b))
    result, warnings = compare(a, b, args.k, args.language, args.metric)
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    label = args.metric if a.get("kind") == "answer" else None
    print(report(result, args.k, args.language, label))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
