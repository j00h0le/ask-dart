"""Compare two saved eval runs on the same questions (paired, ADR 0024): B minus A.

    uv run python -m evals.compare evals/results/A.json evals/results/B.json [--k 10] [--language ko]
        [--metric outcome|correct|number|faithfulness|answer_accuracy|...]
    uv run python -m evals.compare --a A1.json A2.json ... --b B1.json B2.json ... [--metric correct]
        [--confidence 0.95|0.99] [--language ko]
    uv run python -m evals.compare A.json B.json --by-type   # the results tables' rows, as markdown

**Ragas metrics** (task L.8; `evals/ragas_scores.py`) pair the questions both runs answered: a refusal has
no Ragas score, so it is left out here and counted by `outcome`. Runs with other Ragas settings are refused.

**By question type** (`--by-type`, two answer runs; task 9.2): outcome and asked figures with their paired
intervals, and the median time and cost, per group (`GROUPS`). A question expecting a refusal or an
ask-back is in a group of its own, whatever its type. Only questions both runs hold are read; an error is
a miss, and its time isn't counted.

**Several runs per arm** (`--a`/`--b`, answer runs only; task 6b.7, ADR 0060): each arm scores a
question by its mean over the arm's runs, and the bootstrap interval (95%, or 99% for ADR 0060's later
rounds) runs over the per-question differences of those means. ADR 0060's rules hold here:
- On `--metric correct` a verdict the judge left missing (the eval re-judges once first) scores 0 for
  that run, and is counted. Two answer runs read on `correct` take the same rule.
- Every run must be judged, by the same judge model settings, judge prompts and data rule (from the
  run records; a field a record lacks is warned about), or the read is refused.
- Warnings, also printed under the report: runs on different commits or a tree with uncommitted
  changes (decision 4: the baseline is pipeline mode on the agent's commit), an arm that mixes modes or
  cutoffs, incomplete runs, and an arm whose questions were scored by different numbers of runs.
- `--sets` and `--types` keep part of the questions (A10: `--sets development --types comparison
  multi_year --language ko`).
- Each arm's mode is printed (a run saved before task 6b.7 is pipeline mode), with each run's mean over
  the shared questions, so run-to-run spread can be read beside the interval.

Headline claims come from this, on the whole development set; per-type numbers in a single run are
description only. --language keeps one language's questions (ko: the Korean questions; en: the
English ones, mostly duplicates of Korean questions).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean, median_low
from typing import Any

from evals.ragas_scores import METRICS as RAGAS_METRICS
from evals.scoring import CONFIDENCE, Paired, paired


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
ANSWER_METRICS = ("outcome", "correct", "number", *RAGAS_METRICS)


def _answer_value(r: dict, metric: str) -> float | None:
    if metric == "outcome":
        return 0.0 if r.get("error") else float(r["outcome_ok"])
    if metric == "number":
        return None if r.get("numbers") is None else float(r["numbers"]["ok"])
    if metric in RAGAS_METRICS:
        return (r.get("ragas") or {}).get(metric)
    if r["expected"] not in ("answer", "partial"):
        return float(r["outcome_ok"])
    if r.get("error") or r["outcome"] not in ("answer", "partial"):
        return 0.0
    verdict = ((r.get("judge") or {}).get("correctness") or {}).get("verdict")
    return CORRECTNESS.get(verdict) if verdict else None


def _check_ragas(runs: Sequence[dict], metric: str) -> None:
    """Ragas scores pair only when every run has them, made with the same settings."""
    if metric not in RAGAS_METRICS:
        return
    settings = [((r.get("record") or {}).get("models") or {}).get("ragas") for r in runs]
    if not all(settings):
        raise ValueError(f"a run that Ragas didn't score can't be read on {metric}")
    if any(s != settings[0] for s in settings):
        raise ValueError(
            "the runs' Ragas settings differ (answer accuracy replaced factual correctness at checkpoint 6b)"
        )


@dataclass(frozen=True)
class Keep:
    """Which questions a comparison reads: a language, sets and types (ADR 0060 decision 2 reads the
    Korean comparison and multi-year development questions); empty keeps all."""

    language: str | None = None
    sets: tuple[str, ...] = ()
    types: tuple[str, ...] = ()

    def __call__(self, r: dict) -> bool:
        return (
            (self.language is None or r.get("language") == self.language)
            and (not self.sets or r.get("set") in self.sets)
            and (not self.types or r.get("type") in self.types)
        )


def answer_scores(
    result: dict, metric: str, language: str | None = None, keep: Keep | None = None
) -> dict[str, float | None]:
    """One score per question of an answer run on `metric` (None: not scored)."""
    if metric not in ANSWER_METRICS:
        raise ValueError(f"metric must be one of {ANSWER_METRICS}, got {metric!r}")
    keep = keep or Keep(language)
    return {r["id"]: _answer_value(r, metric) for r in result["questions"] if keep(r)}


def scores_for_reading(run: dict, metric: str, keep: Keep) -> tuple[dict[str, float | None], int]:
    """A run's scores as ADR 0060 reads them: on `correct`, an answered question whose verdict is still
    missing (the eval re-judges once first) scores 0 for that run (decision 1); returns how many."""
    scores = answer_scores(run, metric, keep=keep)
    if metric != "correct":
        return scores, 0
    missing = [q for q, v in scores.items() if v is None]
    return scores | dict.fromkeys(missing, 0.0), len(missing)


def _context(run: dict) -> str | None:
    """The context-figure list a run's number check used: a rescore's own, else the run's."""
    for holder in (run.get("rescored") or {}, run):
        if sha := (holder.get("context_figures") or {}).get("sha256"):
            return sha
    return None


