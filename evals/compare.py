"""Compare two saved eval runs on the same questions (paired, ADR 0024): B minus A.

    uv run python -m evals.compare evals/results/A.json evals/results/B.json [--k 10] [--language ko]

Prints the mean recall@k difference with a bootstrap interval, the sign test over the questions
that changed, and which questions got better or worse. Headline claims come from this, on the
whole development set; per-type numbers in a single run are description only. --language keeps
one language's questions (ko: the Korean questions; en: the English ones, mostly duplicates of
Korean questions).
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


def compare(a: dict, b: dict, k: int, language: str | None = None) -> tuple[Paired, list[str]]:
    """The paired comparison and any warnings (the runs differ in test set or snapshot)."""
    warnings = [
        f"the runs used different {what}; only shared question ids are compared"
        for what in ("testset", "snapshot")
        if a[what]["sha256"] != b[what]["sha256"]
    ]
    return paired(recalls(a, k, language), recalls(b, k, language)), warnings


def report(result: Paired, k: int, language: str | None = None) -> str:
    lines = [
        f"recall@{k}, B − A, on {result.n} questions" + (f" (language {language})" if language else "") + ":",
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
    args = parser.parse_args(argv)
    a, b = (json.loads(p.read_text(encoding="utf-8")) for p in (args.a, args.b))
    result, warnings = compare(a, b, args.k, args.language)
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    print(report(result, args.k, args.language))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
