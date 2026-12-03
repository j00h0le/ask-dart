"""The AI judge (task 6a.12, SPEC §12.3, target A2) and its check against hand scores.

Two calls on the judge role (Claude Sonnet 5.5, no fallback, ADR 0044), each with its own prompt in
`evals/prompts/`, every filing and answer text wrapped as data:

    scores = judge_support(claims, providers=..., budgets=[run])   # per claim: supported, needed per id
    verdict = judge_correctness(question, gold, answer, as_of, providers=..., budgets=[run])

A model error leaves the item unscored (`None`), counted and re-judged later; a stop (spend cap, billing)
propagates so the run ends and is saved as incomplete.

**Cache** (task 6b.7, ADR 0061 decision 8): with `cache=JudgeCache(...)` a call whose judge model, prompt
and user message (question, gold, answer, claims with their cited text, all inside it) were judged
before is answered from disk (`data/cache/judge/`, git-ignored). Only complete results are stored: a
correctness verdict, or support with a verdict for every claim, so an unscored item is always judged
again. A file that doesn't read is a miss.

**The check** (run before the judge is used; the counts and the rule fixed before any scoring):

    uv run --group embed python -m evals.judge collect [--batch 1]   # answers 12 questions, writes the sheet
    (the owner fills evals/judge_check/batch<N>/hand_scores.json from sheet.md)
    uv run python -m evals.judge check [--batch 1 [2]]               # judges them, reports agreement

- **Which questions:** `CHECK_PLAN`, drawn from the development set (never held-out, never follow-ups)
  in an order shuffled with `CHECK_SEED`; English questions whose Korean original is already chosen are
  skipped. An answer with no claims is replaced by the next question of its group. Batch 2 draws from the
  questions batch 1 didn't use: after any prompt change made on batch 1's disagreements, batch 2 decides.
- **What is scored:** generate's claims before verify (`Result.drafted`), so the claims and citations
  verify would drop are on the sheet too; scoring only verify's survivors would leave almost no
  unsupported class to agree on. Correctness is scored on the published answer.
- **Blind:** the sheet shows no verify or judge output, and `check` refuses to run while a hand score is
  blank.
- **Report:** percent agreement and Cohen's kappa for support (per claim), needed (per citation) and
  correctness (per answer), each with n, the minority class count and a 95% interval from resampling
  whole answers (claims in one answer aren't independent). `BAR` is the use rule.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import random
import sys
import threading
from collections import Counter
from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from backend.agent.generate import Answer, Evidence
from backend.agent.verify import source_text
from backend.llm.call import Budget, LLMError, LLMStop, Provider, StrictOutput, call
from backend.llm.prompts import as_data, load_prompt
from backend.llm.record import run_record
from backend.llm.settings import ROLES
from evals.testset import Question, load_testset

log = logging.getLogger("judge")

EVALS = Path(__file__).parent
PROMPTS = EVALS / "prompts"
CHECK_DIR = EVALS / "judge_check"
RESULTS_DIR = EVALS / "results"
CACHE_DIR = EVALS.parent / "data" / "cache" / "judge"  # git-ignored
TESTSET = EVALS / "testset.jsonl"

# (group, number per batch): a type of Korean development question, or "english" for any type
CHECK_PLAN: tuple[tuple[str, int], ...] = (
    ("text", 3),
    ("event", 2),
    ("comparison", 2),
    ("multi_year", 1),
    ("recent_quarter", 1),
    ("number", 1),
    ("partial", 1),
    ("english", 1),
)
CHECK_SIZE = sum(n for _, n in CHECK_PLAN)
CHECK_SEED = 6012
DEFAULT_MAX_SPEND = 3.0
BOOTSTRAP_REPS = 2000
# The use rule, fixed before scoring: support and correctness must reach it; needed is reported.
BAR = {"support": {"kappa": 0.6, "percent": 0.85}, "correctness": {"kappa": 0.6}}
MIN_MINORITY = 5  # fewer items in the rarer class than this: that family's kappa is inconclusive
CORRECTNESS = ("correct", "partial", "wrong")

# ---------------------------------------------------------------- what the judge reads


@dataclass(frozen=True)
class SourceText:
    id: str
    text: str  # what the answer model read for it
    link: str | None = None  # the filing on DART's viewer


@dataclass(frozen=True)
class JudgedClaim:
    text: str
    sources: tuple[SourceText, ...]


def claims_for_judge(answer: Answer, evidence: Evidence) -> list[JudgedClaim]:
    """Each claim with the text of every source it cites, as the answer model read it."""
    english = answer.language == "en"
    return [
        JudgedClaim(
            c.text,
            tuple(
                SourceText(i, source_text(i, evidence, english), evidence.registry[i].url)
                for i in c.source_ids
            ),
        )
        for c in answer.claims
    ]


# ---------------------------------------------------------------- the cache


def cache_key(prompt: Any, user: str, schema: type[StrictOutput]) -> str:
    """One judge call's identity: the judge role's model settings, the system text sent (the prompt file
    and the data rule), the output schema and the user message (question, gold, answer, the claims'
    cited text). The question id is not in it: the question's text is, so a changed question misses."""
    spec = asdict(ROLES["judge"].primary)
    body = json.dumps(
        [spec, prompt.system, schema.model_json_schema(), user], ensure_ascii=False, sort_keys=True
    )
    return hashlib.sha256(body.encode()).hexdigest()