def _warnings(a: dict, b: dict, metric: str) -> list[str]:
    """What makes two runs less comparable: another test set or snapshot and, for answer runs, an early
    stop, other models or prompts, or other context-figure lists."""
    warnings = [
        f"the runs used different {what}; only shared question ids are compared"
        for what in ("testset", "snapshot")
        if a[what]["sha256"] != b[what]["sha256"]
    ]
    if a.get("kind") != "answer":
        return warnings
    warnings += [f"run {name} is incomplete (stopped early)" for name, r in (("A", a), ("B", b))
                 if r.get("complete") is False]  # fmt: skip
    ra, rb = a.get("record") or {}, b.get("record") or {}
    warnings += [f"the runs used different {what}" for what in ("models", "prompts")
                 if ra.get(what) != rb.get(what)]  # fmt: skip
    if metric == "number" and (_context(a) != _context(b) or _context(a) is None):
        warnings.append("the runs counted asked figures under different context-figure lists"
                        " (or one predates them, task 6a.20): rescore the older run first")  # fmt: skip
    return warnings


def compare(
    a: dict,
    b: dict,
    k: int,
    language: str | None = None,
    metric: str = "outcome",
    confidence: float = CONFIDENCE,
    keep: Keep | None = None,
) -> tuple[Paired, list[str]]:
    """The paired comparison and any warnings (the runs differ in test set or snapshot). Two answer runs
    read on `correct` follow ADR 0060 decision 1 too: a missing verdict scores 0 (`compare_arms`, one
    run per arm, checks the judge as well)."""
    if (a.get("kind") == "answer") != (b.get("kind") == "answer"):
        raise ValueError("an answer run and a retrieval run don't compare (different result kinds)")
    warnings = _warnings(a, b, metric)
    if a.get("kind") == "answer":
        _check_ragas([a, b], metric)
        if metric == "correct":
            arms, more = compare_arms([a], [b], metric, confidence=confidence, keep=keep or Keep(language))
            return arms.paired, list(dict.fromkeys([*warnings, *more]))
        keep = keep or Keep(language)
        return paired(
            answer_scores(a, metric, keep=keep), answer_scores(b, metric, keep=keep), confidence
        ), warnings
    return paired(recalls(a, k, language), recalls(b, k, language), confidence), warnings


GROUPS = {
    "Lookups": ("text", "number", "recent_quarter"),
    "Comparisons": ("comparison",),
    "Multi-year": ("multi_year",),
    "Events": ("event",),
}
DECLINES, REST = "Refusals and ask-backs", "The rest"
SET_NAMES = {"development": "Development", "probe": "Probes", "held_out": "Held-out", "research": "Research"}
TABLE_HEAD = (
    "| Group (n) | Outcome right, v1 → v2 | Difference | Asked figures right, v1 → v2 | Difference"
    " | Seconds p50 | Cost p50 |",
    "|---|---|---|---|---|---|---|",
)


def _group(r: dict) -> str:
    if r["expected"] in ("refuse", "clarify"):
        return DECLINES
    return next((name for name, types in GROUPS.items() if r["type"] in types), REST)


