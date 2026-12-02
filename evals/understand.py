"""Query-understanding accuracy (task 6a.3, SPEC §2 target A6, §12.3): the understand node vs gold `query`.

    uv run python -m evals.understand [--set development probe] [--ids qu-001 pr-e1-t] [--max-spend 2]
    uv run python -m evals.understand rescore <run>.json

Runs the understand node (one model call per question, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` for the
fallback) on the development set and the probe set; the held-out set is never sent (step 7 and 9 only).
Each question is scored against its gold `query` and expected outcome:

- **company**: the covered companies match gold, and so do the ask-back candidates (a probe's
  `ambiguous`, or a development clarify question's `companies`). On probes, the names outside the corpus
  must match `not_covered` too (a gold name that is also the ambiguous mention, such as SK, is that
  mention). The development set doesn't list uncovered names, so they aren't checked there.
- **period**: every in-corpus gold period is resolved and nothing else; every out-of-corpus gold
  period and `missing_periods` entry is reported missing and nothing else; the event date range equals
  gold. Scored on questions whose gold names a period or range (an out-of-scope question has none).
- **basis**: equals gold, scored where gold states one (연결 / 별도). A null gold basis means the question
  asks for none, and the two sets write that differently (a refused or clarify question, a share count or
  ratio), so a default there isn't a miss (task 6a.20, ADR 0057). `basis_strict`, equal to gold null
  included, is reported beside it. `rescore <run>` recomputes a saved run's basis from what it resolved.
- **decision**: clarify → ask back; answer or partial → proceed; refuse → refuse when gold has no
  covered company or no covered period (the node can see that); other refusals (a topic no filing
  covers) are the later steps' to make, so either decision is accepted and the share refused here is
  reported.

Rates come with Wilson 95% intervals, by set (and by split for probes, ADR 0047: the tuning half guides
changes, the judging half is read). Spend: each question has the per-question caps, the run has
`--max-spend`; a stop (cap, billing) ends the run and the partial result is still saved.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from backend.agent.resolve import Coverage
from backend.agent.understand import Turn, Understanding, understand
from backend.ingest.corpus import EVAL_SNAPSHOT
from backend.llm.call import Budget, LLMError, LLMStop, Provider, providers_from_env, require_keys
from backend.llm.record import run_record
from backend.llm.settings import QUESTION_MAX_SECONDS, QUESTION_MAX_USD, ROLES
from evals.testset import Question, load_testset

EVALS = Path(__file__).parent
FILES = {"development": EVALS / "testset.jsonl", "probe": EVALS / "probes.jsonl"}
RESULTS_DIR = EVALS / "results"
DEFAULT_MAX_SPEND = 2.0
METRICS = ("company", "period", "basis", "decision")


def expected_decision(q: Question, coverage: Coverage) -> str | None:
    """What the understand node should decide, or None when either proceed or refuse is right."""
    if q.outcome == "clarify":
        return "ask_back"
    if q.outcome in ("answer", "partial"):
        return "proceed"
    covered_periods = set(q.query.periods) & coverage.periods
    if not q.query.companies or (not covered_periods and q.query.date_range is None):
        return "refuse"
    return None


def gold_candidates(q: Question) -> set[str]:
    if q.query.ambiguous:
        return {code for _, codes in q.query.ambiguous for code in codes}
    return set(q.query.companies) if q.outcome == "clarify" else set()


def company_mismatch(q: Question, u: Understanding) -> str | None:
    want_candidates = gold_candidates(q)
    gold_covered = set() if q.outcome == "clarify" and not q.query.ambiguous else set(q.query.companies)
    covered = {c.stock_code for c in u.companies}
    candidates = {c.stock_code for m in u.ambiguous for c in m.companies}
    if covered != gold_covered:
        return f"companies {sorted(covered)} != {sorted(gold_covered)}"
    if candidates != want_candidates:
        return f"ask-back candidates {sorted(candidates)} != {sorted(want_candidates)}"
    if q.set == "probe":
        mentions = {name.casefold() for name, _ in q.query.ambiguous}
        want = {n.casefold() for n in q.query.not_covered} - mentions
        got = {n.casefold() for n in u.not_covered}
        if got != want:
            return f"not covered {sorted(got)} != {sorted(want)}"
    return None


def names_a_period(q: Question) -> bool:
    return bool(q.query.periods or q.query.missing_periods or q.query.date_range)


def period_mismatch(q: Question, u: Understanding, coverage: Coverage) -> str | None:
    res = u.periods
    want = set(q.query.periods) & coverage.periods
    want_missing = (set(q.query.periods) - coverage.periods) | set(q.query.missing_periods)
    if set(res.periods) != want or set(res.missing) != want_missing:
        got = f"{list(res.periods)} (missing {list(res.missing)})"
        return f"periods {got} != {sorted(want)} (missing {sorted(want_missing)})"
    if res.date_range != q.query.date_range:
        return f"date range {res.date_range} != {q.query.date_range}"
    return None


def score(q: Question, u: Understanding, coverage: Coverage) -> dict[str, Any]:
    """One question's record: what the node decided and resolved, and each metric's result."""
    expected = expected_decision(q, coverage)
    company = company_mismatch(q, u)
    period = period_mismatch(q, u, coverage) if names_a_period(q) else None
    return {
        "id": q.id,
        "set": q.set,
        "split": q.split,
        "language": q.language,
        "type": q.type,
        "outcome": q.outcome,
        "decision": u.decision,
        "reason": u.reason,
        "detail": u.detail,
        "expected_decision": expected,
        "ok": {
            "company": company is None,
            "period": period is None if names_a_period(q) else None,
            "basis": basis_ok(q.query.basis, u.basis),
            "basis_strict": u.basis == q.query.basis,
            "decision": None if expected is None else u.decision == expected,
        },
        "mismatch": {
            k: v
            for k, v in {
                "company": company,
                "period": period,
                "basis": basis_mismatch(q.query.basis, u.basis),
                "decision": None if expected in (None, u.decision) else f"{u.decision} != {expected}",
            }.items()
            if v
        },
        "resolved": {
            "question": u.question,
            "companies": [c.stock_code for c in u.companies],
            "not_covered": list(u.not_covered),
            "ambiguous": {m.text: [c.stock_code for c in m.companies] for m in u.ambiguous},
            "periods": list(u.periods.periods),
            "missing": list(u.periods.missing),
            "date_range": [d.isoformat() for d in u.periods.date_range] if u.periods.date_range else None,
            "notes": [n.en for n in u.periods.notes],
            "basis": u.basis,
            "queries": list(u.queries),
            "options": list(u.options),
        },
        "form": u.form.model_dump() if u.form else None,
        "cost_usd": u.call.cost_usd if u.call else 0.0,
        "latency_s": round(u.call.latency_s, 3) if u.call else 0.0,
        "model": u.call.served_model if u.call else None,
        "fallback_used": u.call.fallback_used if u.call else False,
    }


def basis_ok(gold: str | None, got: str | None) -> bool | None:
    """Scored only where gold states a basis."""
    return None if gold is None else got == gold


def basis_mismatch(gold: str | None, got: str | None) -> str | None:
    return f"basis {got} != {gold}" if basis_ok(gold, got) is False else None


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    if n == 0:
        return None
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return round(max(0.0, centre - half), 3), round(min(1.0, centre + half), 3)


def rate(values: Iterable[bool | None]) -> dict[str, Any]:
    scored = [v for v in values if v is not None]
    k, n = sum(scored), len(scored)
    return {"rate": round(k / n, 3) if n else None, "k": k, "n": n, "ci": wilson(k, n)}


def summarise(records: Sequence[dict]) -> dict[str, Any]:
    """Rates over every question: one whose call failed is a miss where it would have been scored (a run
    saved before that rule keeps its errors out), and is counted under `errors` too."""
    scored = [r for r in records if "ok" in r]
    by_expected = {
        want: rate(r["decision"] == want for r in scored if r["expected_decision"] == want)
        for want in ("proceed", "ask_back", "refuse")
    }
    either = [r for r in scored if r["expected_decision"] is None]
    return {
        "n": len(records),
        "errors": sum("error" in r for r in records),
        **{m: rate(r["ok"][m] for r in scored) for m in METRICS},
        "basis_strict": rate(r["ok"].get("basis_strict") for r in scored),
        "decision_by_expected": by_expected,
        "refused_here_when_either": rate(r["decision"] == "refuse" for r in either),
        "cost_usd": round(sum(r.get("cost_usd", 0.0) for r in records), 6),
        "fallbacks": sum(bool(r.get("fallback_used")) for r in records),
    }


def summaries(records: Sequence[dict]) -> dict[str, Any]:
    groups: dict[str, list[dict]] = {"all": list(records)}
    for r in records:
        groups.setdefault(r["set"], []).append(r)
        groups.setdefault(f"{r['set']}:{r['language']}", []).append(r)
        if r["split"]:
            groups.setdefault(f"probe:{r['split']}", []).append(r)
    return {name: summarise(rs) for name, rs in sorted(groups.items())}


Understander = Callable[[Question, list[Budget]], Understanding]


def errored(q: Question, coverage: Coverage, error: str) -> dict[str, Any]:
    """A question whose call failed: a miss on every metric it would have been scored on, so errors
    lower A6 as they lower the answer rates (review, checkpoint 6a)."""
    expected = expected_decision(q, coverage)
    return {
        "id": q.id,
        "set": q.set,
        "split": q.split,
        "language": q.language,
        "error": error,
        "decision": "error",
        "expected_decision": expected,
        "ok": {
            "company": False,
            "period": False if names_a_period(q) else None,
            "basis": None if q.query.basis is None else False,
            "basis_strict": False,
            "decision": None if expected is None else False,
        },
    }


def run(
    questions: Sequence[Question],
    understander: Understander,
    coverage: Coverage,
    run_budget: Budget,
    workers: int = 4,
) -> tuple[list[dict], str | None]:
    """Score every question; a stop (spend cap, billing) ends the run early with what was done."""
    stopped: list[str] = []

    def one(q: Question) -> dict | None:
        if stopped:
            return None
        budgets = [Budget("question", QUESTION_MAX_USD, QUESTION_MAX_SECONDS), run_budget]
        try:
            return score(q, understander(q, budgets), coverage)
        except LLMStop as exc:
            stopped.append(str(exc))
            return None
        except LLMError as exc:
            return errored(q, coverage, str(exc))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        records = [r for r in pool.map(one, questions) if r is not None]
    return records, (stopped[0] if stopped else None)


def model_understander(coverage: Coverage, providers: Mapping[str, Provider]) -> Understander:
    def go(q: Question, budgets: list[Budget]) -> Understanding:
        turns = tuple(Turn(t.role, t.text) for t in q.turns)
        return understand(q.question, turns, coverage=coverage, providers=providers, budgets=budgets)

    return go


def select(sets: Sequence[str], ids: Sequence[str] | None) -> list[Question]:
    questions = []
    for name in sets:
        questions += [q for q in load_testset(FILES[name]) if q.set == name]
    if ids:
        questions = [q for q in questions if q.id in set(ids)]
    return questions


def print_summary(result: Mapping[str, Any]) -> None:
    for name, s in result["summary"].items():
        cells = "  ".join(
            f"{m} {s[m]['rate']} ({s[m]['k']}/{s[m]['n']})" for m in (*METRICS, "basis_strict") if m in s
        )
        print(f"{name:<16} n={s['n']:<4} errors={s['errors']:<3} {cells}  ${s['cost_usd']:.4f}")
    for r in result["questions"]:
        if r.get("mismatch") or "error" in r:
            print(f"  {r['id']}: {r.get('error') or '; '.join(r['mismatch'].values())}")


def rescore(run: dict[str, Any], name: str) -> dict[str, Any]:
    """A saved run's basis under today's rule, from the basis each question resolved (no model call)."""
    gold = {q.id: q.query.basis for path in FILES.values() for q in load_testset(path)}
    records = []
    for r in run["questions"]:
        if "error" not in r:
            got, want = r["resolved"]["basis"], gold[r["id"]]
            mismatch = {k: v for k, v in r["mismatch"].items() if k != "basis"}
            if miss := basis_mismatch(want, got):
                mismatch["basis"] = miss
            ok = r["ok"] | {"basis": basis_ok(want, got), "basis_strict": got == want}
            r = r | {"ok": ok, "mismatch": mismatch}
        records.append(r)
    return run | {"rescored": {"from": name}, "summary": summaries(records), "questions": records}


def rescore_main(path: Path) -> int:
    out = rescore(json.loads(path.read_text(encoding="utf-8")), path.name)
    target = path.with_name(f"{path.stem}_rescored.json")
    target.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    print_summary(out)
    print(f"saved {target}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["rescore"]:
        if len(argv) != 2:
            print("usage: python -m evals.understand rescore <run>.json", file=sys.stderr)
            return 2
        return rescore_main(Path(argv[1]))
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", nargs="+", choices=sorted(FILES), default=["development", "probe"])
    parser.add_argument("--ids", nargs="+")
    parser.add_argument("--max-spend", type=float, default=DEFAULT_MAX_SPEND)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--out", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)

    load_dotenv(EVALS.parent / ".env")
    require_keys([ROLES["understand"]])
    coverage = Coverage.from_snapshot(EVAL_SNAPSHOT)
    questions = select(args.set, args.ids)
    run_budget = Budget("run", args.max_spend)
    records, stopped = run(
        questions, model_understander(coverage, providers_from_env()), coverage, run_budget, args.workers
    )
    order = {q.id: i for i, q in enumerate(questions)}
    records.sort(key=lambda r: order[r["id"]])
    result = {
        "kind": "understand",
        "created": datetime.now().isoformat(timespec="seconds"),
        "sets": args.set,
        "coverage": {**asdict(coverage), "periods": sorted(coverage.periods)},
        "record": run_record(run_max_usd=args.max_spend),
        "budget": run_budget.summary(),
        "stopped": stopped,
        "summary": summaries(records),
        "questions": records,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%dT%H%M%S")
    path = args.out / f"{stamp}_understand_{'-'.join(args.set)}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    print_summary(result)
    print(f"saved {path}" + (f" (stopped: {stopped})" if stopped else ""))
    return 1 if stopped else 0


if __name__ == "__main__":
    sys.exit(main())
