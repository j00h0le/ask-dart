"""The planner (task 6b.11, SPEC §10.3 step 2, ADR 0070): one sub-question per router target.

    from backend.agent.plan import plan
    p = plan(u, route(u), providers=..., budgets=[budget])
    p.subs        # one `Sub` per target, in the router's order: its scope, question, queries and label
    p.source      # "simple" (no call), "planner" (the model wrote them) or "template" (its call failed)

**Code fixes the targets, the model writes the words** (the owner's choice, 2026-12-04). The router's
targets are numbered for the model; it returns, for each number, a question about that target alone and
1-3 report-term queries (role `plan`, ADR 0061 decision 1). The loop reranks its passages against that
question, so the comparison's other company and its "which is larger" stay out of what the reranker
reads. Code checks each entry and falls back to a template it writes (`<label>: <question>`, with the
understand node's queries) for a target the model skipped, numbered twice or out of range, or whose
question is empty, holds markup, or names a company outside its target. A failed call gives every target
its template; a budget stop or a cancel stops the question. The simple route makes no call.

The model's question reaches only the loop (its opening, as data, and the reranker); what the visitor
sees of a sub-question is its label, which code writes (ADR 0064's rule).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from backend.agent.generate import MARKUP
from backend.agent.resolve import find_companies
from backend.agent.route import Route
from backend.agent.tools import Scope
from backend.agent.understand import Understanding, clean_queries
from backend.llm.call import Budget, CallResult, LLMError, LLMStop, Provider, StrictOutput, call
from backend.llm.prompts import as_data, load_prompt
from backend.llm.settings import ROLES

log = logging.getLogger("plan")

PROMPT = Path(__file__).parent / "prompts" / "plan.md"
MAX_SUB_QUESTION_CHARS = 300


class SubQuestion(StrictOutput):
    target: int  # the target's number as listed
    question: str
    queries: list[str]


class Plan(StrictOutput):
    """What the planner returns (field meanings: `prompts/plan.md`)."""

    sub_questions: list[SubQuestion]


@dataclass(frozen=True)
class Sub:
    scope: Scope
    question: str  # what the loop researches and reranks against
    queries: tuple[str, ...]
    label: str  # code's: the companies and periods, in the question's language
    planned: bool  # the planner's words; False: code's template


@dataclass(frozen=True)
class Planned:
    subs: tuple[Sub, ...]
    source: Literal["simple", "planner", "template"]
    call: CallResult[Plan] | None = None


def plan(
    u: Understanding, r: Route, *, providers: Mapping[str, Provider], budgets: Sequence[Budget]
) -> Planned:
    english = bool(u.form and u.form.language == "en")
    if r.kind == "simple":
        scope = r.targets[0]
        return Planned((Sub(scope, u.question, u.queries, scope.label(english=english), True),), "simple")
    labels = [t.label(english=english) for t in r.targets]
    try:
        result = call(
            ROLES["plan"],
            prompt=load_prompt(PROMPT),
            user=_user(u, labels, english),
            schema=Plan,
            providers=providers,
            budgets=budgets,
        )
    except LLMStop:  # a cap or a cancel: the question stops
        raise
    except LLMError as exc:  # every target gets code's template
        log.warning("plan_failed", extra={"fields": {"error": type(exc).__name__}})
        return Planned(
            tuple(_template(u, t, lb) for t, lb in zip(r.targets, labels, strict=True)), "template"
        )
    written: dict[int, SubQuestion] = {}
    for s in result.output.sub_questions:
        written.setdefault(s.target, s)  # the first entry for a number
    subs = []
    for n, (target, label) in enumerate(zip(r.targets, labels, strict=True), start=1):
        s = written.get(n)
        why = _rejected(s, target) if s else "skipped"
        if why:
            log.info("plan_template", extra={"fields": {"target": n, "why": why}})
            subs.append(_template(u, target, label))
        else:
            assert s is not None
            question = " ".join(s.question.split())[:MAX_SUB_QUESTION_CHARS]
            subs.append(Sub(target, question, clean_queries(s.queries, question), label, True))
    source = "planner" if any(s.planned for s in subs) else "template"  # none kept: the template run
    return Planned(tuple(subs), source, result)


def _user(u: Understanding, labels: Sequence[str], english: bool) -> str:
    parts = [
        as_data("question", u.question),
        as_data("targets", "\n".join(f"{n}. {label}" for n, label in enumerate(labels, start=1))),
    ]
    if u.queries:
        parts.append(as_data("suggested_queries", "\n".join(u.queries)))
    if u.form and u.form.metric:
        parts.append(as_data("asked_for", u.form.metric))
    parts.append(f"The question is in {'English' if english else 'Korean'}.")
    return "\n\n".join(parts)


def _rejected(s: SubQuestion, target: Scope) -> str:
    text = s.question.strip()
    if not text:
        return "empty"
    if MARKUP.search(text):
        return "markup"
    named = {c.corp_code for m in find_companies(text) for c in m.companies}
    if named - {c.corp_code for c in target.companies}:
        return "another company"
    return ""


def _template(u: Understanding, target: Scope, label: str) -> Sub:
    return Sub(target, f"{label}: {u.question}", u.queries, label, False)