def _usd(value: float) -> str:
    return f"${value:.4f}" if value < 0.01 else f"${value:.3f}"


def _row(label: str, a: Sequence[dict], b: Sequence[dict]) -> str:
    """One table row over the same questions in both runs."""

    def signed(x: float) -> str:
        return f"{round(x, 2) + 0.0:+.2f}".replace("-", "−")  # + 0.0: no minus zero

    def cells(metric: str) -> tuple[str, str]:
        sa, sb = ({r["id"]: _answer_value(r, metric) for r in rs} for rs in (a, b))
        both = [q for q in sa if sa[q] is not None and sb[q] is not None]
        if not both:
            return "–", "–"
        p = paired(sa, sb)
        right = f"{sum(sa[q] for q in both):.0f} → {sum(sb[q] for q in both):.0f}"
        of = f" of {len(both)}" if metric == "number" else ""
        return right + of, f"{signed(p.mean_difference)} [{signed(p.ci_low)}, {signed(p.ci_high)}]"

    times = [[r["seconds"] for r in rs if not r.get("error")] for rs in (a, b)]
    seconds = " → ".join(f"{median_low(t):.1f}" if t else "–" for t in times)
    cost = " → ".join(_usd(median_low(r["cost_usd"] for r in rs)) for rs in (a, b))
    return "| " + " | ".join([label, *cells("outcome"), *cells("number"), seconds, cost]) + " |"


def by_type(a: dict, b: dict) -> tuple[str, list[str]]:
    """The comparison by question type as a markdown table (A is v1, B is v2), and any warnings."""
    warnings = _warnings(a, b, "number")
    in_a, in_b = ({r["id"]: r for r in run["questions"]} for run in (a, b))
    if alone := sorted(in_a.keys() ^ in_b.keys()):
        warnings.append(f"left out (in one run only): {', '.join(alone)}")
    shared = [r for q, r in in_a.items() if q in in_b]
    if not shared:
        raise ValueError("the two runs share no questions")

    def row(name: str, rs: Sequence[dict], bold: bool = False) -> str:
        label = f"{name} ({len(rs)})"
        return _row(f"**{label}**" if bold else label, rs, [in_b[r["id"]] for r in rs])

    groups = [(name, [r for r in shared if _group(r) == name]) for name in (*GROUPS, DECLINES, REST)]
    sets = [(SET_NAMES.get(s, s), [r for r in shared if r["set"] == s])
            for s in dict.fromkeys(r["set"] for r in shared)]  # fmt: skip
    rows = [row(name, rs) for name, rs in groups if rs] + [row("All", shared, bold=True)]
    if len(sets) > 1:
        rows += [row(name, rs) for name, rs in sets]
    return "\n".join([*TABLE_HEAD, *rows]), warnings


JUDGE_PROMPTS = ("evals/prompts/judge_answer.md", "evals/prompts/judge_support.md")
CONFIDENCES = (0.95, 0.99)


@dataclass(frozen=True)
class Arms:
    """Arm B minus arm A over per-question means, and what each arm was."""

    paired: Paired
    confidence: float
    runs: tuple[int, int]
    modes: tuple[list[str], list[str]]  # each arm's modes, in run order, once each
    run_means: tuple[list[float], list[float]]  # each run's mean over the questions compared
    unscored: tuple[int, int]  # missing verdicts scored 0, per arm


def _mode(run: dict) -> str:
    return run.get("mode") or "pipeline"  # runs saved before task 6b.7 were all pipeline mode


def _judge(run: dict) -> dict[str, Any] | None:
    """What the judge was, from the run record: its model settings (not its deadline), its prompt files'
    hashes and the data rule added to every prompt; None for a record that holds none of it."""
    record = run.get("record") or {}
    prompts = record.get("prompts") or {}
    files = prompts.get("files") or {}
    model = ((record.get("models") or {}).get("judge") or {}).get("primary")
    judge = {
        "model": model,
        "prompts": [files.get(p) for p in JUDGE_PROMPTS],
        "data_rule": prompts.get("data_rule_sha256"),
    }
    return judge if model or any(judge["prompts"]) else None


