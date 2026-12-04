"""The evidence check (task 6b.9, SPEC §10.3 step 4, ADR 0055 decision 8): does a research loop's
sub-question have evidence? Rules first; the LLM grades only what the rules can't settle.

    from backend.agent.evidence import check
    out = check(question, scope_text, tools.results, figures=len(tools.figures), floor=floor_for(question),
                providers=deps.providers, budgets=[loop_budget, question_budget])
    out.verdict      # pass | fail | ungraded
    out.results      # the searches, with graded passages moved (below)
    out.drops        # passages the grader took out of the evidence (stage "evidence")

**The rules** (`rules`, no model call), over the loop's searches and figures:
- **pass** on a passage at or above its search's cutoff (`SearchResult.passages` of a scored search), or on
  any figure `get_financials` returned;
- **grade** when no rule passes but a top-5 passage sits between the floor and its search's cutoff (the
  band), or a search fell back to the merge order (unscored: ADR 0055 replaces ADR 0043's hybrid-rank
  rule with the grader), or the loop read a section (`read_section`, task 6b.12, ADR 0075: unscored chunks,
  graded like fallback passages, so a read of the wrong or a partial section passes nothing by itself);
- **fail** when every top-5 passage is under the floor ("under_floor") or there is none ("no_passage").

**The grader** (`check`, role `grade`, `prompts/grade.md`): one structured call on the candidates, each
passage graded under the strict rule (it states what the question asks, not merely its words;
`research/findings/agentic-rag-references.md`). Its grades move evidence:
- a band passage graded as evidence joins its search's kept passages, so generate reads it; one graded
  out stays where it was, a cutoff drop (logged by the graph as stage "cutoff");
- a fallback passage graded out leaves the evidence and is logged here as a drop at stage "evidence"
  (ADR 0051: every place that drops evidence logs it);
- the sub-question passes when at least one candidate is graded as evidence ("graded"), else fails.
A grade naming an id it wasn't shown is ignored. If both models fail, the check is "ungraded": the
evidence stays as the search left it (a fallback search's passages reach generate unscored, as in
pipeline mode, where verify checks every claim), and nothing is retried or reported missing. A budget
stop or a cancel (`LLMStop`) propagates: the research loop decides whose cap it was.

The loop (`research.py`) retries a failed check and reports the sub-question missing after the last
retry; this module only judges.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from backend.agent.generate import Drop
from backend.agent.retrieve import Passage, SearchResult
from backend.llm.call import Budget, LLMError, LLMStop, StrictOutput, call
from backend.llm.prompts import as_data, load_prompt
from backend.llm.settings import ROLES

log = logging.getLogger("evidence")

PROMPTS = Path(__file__).parent / "prompts"
MAX_GRADED = 12  # passages per grade call, best first; a fallback passage past it leaves the evidence
GRADE_PASSAGE_CHARS = 1200  # of each passage the grader reads

Reason = Literal["figure", "cutoff", "read", "band", "fallback", "under_floor", "no_passage"]


@dataclass(frozen=True)
class RuleCheck:
    verdict: Literal["pass", "grade", "fail"]
    reason: Reason
    candidates: tuple[Passage, ...] = ()  # what the grader reads now: each once, none graded before


class Grade(StrictOutput):
    source_id: str
    answers: bool  # the passage itself states what the question asks


class Grades(StrictOutput):
    grades: list[Grade]


@dataclass(frozen=True)
class Checked:
    verdict: Literal["pass", "fail", "ungraded"]
    reason: str  # a rule's reason, or "graded" when grades decided
    results: tuple[SearchResult, ...]  # the searches, graded passages moved
    drops: tuple[Drop, ...] = ()  # passages graded out, or left ungraded past the cap (stage "evidence")
    grades: Mapping[str, bool] = field(default_factory=dict)  # this call's grades, by source id
    cost_usd: float = 0.0


def _gradable(results: Sequence[SearchResult], floor: float) -> list[Passage]:
    """Band passages (between the floor and their search's cutoff), best score first, then fallback
    passages in rank order; each source id once, where it first appears."""
    band = sorted(
        (
            p
            for r in results
            if not r.fallback
            for p in r.dropped
            if p.rerank_score is not None and floor <= p.rerank_score < (r.cutoff or 0.0)
        ),
        key=lambda p: -(p.rerank_score or 0.0),
    )
    # unscored: a fallback search's passages, then a read section's chunks (task 6b.12), in rank order
    fallback = [p for r in results if r.fallback for p in r.passages]
    fallback += [p for r in results if r.read and not r.fallback for p in r.passages]
    first: dict[str, Passage] = {}
    for p in (*band, *fallback):
        first.setdefault(p.source_id, p)
    return list(first.values())


def rules(
    results: Sequence[SearchResult], *, figures: int, floor: float, graded: Mapping[str, bool] | None = None
) -> RuleCheck:
    """The rule verdict on a sub-question's searches and figure count (no model call). `graded` holds the
    grades of earlier checks in the loop: those passages are not graded again."""
    graded = graded or {}
    if figures:
        return RuleCheck("pass", "figure")
    if any(r.passages for r in results if not r.fallback and not r.read):
        return RuleCheck("pass", "cutoff")
    pool = _gradable(results, floor)
    if pool:
        band = any(p.rerank_score is not None for p in pool)  # fallback and read passages are unscored
        fresh = tuple(p for p in pool if p.source_id not in graded)[:MAX_GRADED]
        unscored = "fallback" if any(r.fallback and r.passages for r in results) else "read"
        return RuleCheck("grade", "band" if band else unscored, fresh)
    if any(r.dropped for r in results):
        return RuleCheck("fail", "under_floor")
    return RuleCheck("fail", "no_passage")


def check(
    question: str,
    scope: str,
    results: Sequence[SearchResult],
    *,
    figures: int,
    floor: float,
    providers: Mapping[str, Any],
    budgets: Sequence[Budget],
    graded: Mapping[str, bool] | None = None,
) -> Checked:
    """The evidence check on one sub-question: the rules, then the grader on what they leave open
    (passages graded by an earlier check keep their grade and cost no call)."""
    results = tuple(results)
    graded = dict(graded or {})
    ruled = rules(results, figures=figures, floor=floor, graded=graded)
    if ruled.verdict != "grade":
        return Checked(ruled.verdict, ruled.reason, results)
    new: dict[str, bool] = {}
    cost = 0.0
    if ruled.candidates:
        blocks = "\n\n".join(
            f"[{p.source_id}] {p.hit.header}\n{p.hit.content[:GRADE_PASSAGE_CHARS]}" for p in ruled.candidates
        )
        user = "\n\n".join(
            [as_data("question", question), as_data("scope", scope), as_data("passages", blocks)]
        )
        try:
            out = call(
                ROLES["grade"],
                prompt=load_prompt(PROMPTS / "grade.md"),
                user=user,
                schema=Grades,
                providers=providers,
                budgets=budgets,
            )
        except LLMStop:
            raise
        except LLMError as exc:
            log.warning("evidence_grade_failed", extra={"fields": {"error": type(exc).__name__}})
            return Checked("ungraded", ruled.reason, results)
        shown = {p.source_id for p in ruled.candidates}
        yes = {g.source_id for g in out.output.grades if g.answers and g.source_id in shown}
        new = {i: i in yes for i in shown}
        cost = out.cost_usd
    verdicts = graded | new
    moved, drops = _apply(results, verdicts)
    pool = {p.source_id for p in _gradable(results, floor)}
    accepted = [i for i in pool if verdicts.get(i)]
    log.info(
        "evidence_graded",
        extra={"fields": {"rule": ruled.reason, "graded": len(new), "evidence": len(accepted)}},
    )
    return Checked("pass" if accepted else "fail", "graded", moved, drops, grades=new, cost_usd=cost)


def _apply(
    results: tuple[SearchResult, ...], verdicts: Mapping[str, bool]
) -> tuple[tuple[SearchResult, ...], tuple[Drop, ...]]:
    """Band passages graded as evidence join their search's kept passages (in rank order); a band passage
    graded out stays a cutoff drop and is logged here too. A fallback search or a section read keeps only
    the passages graded as evidence: one graded out, or past the grader's cap, leaves the evidence. Each
    is a drop at stage "evidence"."""
    out, drops = [], []
    for r in results:
        if r.fallback or r.read:
            gone = [p for p in r.passages if not verdicts.get(p.source_id, False)]
            drops += [
                Drop(
                    p.source_id,
                    "graded_out" if p.source_id in verdicts else "not_graded",
                    "reranker fallback" if r.fallback else "section read",
                    stage="evidence",
                    target="passage",
                )
                for p in gone
            ]
            out.append(replace(r, passages=tuple(p for p in r.passages if p not in gone)))
            continue
        drops += [
            Drop(p.source_id, "graded_out", "band", stage="evidence", target="passage")
            for p in r.dropped
            if verdicts.get(p.source_id) is False
        ]
        promoted = [p for p in r.dropped if verdicts.get(p.source_id)]
        if not promoted:
            out.append(r)
            continue
        kept = tuple(sorted((*r.passages, *promoted), key=lambda p: p.rank))
        out.append(replace(r, passages=kept, dropped=tuple(p for p in r.dropped if p not in promoted)))
    unique = tuple(dict.fromkeys(drops))
    for d in unique:
        log.info("evidence_dropped", extra={"fields": {"source_id": d.what, "reason": d.reason}})
    return tuple(out), unique