class JudgeCache:
    """Judge outputs on disk by `cache_key`; counts hits and misses for the run record."""

    def __init__(self, directory: Path = CACHE_DIR):
        self.directory = directory
        self.hits = self.misses = 0

    def get[T: StrictOutput](self, key: str, schema: type[T]) -> T | None:
        """The stored output, or None (a miss) when there is none or it doesn't read as `schema`."""
        try:
            out = schema.model_validate_json((self.directory / f"{key}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):  # pydantic's ValidationError is a ValueError
            self.misses += 1
            return None
        self.hits += 1
        return out

    def put(self, key: str, output: StrictOutput) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        tmp = self.directory / f"{key}.{os.getpid()}.{threading.get_ident()}.tmp"
        tmp.write_text(output.model_dump_json(), encoding="utf-8")
        tmp.replace(self.directory / f"{key}.json")


# ---------------------------------------------------------------- the support call


class SupportVerdict(StrictOutput):
    claim: int
    supported: bool
    unneeded: list[str]
    reason: str


class SupportVerdicts(StrictOutput):
    """What the judge fills for support (field meanings: `prompts/judge_support.md`)."""

    verdicts: list[SupportVerdict]


@dataclass(frozen=True)
class ClaimScore:
    supported: bool | None  # None: unscored
    needed: dict[str, bool | None]  # cited id → needed
    reason: str = ""


def _unscored(claim: JudgedClaim) -> ClaimScore:
    return ClaimScore(None, {s.id: None for s in claim.sources})


def support_message(claims: Sequence[JudgedClaim]) -> str:
    blocks = []
    for n, c in enumerate(claims, 1):
        sources = "\n\n".join(f"[{s.id}]\n{s.text}" for s in c.sources)
        blocks.append(f"Claim {n}: {c.text}\n\n{sources}")
    return as_data("claims", "\n=====\n".join(blocks))


def judge_support(
    claims: Sequence[JudgedClaim],
    *,
    providers: Mapping[str, Provider],
    budgets: Sequence[Budget],
    cache: JudgeCache | None = None,
) -> list[ClaimScore]:
    """One verdict per claim; claims the judge skipped, or all of them on a model error, are unscored."""
    if not claims:
        return []
    prompt, user = load_prompt(PROMPTS / "judge_support.md"), support_message(claims)
    key = cache_key(prompt, user, SupportVerdicts)
    output = cache.get(key, SupportVerdicts) if cache else None
    if output is None:
        try:
            output = call(
                ROLES["judge"],
                prompt=prompt,
                user=user,
                schema=SupportVerdicts,
                budgets=budgets,
                providers=providers,
            ).output
        except LLMStop:
            raise
        except LLMError as e:
            log.warning("judge_unscored", extra={"call": "support", "error": type(e).__name__})
            return [_unscored(c) for c in claims]
        if cache and {v.claim for v in output.verdicts} >= set(range(1, len(claims) + 1)):
            cache.put(key, output)
    by_claim = {v.claim: v for v in output.verdicts}
    scores = []
    for n, c in enumerate(claims, 1):
        v = by_claim.get(n)
        if v is None:
            scores.append(_unscored(c))
            continue
        unneeded = set(v.unneeded)
        scores.append(ClaimScore(v.supported, {s.id: s.id not in unneeded for s in c.sources}, v.reason))
    return scores


# ---------------------------------------------------------------- the correctness call


class Correctness(StrictOutput):
    """What the judge fills for correctness (field meanings: `prompts/judge_answer.md`)."""

    verdict: Literal["correct", "partial", "wrong"]
    missing: list[str]
    wrong: list[str]
    reason: str


def judge_correctness(
    question: str,
    gold: str,
    answer: str,
    as_of: str = "",
    *,
    providers: Mapping[str, Provider],
    budgets: Sequence[Budget],
    cache: JudgeCache | None = None,
) -> Correctness | None:
    """The answer against the gold answer; None (unscored) on a model error."""
    user = "\n".join(
        [
            as_data("as_of", as_of),
            as_data("question", question),
            as_data("gold_answer", gold),
            as_data("answer", answer),
        ]
    )
    prompt = load_prompt(PROMPTS / "judge_answer.md")
    key = cache_key(prompt, user, Correctness)
    if cache and (held := cache.get(key, Correctness)) is not None:
        return held
    try:
        output = call(
            ROLES["judge"], prompt=prompt, user=user, schema=Correctness, budgets=budgets, providers=providers
        ).output
    except LLMStop:
        raise
    except LLMError as e:
        log.warning("judge_unscored", extra={"call": "correctness", "error": type(e).__name__})
        return None
    if cache:
        cache.put(key, output)
    return output


# ---------------------------------------------------------------- agreement


def cohen_kappa(a: Sequence[Hashable], b: Sequence[Hashable]) -> float | None:
    """Unweighted Cohen's kappa; None when chance agreement is certain (one class only) or no items."""
    n = len(a)
    if n == 0 or n != len(b):
        return None
    po = sum(x == y for x, y in zip(a, b, strict=True)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum(ca[k] * cb[k] for k in ca) / (n * n)
    if pe == 1:
        return None
    return (po - pe) / (1 - pe)


def agreement(a: Sequence[Hashable | None], b: Sequence[Hashable | None]) -> dict[str, Any]:
    """Percent agreement and kappa over the pairs both sides scored; `skipped` counts the rest."""
    if len(a) != len(b):
        raise ValueError(f"{len(a)} hand scores against {len(b)} judge scores")
    pairs = [(x, y) for x, y in zip(a, b, strict=True) if x is not None and y is not None]
    agree = sum(x == y for x, y in pairs)
    kappa = cohen_kappa([x for x, _ in pairs], [y for _, y in pairs])
    return {
        "n": len(pairs),
        "skipped": len(a) - len(pairs),
        "agree": agree,
        "percent": round(agree / len(pairs), 4) if pairs else None,
        "kappa": None if kappa is None else round(kappa, 4),
    }


def bootstrap_kappa(
    clusters: Sequence[Sequence[tuple[Hashable, Hashable]]],
    reps: int = BOOTSTRAP_REPS,
    seed: int = CHECK_SEED,
) -> tuple[float, float] | None:
    """A 95% percentile interval for kappa, resampling whole answers (their items move together)."""
    if not clusters:
        return None
    rng = random.Random(seed)
    values = []
    for _ in range(reps):
        sample = [pair for _ in clusters for pair in rng.choice(clusters)]
        k = cohen_kappa([x for x, _ in sample], [y for _, y in sample])
        if k is not None:
            values.append(k)
    if len(values) < reps // 2:  # mostly one class: no interval worth reporting
        return None
    values.sort()
    return round(values[int(0.025 * len(values))], 4), round(values[int(0.975 * len(values)) - 1], 4)


# ---------------------------------------------------------------- the check set


@dataclass(frozen=True)
class CheckSet:
    chosen: list[str]
    reserves: dict[str, list[str]] = field(default_factory=dict)  # group → next questions, in order
    group: dict[str, str] = field(default_factory=dict)  # question id → its group


def _group(q: Question) -> str | None:
    if q.set != "development" or q.type == "follow_up" or q.outcome not in ("answer", "partial"):
        return None
    if q.language == "en":
        return "english"
    return q.type


def choose_check_set(questions: Sequence[Question], exclude: frozenset[str] = frozenset()) -> CheckSet:
    """`CHECK_PLAN`'s questions in a seeded order, leaving out `exclude` and duplicates of chosen ones."""
    groups: dict[str, list[Question]] = {}
    for q in sorted(questions, key=lambda q: q.id):
        g = _group(q)
        if g is not None and q.id not in exclude:
            groups.setdefault(g, []).append(q)
    rng = random.Random(CHECK_SEED)
    for g in sorted(groups):
        rng.shuffle(groups[g])
    chosen: list[str] = []
    reserves: dict[str, list[str]] = {}
    group: dict[str, str] = {}
    for g, n in CHECK_PLAN:
        pool = [q for q in groups.get(g, []) if q.duplicate_of not in chosen]
        if len(pool) < n:
            raise ValueError(f"check set: group {g} has {len(pool)} questions left, needs {n}")
        chosen += [q.id for q in pool[:n]]
        reserves[g] = [q.id for q in pool[n:]]
        group.update({q.id: g for q in pool})
    return CheckSet(chosen, reserves, group)


# ---------------------------------------------------------------- control claims


def _distinct(sources: Sequence[Mapping[str, Any]], skip: set[str]) -> list[Mapping[str, Any]]:
    seen, out = set(skip), []
    for x in sources:
        if x["id"] not in seen:
            seen.add(x["id"])
            out.append(x)
    return out


def add_controls(answers: Sequence[Mapping[str, Any]], seed: int = CHECK_SEED) -> list[dict[str, Any]]:
    """Each answer plus two control claims with a known answer, at seeded positions, unmarked on the sheet.

    - **swap:** a real claim's text with another claim's sources, sharing none of its own: expected
      unsupported. The donor comes from the same answer (same filing, a near miss) when one shares no
      source with it, else one source from the next answer (an easy miss).
    - **extra:** a real claim with its own sources plus one it doesn't cite, from the same answer when
      there is one, else from the next answer: that added id is expected unneeded.

    Verify drops few claims and the judge's survivors are mostly supported, so without these the rarer
    classes (unsupported, unneeded) would have too few items for kappa to mean anything. Real claims
    keep their place in order and get `orig`, their number before controls went in.
    """
    rng = random.Random(seed)
    out = []
    for k, a in enumerate(answers):
        nxt = answers[(k + 1) % len(answers)]
        real = [{**c, "orig": n} for n, c in enumerate(a["claims"], 1)]
        borrowed = [x for c in nxt["claims"] for x in c["sources"]]

        made: list[dict[str, Any]] = []
        base = rng.choice(real)
        own = {x["id"] for x in base["sources"]}
        donors = [c for c in real if not own & {x["id"] for x in c["sources"]}]
        spare = _distinct(borrowed, own)
        if donors or spare:
            if donors:
                sources, frm = list(rng.choice(donors)["sources"]), a["id"]
            else:
                sources, frm = [rng.choice(spare)], nxt["id"]
            made.append({"text": base["text"], "verify_kept": None, "sources": sources,
                         "control": {"kind": "swap", "copied": base["orig"], "from": frm,
                                     "expected_supported": False}})  # fmt: skip

        base = rng.choice(real)
        own = {x["id"] for x in base["sources"]}
        pool, frm = _distinct([x for c in real for x in c["sources"]], own), a["id"]
        if not pool:
            pool, frm = _distinct(borrowed, own), nxt["id"]
        if pool:
            added = rng.choice(pool)
            made.append({"text": base["text"], "verify_kept": None, "sources": [*base["sources"], added],
                         "control": {"kind": "extra", "copied": base["orig"], "from": frm,
                                     "added": added["id"]}})  # fmt: skip
        if len(made) < 2:  # nothing uncited anywhere to borrow
            log.warning("controls_short", extra={"id": a["id"], "made": len(made)})

        claims: list[dict[str, Any]] = list(real)
        for c in made:
            claims.insert(rng.randrange(len(claims) + 1), c)
        out.append({**a, "claims": claims})
    return out


# ---------------------------------------------------------------- hand scores


def hand_skeleton(answers: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """A blank for every verdict the owner gives: correctness per answer, support and need per claim."""
    return [
        {
            "id": a["id"],
            "correct": None,
            "claims": [
                {"supported": None, "needed": {s["id"]: None for s in c["sources"]}} for c in a["claims"]
            ],
        }
        for a in answers
    ]


def missing_hand_scores(hand: Sequence[Mapping[str, Any]]) -> list[str]:
    """Every blank or invalid hand score, named; empty when the sheet is complete."""
    out = []
    for a in hand:
        if a.get("correct") not in CORRECTNESS:
            out.append(f"{a['id']}: correct")
        for n, c in enumerate(a["claims"], 1):
            if not isinstance(c.get("supported"), bool):
                out.append(f"{a['id']} claim {n}: supported")
            out += [
                f"{a['id']} claim {n}: needed {i}" for i, v in c["needed"].items() if not isinstance(v, bool)
            ]
    return out


def _score_dict(s: ClaimScore | Mapping[str, Any]) -> dict[str, Any]:
    return asdict(s) if isinstance(s, ClaimScore) else dict(s)


def check_report(
    hand: Sequence[Mapping[str, Any]],
    judged: Sequence[Mapping[str, Any]],
    answers: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Agreement per verdict family, with intervals, minority counts, the bar, and every disagreement;
    with `answers`, also support on real claims alone and how hand and judge read the control claims."""
    judged_by = {j["id"]: j for j in judged}
    claims_of = {a["id"]: a["claims"] for a in answers}
    real_support: tuple[list[Any], list[Any]] = ([], [])
    controls = {kind: {"n": 0, "hand_expected": 0, "judge_expected": 0} for kind in ("swap", "extra")}
    families: dict[str, list[list[tuple[Any, Any]]]] = {"support": [], "needed": [], "correctness": []}
    flat: dict[str, tuple[list[Any], list[Any]]] = {f: ([], []) for f in families}
    disagreements = []

    def add(family: str, cluster: list[tuple[Any, Any]], what: str, h: Any, j: Any, reason: str) -> None:
        flat[family][0].append(h)
        flat[family][1].append(j)
        if h is not None and j is not None:
            cluster.append((h, j))
            if h != j:
                disagreements.append({"what": what, "hand": h, "judge": j, "reason": reason})

    for a in hand:
        j = judged_by[a["id"]]
        support, needed, correct = [], [], []
        verdict = j.get("correct") or {}
        add("correctness", correct, f"{a['id']}: correct", a["correct"], verdict.get("verdict"),
            verdict.get("reason", ""))  # fmt: skip
        for n, (hc, jc) in enumerate(zip(a["claims"], j["claims"], strict=True), 1):
            jc = _score_dict(jc)
            where = f"{a['id']} claim {n}"
            add("support", support, f"{where}: supported", hc["supported"], jc["supported"], jc["reason"])
            control = (claims_of.get(a["id"]) or [{}] * n)[n - 1].get("control")
            if control is None:
                real_support[0].append(hc["supported"])
                real_support[1].append(jc["supported"])
            elif control["kind"] == "swap":
                tally = controls["swap"]
                tally["n"] += 1
                tally["hand_expected"] += hc["supported"] is False
                tally["judge_expected"] += jc["supported"] is False
            else:
                tally = controls["extra"]
                tally["n"] += 1
                tally["hand_expected"] += hc["needed"].get(control["added"]) is False
                tally["judge_expected"] += jc["needed"].get(control["added"]) is False
            for i, h in hc["needed"].items():
                add("needed", needed, f"{where}: needed {i}", h, jc["needed"].get(i), jc["reason"])
        families["support"].append(support)
        families["needed"].append(needed)
        families["correctness"].append(correct)

    report: dict[str, Any] = {}
    for family, clusters in families.items():
        stats = agreement(*flat[family])
        hand_counts = Counter(x for x in flat[family][0] if x is not None)
        stats["hand_classes"] = {str(k): v for k, v in sorted(hand_counts.items(), key=str)}
        stats["minority"] = min(hand_counts.values()) if len(hand_counts) > 1 else 0
        stats["kappa_ci95"] = bootstrap_kappa([c for c in clusters if c])
        report[family] = stats
    if answers:
        report["support_real"] = agreement(*real_support)
        report["controls"] = controls
    report["bar"] = _against_bar(report)
    report["disagreements"] = disagreements
    return report


def _against_bar(report: Mapping[str, Any]) -> dict[str, str]:
    out = {}
    for family, rule in BAR.items():
        s = report[family]
        if s["minority"] < MIN_MINORITY or s["kappa"] is None:
            out[family] = "inconclusive"
            continue
        ok = s["kappa"] >= rule["kappa"] and s["percent"] >= rule.get("percent", 0)
        out[family] = "pass" if ok else "fail"
    return out


# ---------------------------------------------------------------- collect and check


def answer_record(q: Question, result: Any) -> dict[str, Any] | None:
    """One answer for the sheet, or None when it has no claims to score."""
    drafted, evidence = result.drafted, result.evidence
    if drafted is None or evidence is None or not drafted.claims:
        return None
    kept = {c.text for c in result.answer.claims} if result.answer else set()
    return {
        "id": q.id,
        "question": q.question,
        "gold": q.answer,
        "answer": result.text,
        "outcome": result.outcome,
        "claims": [
            {"text": c.text, "verify_kept": c.text in kept, "sources": [asdict(s) for s in c.sources]}
            for c in claims_for_judge(drafted, evidence)
        ],
    }


def collect(
    questions: Sequence[Question], ask: Callable[[str], Any], exclude: frozenset[str] = frozenset()
) -> list[dict[str, Any]]:
    """Answer the check set's questions; a claimless answer is replaced from its group's reserves."""
    check = choose_check_set(questions, exclude)
    by_id = {q.id: q for q in questions}
    reserves = {g: list(ids) for g, ids in check.reserves.items()}
    out = []
    for qid in check.chosen:
        group = check.group[qid]
        while True:
            q = by_id[qid]
            record = answer_record(q, ask(q.question))
            if record is not None:
                record["group"] = group
                out.append(record)
                break
            log.warning("check_replaced", extra={"id": qid, "group": group})
            if not reserves[group]:
                raise RuntimeError(f"check set: group {group} ran out of questions with claims")
            qid = reserves[group].pop(0)
    return out


def sheet_markdown(answers: Sequence[Mapping[str, Any]]) -> str:
    """What the owner reads to score by hand, in two parts: the claims first, the published answers after.

    No verify or judge output is on it, and part 1 shows no published answer: which claims it leaves out
    would tell which ones verify dropped. Score part 1 before reading part 2.
    """
    lines = ["# Judge check: hand scoring sheet", "",
             "Fill `hand_scores.json` in this folder. Score part 1 before reading part 2: the published "
             "answers would show which claims the pipeline kept.", "",
             "# Part 1: claims (`supported`, `needed`)", "",
             "Per claim `supported`: true when its cited sources, read together, state all of it. Per cited "
             "id `needed`: true when that source supports any part of the claim. Claims are numbered in the "
             "same order as in the JSON.", ""]  # fmt: skip
    for a in answers:
        lines += [f"## {a['id']}", ""]
        for n, c in enumerate(a["claims"], 1):
            lines += [f"### Claim {n}", "", c["text"], ""]
            for s in c["sources"]:
                link = f" ([DART]({s['link']}))" if s.get("link") else ""
                body = "\n".join(f"> {line}" for line in s["text"].splitlines())
                lines += [f"- `{s['id']}`{link}", "", body, ""]
    lines += ["# Part 2: answers (`correct`)", "",
              "Per answer `correct`: correct / partial / wrong, the published answer against the gold "
              "answer.", ""]  # fmt: skip
    for a in answers:
        lines += [f"## {a['id']}", "", f"**Question:** {a['question']}", "", f"**Gold:** {a['gold']}", "",
                  "**Answer (as published):**", "", a["answer"], ""]  # fmt: skip
    return "\n".join(lines)


def judge_answers(
    answers: Sequence[Mapping[str, Any]],
    as_of: str,
    *,
    providers: Mapping[str, Provider],
    budget: Budget,
) -> tuple[list[dict[str, Any]], bool]:
    """The judge's verdicts on every answer, and whether the run finished (a stop leaves it incomplete)."""
    judged = []
    try:
        for a in answers:
            claims = [
                JudgedClaim(c["text"], tuple(SourceText(**s) for s in c["sources"])) for c in a["claims"]
            ]
            scores = judge_support(claims, providers=providers, budgets=[budget])
            verdict = judge_correctness(
                a["question"], a["gold"], a["answer"], as_of, providers=providers, budgets=[budget]
            )
            judged.append(
                {"id": a["id"], "claims": scores, "correct": verdict.model_dump() if verdict else None}
            )
    except LLMStop as e:
        log.error("judge_stopped", extra={"error": type(e).__name__, "judged": len(judged)})
        return judged, False
    return judged, True


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=_jsonable) + "\n")


def _jsonable(o: Any) -> Any:
    if isinstance(o, ClaimScore):
        return asdict(o)
    raise TypeError(type(o).__name__)


def _used(batch: int) -> frozenset[str]:
    """Every question earlier batches answered or skipped (their sheets list the answered ones)."""
    used: set[str] = set()
    for b in range(1, batch):
        meta = json.loads((CHECK_DIR / f"batch{b}" / "answers.json").read_text())
        used |= set(meta["tried"])
    return frozenset(used)


def run_collect(batch: int, ask: Callable[[str], Any], questions: Sequence[Question]) -> Path:
    tried: list[str] = []

    def asking(question: str) -> Any:
        tried.append(next(q.id for q in questions if q.question == question))
        return ask(question)

    answers = add_controls(collect(questions, asking, _used(batch)))
    folder = CHECK_DIR / f"batch{batch}"
    _write(folder / "answers.json", {"batch": batch, "seed": CHECK_SEED, "tried": tried, "answers": answers,
                                     "run": run_record()})  # fmt: skip
    _write(folder / "hand_scores.json", hand_skeleton(answers))
    (folder / "sheet.md").write_text(sheet_markdown(answers))
    return folder


def deciding(batches: Sequence[int], per_batch: Mapping[str, Mapping[str, Any]]) -> str:
    """The rule fixed before batch 2's results: the last batch decides when every gated family has
    `MIN_MINORITY` items in its rarer class; otherwise the batches pooled (one batch: that batch)."""
    last = per_batch[str(batches[-1])]
    if len(batches) == 1 or all(last[f]["minority"] >= MIN_MINORITY for f in BAR):
        return f"batch {batches[-1]}"
    return "pooled"


def _load_batch(batch: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    folder = CHECK_DIR / f"batch{batch}"
    answers = json.loads((folder / "answers.json").read_text())["answers"]
    hand = json.loads((folder / "hand_scores.json").read_text())
    if blanks := missing_hand_scores(hand):
        raise ValueError(f"batch {batch}: {len(blanks)} hand scores are blank or invalid, first: {blanks[0]}")
    if [h["id"] for h in hand] != [a["id"] for a in answers]:
        raise ValueError(f"batch {batch}: hand_scores.json doesn't list the answers of answers.json in order")
    return answers, hand


def run_check(
    batches: int | Sequence[int],
    as_of: str,
    providers: Mapping[str, Provider],
    max_spend: float = DEFAULT_MAX_SPEND,
) -> tuple[Path, dict[str, Any]]:
    """Judge every batch named, then report each batch, the batches pooled, and which one decides."""
    batches = [batches] if isinstance(batches, int) else list(batches)
    loaded = {b: _load_batch(b) for b in batches}  # every sheet complete before any judge call
    budget = Budget("judge_check", max_spend)
    report: dict[str, Any] = {"batches": batches, "complete": True, "judged": []}
    judged_by: dict[int, list[dict[str, Any]]] = {}
    for b in batches:
        judged, complete = judge_answers(loaded[b][0], as_of, providers=providers, budget=budget)
        judged_by[b] = judged
        report["judged"] += [j["id"] for j in judged]
        if not complete:
            report["complete"] = False
            break
    if report["complete"]:
        per = {str(b): check_report(loaded[b][1], judged_by[b], loaded[b][0]) for b in batches}
        pooled = check_report(
            [h for b in batches for h in loaded[b][1]],
            [j for b in batches for j in judged_by[b]],
            [a for b in batches for a in loaded[b][0]],
        )
        decides = deciding(batches, per)
        report |= {"per_batch": per, "pooled": pooled, "decides": decides}
        report |= pooled if decides == "pooled" else per[decides.split()[1]]
    verdicts = [j for b in batches for j in judged_by.get(b, [])]
    report |= {"spend": budget.summary(), "run": run_record(run_max_usd=max_spend), "verdicts": verdicts}
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = RESULTS_DIR / f"{stamp}_judge_check_batch{'-'.join(map(str, batches))}.json"
    _write(path, report)
    return path, report


def _summary(report: Mapping[str, Any]) -> str:
    if not report["complete"]:
        return f"incomplete: judged {len(report['judged'])} answers before a stop"
    rows = []
    for family in ("support", "needed", "correctness"):
        s = report[family]
        verdict = report["bar"].get(family, "")
        rows.append(f"{family:12} n={s['n']:3} agree={s['percent']} kappa={s['kappa']} "
                    f"ci95={s['kappa_ci95']} minority={s['minority']} {verdict}")  # fmt: skip
    rows.append(f"decided on: {report['decides']}")
    if "controls" in report:
        rows += [f"{kind:12} n={c['n']:3} hand={c['hand_expected']} judge={c['judge_expected']} (as expected)"
                 for kind, c in report["controls"].items()]  # fmt: skip
    return "\n".join(rows)


def main(
    argv: Sequence[str] | None = None,
    *,
    asker: Callable[[], Any] | None = None,
    providers: Callable[[], Mapping[str, Provider]] | None = None,
) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.judge", description="Check the AI judge.")
    parser.add_argument("command", choices=["collect", "check"])
    parser.add_argument("--batch", type=int, nargs="+", default=[1])
    parser.add_argument("--max-spend", type=float, default=DEFAULT_MAX_SPEND)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr, format="%(levelname)s %(name)s %(message)s")
    from dotenv import load_dotenv

    from evals.snapshot import load_snapshot

    load_dotenv(EVALS.parent / ".env")
    if args.command == "collect":
        if (done := CHECK_DIR / f"batch{args.batch[-1]}" / "hand_scores.json").exists():
            # collecting again would overwrite the hand scores (review, checkpoint 6a)
            print(f"{done} exists: pick a new --batch, or move that folder first", file=sys.stderr)
            return 1
        with (asker or _real_asker)() as ask:
            folder = run_collect(args.batch[-1], ask, load_testset(TESTSET))
        print(f"sheet: {folder / 'sheet.md'}\nscore in: {folder / 'hand_scores.json'}")
        return 0
    get = providers or _real_providers
    path, report = run_check(args.batch, load_snapshot().as_of.isoformat(), get(), args.max_spend)
    print(f"{_summary(report)}\nsaved: {path}")
    return 0 if report["complete"] else 1


def _real_providers() -> Mapping[str, Provider]:
    from backend.llm.call import providers_from_env, require_keys

    require_keys([ROLES["judge"]])
    return providers_from_env()


class _real_asker:
    """The pipeline end to end, over the frozen eval snapshot (as `python -m backend.agent` runs it)."""

    def __enter__(self) -> Callable[[str], Any]:
        from dataclasses import replace

        from backend.agent.__main__ import real_deps
        from backend.agent.graph import answer_question
        from backend.ingest import store
        from backend.search.keyword import SearchFilters
        from evals.snapshot import load_snapshot

        self._conn = store.connect()
        conn = self._conn.__enter__()
        # the snapshot's filings only, as `evals.answer` searches (review, checkpoint 6a)
        deps = replace(
            real_deps(store.OneConnection(conn)), base=SearchFilters(rcept_nos=load_snapshot().rcept_nos)
        )
        return lambda question: answer_question(question, deps=deps)

    def __exit__(self, *exc: object) -> None:
        self._conn.__exit__(*exc)


if __name__ == "__main__":
    sys.exit(main())