def _judge_problem(runs: Sequence[dict]) -> tuple[str | None, str | None]:
    """(a reason to refuse, a warning): fields two records both hold must match; a field one lacks
    (a run saved before it was recorded) is warned about, not refused."""
    recorded = [_judge(r) for r in runs]
    judges = [j for j in recorded if j is not None]
    warning = (
        "a run records no judge model or prompts: the judge can't be checked for it"
        if len(judges) < len(recorded)
        else None
    )
    for field in ("model", "prompts", "data_rule"):
        values = [
            json.dumps(j[field], sort_keys=True) for j in judges if j[field] not in (None, [None, None])
        ]
        if len(set(values)) > 1:
            return f"the runs were judged with different judge {field} (ADR 0060 decision 1)", None
        if len(values) < len(judges):
            warning = warning or f"a run records no judge {field}: checked on the runs that do"
    return None, warning


def _git(run: dict, what: str) -> Any:
    return ((run.get("record") or {}).get("git") or {}).get(what)


def _cutoffs(run: dict) -> str:
    """The cutoffs a run searched with, in its own mode (a run before task 6b.7 recorded pipeline's)."""
    reranker = (run.get("record") or {}).get("reranker") or {}
    by_mode = reranker.get("cutoffs_by_mode") or {"pipeline": reranker.get("cutoffs")}
    return json.dumps(by_mode.get(_mode(run)), sort_keys=True)


def _means(per_run: Sequence[dict[str, float | None]]) -> tuple[dict[str, float | None], dict[str, int]]:
    """Each question's mean over the runs that scored it, and how many did."""
    ids = {q for scores in per_run for q in scores}
    means: dict[str, float | None] = {}
    counts: dict[str, int] = {}
    for q in ids:
        values = [v for scores in per_run if (v := scores.get(q)) is not None]
        means[q], counts[q] = (fmean(values) if values else None), len(values)
    return means, counts


def _run_mean(scores: dict[str, float | None], shared: Sequence[str]) -> float:
    """One run's mean over the compared questions it scored."""
    values = [v for q in shared if (v := scores.get(q)) is not None]
    return round(fmean(values), 3) if values else 0.0


def compare_arms(
    arm_a: Sequence[dict],
    arm_b: Sequence[dict],
    metric: str,
    language: str | None = None,
    confidence: float = CONFIDENCE,
    keep: Keep | None = None,
) -> tuple[Arms, list[str]]:
    """Several answer runs per arm, compared on per-question means (see the module docstring)."""
    if not arm_a or not arm_b:
        raise ValueError("each arm needs at least one run")
    if confidence not in CONFIDENCES:
        raise ValueError(f"confidence must be one of {CONFIDENCES}, got {confidence}")
    keep = keep or Keep(language)
    runs = [*arm_a, *arm_b]
    if any(r.get("kind") != "answer" for r in runs):
        raise ValueError("several runs per arm compare answer runs only (kind 'answer')")
    _check_ragas(runs, metric)
    warnings: list[str] = []
    if metric == "correct":
        if not all(r.get("judged") for r in runs):
            raise ValueError("a run that wasn't judged can't be read on correctness")
        refuse, warning = _judge_problem(runs)
        if refuse:
            raise ValueError(refuse)
        warnings += [warning] if warning else []
    warnings += [
        f"the runs used different {what}; only shared question ids are compared"
        for what in ("testset", "snapshot")
        if len({r[what]["sha256"] for r in runs}) > 1
    ]
    commits = {_git(r, "commit") or "unknown" for r in runs}
    if len(commits) > 1:
        warnings.append(
            f"the runs come from different commits ({', '.join(sorted(commits))}): ADR 0060 decision 4 reads "
            "pipeline mode on the agent's commit"
        )
    if any(_git(r, "dirty") for r in runs):
        warnings.append("a run was made from a tree with uncommitted changes")
    modes = tuple(list(dict.fromkeys(_mode(r) for r in arm)) for arm in (arm_a, arm_b))
    for name, arm, m in (("A", arm_a, modes[0]), ("B", arm_b, modes[1])):
        if len(m) > 1:
            warnings.append(f"arm {name} mixes modes: {', '.join(m)}")
        if len({_cutoffs(r) for r in arm}) > 1:
            warnings.append(f"arm {name}'s runs searched with different cutoffs")
        warnings += [f"arm {name} run {i} is incomplete (stopped early)" for i, r in enumerate(arm, 1)
                     if r.get("complete") is False]  # fmt: skip
    scored = [[scores_for_reading(r, metric, keep) for r in arm] for arm in (arm_a, arm_b)]
    per_run = [[s for s, _ in arm] for arm in scored]
    (means_a, counts_a), (means_b, counts_b) = _means(per_run[0]), _means(per_run[1])
    result = paired(means_a, means_b, confidence)
    shared = [q for q, v in means_a.items() if v is not None and means_b.get(q) is not None]
    for name, counts in (("A", counts_a), ("B", counts_b)):
        if len({counts[q] for q in shared}) > 1:
            warnings.append(
                f"arm {name}'s questions were scored by different numbers of runs "
                f"({min(counts[q] for q in shared)}-{max(counts[q] for q in shared)}): select the questions "
                "every run answered (--sets, --types, --language)"
            )
    run_means = tuple([_run_mean(scores, shared) for scores in arm] for arm in per_run)
    unscored = (sum(n for _, n in scored[0]), sum(n for _, n in scored[1]))
    arms = Arms(result, confidence, (len(arm_a), len(arm_b)), modes, run_means, unscored)
    return arms, warnings


def report_arms(arms: Arms, metric: str, language: str | None = None) -> str:
    (na, nb), (ma, mb) = arms.runs, arms.modes
    head = f"{metric}, {na} runs ({', '.join(ma)}) vs {nb} runs ({', '.join(mb)})"
    body = report(arms.paired, 10, language, head, arms.confidence)
    a, b = (", ".join(f"{m:.3f}" for m in means) for means in arms.run_means)
    lines = [body, f"  run means: A [{a}] · B [{b}]"]
    if any(arms.unscored):
        lines.append(f"  missing verdicts scored 0: A {arms.unscored[0]}, B {arms.unscored[1]}")
    return "\n".join(lines)


def report(
    result: Paired,
    k: int,
    language: str | None = None,
    label: str | None = None,
    confidence: float = CONFIDENCE,
) -> str:
    lines = [
        f"{label or f'recall@{k}'}, B − A, on {result.n} questions"
        + (f" (language {language})" if language else "")
        + ":",
        f"  mean difference {result.mean_difference:+.3f}"
        f"  {round(confidence * 100)}% CI [{result.ci_low:+.3f}, {result.ci_high:+.3f}]",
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


def _warned(text: str, warnings: Sequence[str]) -> str:
    """The report with its warnings under it, so a pasted read carries them (also printed to stderr)."""
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    return "\n".join([text, *(f"  warning: {w}" for w in warnings)])


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.compare", description=__doc__.split("\n")[0])
    parser.add_argument("runs", type=Path, nargs="*", help="baseline result, then new result")
    parser.add_argument("--a", type=Path, nargs="+", help="several baseline answer runs (one arm)")
    parser.add_argument("--b", type=Path, nargs="+", help="several new answer runs (the other arm)")
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--language", choices=["ko", "en"], help="compare one language's questions only")
    parser.add_argument("--sets", nargs="+", default=(), help="answer runs: keep these sets only")
    parser.add_argument("--types", nargs="+", default=(), help="answer runs: keep these question types only")
    parser.add_argument("--metric", choices=ANSWER_METRICS, default="outcome", help="answer runs only")
    parser.add_argument("--by-type", action="store_true", help="two answer runs: the table by question type")
    parser.add_argument("--confidence", type=float, choices=CONFIDENCES, default=CONFIDENCE)
    args = parser.parse_args(argv)
    if bool(args.a) != bool(args.b):
        parser.error("give both --a and --b")
    if args.a and args.runs:
        parser.error("give two runs, or --a and --b, not both")
    keep = Keep(args.language, tuple(args.sets), tuple(args.types))
    if args.a:
        load = [[json.loads(p.read_text(encoding="utf-8")) for p in paths] for paths in (args.a, args.b)]
        arms, warnings = compare_arms(load[0], load[1], args.metric, confidence=args.confidence, keep=keep)
        print(_warned(report_arms(arms, args.metric, args.language), warnings))
        return 0
    if len(args.runs) != 2:
        parser.error("give two runs, or --a and --b")
    a, b = (json.loads(p.read_text(encoding="utf-8")) for p in args.runs)
    if a.get("kind") != "answer" and (args.sets or args.types):
        parser.error("--sets and --types are for answer runs")
    if args.by_type:
        if not a.get("kind") == b.get("kind") == "answer":
            parser.error("--by-type is for two answer runs")
        print(_warned(*by_type(a, b)))
        return 0
    result, warnings = compare(a, b, args.k, args.language, args.metric, args.confidence, keep)
    label = args.metric if a.get("kind") == "answer" else None
    print(_warned(report(result, args.k, args.language, label, args.confidence), warnings))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
