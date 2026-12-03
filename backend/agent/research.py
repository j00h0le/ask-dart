"""The research loop, simple route (task 6b.8; SPEC §10.3 step 3; ADR 0061 decision 4, ADR 0066): agent
mode's evidence step. The model calls the research tools until it stops or a cap in code is hit; a cap
leads to the best-effort step; what the tools returned feeds 6a's generate and verify unchanged.

    from backend.agent.research import research
    deps = Deps(..., research=research)
    answer_question(question, deps=deps, mode="agent")   # the graph calls research(u, deps=, budget=, ...)

**One loop per sub-question, an explicit `StateGraph`** (ADR 0014: no `create_agent`). The simple route
has one sub-question, the standalone question; the router and planner (task 6b.11) add more, run in
parallel. The loop's graph:

    START → turn ─┬─ calls ──→ tools ─┬─ under the caps → turn
                  │                   └─ a cap → best_effort → check → END
                  ├─ text ending → check ─┬─ pass, or missing → END
                  │                       └─ fail, a retry left → turn
                  ├─ restart on the fallback → turn
                  └─ a cap → best_effort → check → END

- `turn`: one tool-calling turn of the research role (`call_tools`). The loop's conversation, tools and
  counters live on the `Loop` object; graph state is only a node counter, so no filing text is ever in a
  checkpoint. The loop graph is also compiled with `checkpointer=False`, so it saves nothing whatever a
  parent lends it (a test checks the thread's store holds no loop checkpoint).
- `tools`: runs the turn's calls in order (`ResearchTools`), each traced as its own Langfuse span
  (`tool-<name>`), streamed as a step (`step`) and reported (`report`, so a stop mid-loop keeps its
  counts). Every call is answered, run or not.
- `check`: the evidence check on the loop's sub-question (task 6b.9, `evidence.py`, ADR 0055 decision
  8; on the simple route the sub-question is the whole question). Rules first: a passage at or above the
  cutoff or a figure passes; the grader reads passages between the floor and the cutoff, or a fallback
  search's, and the passages it accepts reach generate. A fail sends the loop back to its model with a
  note written by code (`RETRY_NOTE`), at most `MAX_EVIDENCE_RETRIES` times, within the loop's turn and
  search caps (ADR 0061 decision 4); a retry that brought no new chunk id stops early. A sub-question
  still failing is reported missing in a line code writes (`_missing_gap`: the scope's companies and
  periods). After best-effort (a cap was hit) the check runs once, with no retry, and leaves the gaps to
  best-effort. If the grader is down, or the loop's own cap stops it, the evidence stays as the searches
  left it ("ungraded"). A fallback restart starts from the opening message, so a retry's note is lost
  with it; the retry count is not.
- `best_effort`: one structured call (role `best_effort`) on the research log: what was found (the trace
  only) and the parts missing, each as company, period and a few words. Code writes each gap line from a
  part, the company and period checked against the scope (ADR 0064's rule: no free model text reaches
  the visitor beyond the short item), and generate states the gaps as missing, so the answer is partial.
  If the call fails, code writes one gap naming the scope instead. It runs only on the question's budget,
  inside the reserve. A loop that hit a cap but found everything can still end as an answer (ADR 0066).

**Caps, all in code** (`backend/llm/settings.py`):
- **Turns:** `MAX_LOOP_TURNS` tool turns per loop, a restart's included.
- **Calls per turn:** the first `MAX_TURN_CALLS` run; the rest are answered as refused, not run.
- **Searches:** `MAX_LOOP_SEARCHES` `search_filings` runs per loop; later ones are refused.
- **Time and spend:** the loop has its own `Budget`, charged beside the question's (listed first, so a
  try that fits neither stops the loop): the question's time left less `AGENT_RESERVE_SECONDS`, and its
  spend left less `AGENT_RESERVE_USD`, so best-effort, generate and verify keep their primary deadlines
  and reservations. Time is checked before each turn and each tool call. A loop out of either goes to
  best-effort; the question's own caps (and a cancel) still stop the question.
- **Size:** a conversation past `MAX_LOOP_PROMPT_CHARS` goes to best-effort, so no turn reaches the
  long-prompt rate or a reservation the loop can't hold.
- **Model failure:** a turn whose models fail goes to best-effort, after one restart (below).
- **`recursion_limit`:** `LOOP_WORST_CASE_STEPS` is the most steps the caps allow (every turn with
  calls, one failed turn that restarts, best-effort, and LangGraph's input step); the limit adds
  `RECURSION_MARGIN`. A
  `GraphRecursionError` still ends as best-effort, cap "steps", never as a crash. Tests drive every
  counter to its maximum against the built graph.

**The fallback restarts the whole loop** (ADR 0061 decision 2): a loop with turns whose models fail
restarts its sub-question once on the fallback provider, with the same tools; a call identical to one the
loop already ran is answered from the loop's cache, so the restart costs model calls, not searches. A
repeat within one conversation gets a one-line pointer instead of the result again. Repeats aren't counted
as tool calls (they ran nothing); the trace counts them.

Each stopped loop records one cap in `caps_hit`: "turns", "time", "spend", "size", "model" or "steps".
The cap and the gaps are reported as soon as they are set, so a question stopped later keeps them.

Sources (LangGraph 1.2.24, checked against the installed package): a graph invoked from inside a node,
https://docs.langchain.com/oss/python/langgraph/use-subgraphs; `compile(checkpointer=False)` uses no
checkpointer even when a parent lends one (`Pregel._resolve_checkpointer`); an explicit `recursion_limit`
in the child's config wins over the parent's (`_internal/_config.ensure_config` merges the passed config
over the ambient one); `GraphRecursionError`, https://docs.langchain.com/oss/python/langgraph/graph-api.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any, TypedDict

from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph

from backend import tracing
from backend.agent import evidence
from backend.agent.generate import MARKUP, Drop
from backend.agent.resolve import _en_period, _ko_period
from backend.agent.tools import EVENTS, TOOLS, Outcome, ResearchOutcome, ResearchTools, Scope, fit
from backend.agent.understand import Understanding
from backend.llm.call import (
    Budget,
    BudgetExceeded,
    LLMError,
    LLMStop,
    StrictOutput,
    call,
)
from backend.llm.prompts import as_data, load_prompt
from backend.llm.settings import (
    AGENT_RESERVE_SECONDS,
    AGENT_RESERVE_USD,
    MAX_EVIDENCE_RETRIES,
    MAX_LOOP_SEARCHES,
    MAX_LOOP_TURNS,
    MAX_TURN_CALLS,
    ROLES,
)
from backend.llm.tools import ToolCall, ToolConversation, ToolResult, ToolTurn, call_tools
from backend.search.rerank import floor_for

log = logging.getLogger("research")

PROMPTS = Path(__file__).parent / "prompts"
# LangGraph steps at the caps' worst case: every turn has calls (turn + tools), one failed turn restarts
# the loop (one more turn), then best-effort and the evidence check; plus LangGraph's own input step (N
# node runs need a `recursion_limit` of N + 1, checked against 1.2.24). A turn that ends in text goes to
# the check instead of the tools, so an evidence retry adds no step the turn cap doesn't already count.
LOOP_WORST_CASE_STEPS = 2 * MAX_LOOP_TURNS + 3 + 1
RECURSION_MARGIN = 2


def loop_recursion_limit() -> int:
    return LOOP_WORST_CASE_STEPS + RECURSION_MARGIN


LOOP_RECURSION_LIMIT = loop_recursion_limit()
# a loop's conversation, in characters: past it the loop goes to best-effort, so a turn's prompt stays under
# Haiku's long-prompt rate (100,000) and its reservation small (ADR 0066)
MAX_LOOP_PROMPT_CHARS = 60_000
MAX_LOG_CHARS = 40_000  # of the research log the best-effort step reads (within the spend reserve's 50,000)
MAX_GAPS = 5
MAX_ITEM_CHARS = 60  # of a missing part's model-written item
DIGIT = re.compile(r"\d")
# loop time a turn or a tool call needs to start: a search (embedding, the database, a paced Voyage
# rerank with its retry) or a model turn can take several seconds past its start, and the reserve has no
# margin of its own
LOOP_MIN_STEP_S = 10.0
MAX_DESCRIBE_CHARS = 40  # of each model-written value in a step line
CAP_WORDS = {
    "turns": "turn limit",
    "time": "time limit",
    "spend": "spend limit",
    "model": "model failure",
    "steps": "step limit",
    "size": "size limit",
}
REPEAT = "same call as earlier in this research; its result is above, unchanged"
# the evidence check's note to the loop on a retry (task 6b.9): written by code, no filing text
RETRY_NOTE = (
    "Evidence check: no passage you found was accepted as evidence (none scored high enough, or was "
    "judged to state what the question asks), and no figure came back. Search again with other terms "
    "(a section's own words, a synonym the filings use) or use another tool. If the filings don't hold "
    "it, reply that you couldn't find it."
)


class MissingPart(StrictOutput):
    company: str  # as listed in the scope; any other is dropped
    period: str | None  # a scope period, or null
    item: str  # what is missing, a few words


class BestEffort(StrictOutput):
    """What the best-effort step returns (field meanings: `prompts/best_effort.md`). Code writes each gap
    line from a missing part: the company and period checked against the scope, the item cut short."""

    found: list[str]
    missing: list[MissingPart]


class LoopState(TypedDict):
    nodes: int  # node runs so far (for the trace); the loop's working objects live on `Loop`


def _ignore(_: Any) -> None:
    pass


def research(
    u: Understanding,
    *,
    deps: Any,
    budget: Budget,
    guard: Callable[[], None],
    report: Callable[[ResearchOutcome], None] = _ignore,
    step: Callable[[str], None] = _ignore,
) -> ResearchOutcome:
    """Agent mode's research step (`graph.Deps.research`): one loop on the simple route."""
    loop = Loop(u, deps=deps, budget=budget, guard=guard, report=report, step=step)
    with tracing.observe("research-loop", as_type="agent", input={"question": u.question}) as obs:
        out = loop.run()
        obs.update(
            output={
                "turns": loop.turns,
                "restarted": loop.restarted,
                "caps_hit": list(out.caps_hit),
                "best_effort": out.best_effort,
                "found": loop.found,
                "repeats": loop.repeats,
                "gaps": list(out.gaps),
                "ending": loop.ending,
            }
        )
    return out


class Loop:
    """One research loop: its conversation, tools, budget and counters. Not shared between threads."""

    def __init__(
        self,
        u: Understanding,
        *,
        deps: Any,
        budget: Budget,
        guard: Callable[[], None],
        report: Callable[[ResearchOutcome], None],
        step: Callable[[str], None],
    ):
        self.u, self.deps, self.question = u, deps, budget
        self.guard, self.report, self.step = guard, report, step
        self.scope = Scope.from_understanding(u)
        self.tools = ResearchTools(
            self.scope,
            question=u.question,
            search=deps.search,
            reranker=deps.reranker,
            db=deps.db,
            base=deps.base,
            budgets=[budget],  # Voyage tokens and the question's caps; the loop's own caps hold at each turn
            get_financials=deps.get_financials,
        )
        self.conversation = ToolConversation(_opening(u, self.scope))
        left = budget.remaining_seconds()
        self.budget = Budget(
            "research loop",
            max_usd=max(budget.max_usd - budget.spent_usd - AGENT_RESERVE_USD, 0.0),
            max_seconds=None if left is None else left - AGENT_RESERVE_SECONDS,
            clock=budget.clock,
        )
        self.turns = 0
        self.searches = 0
        self.restarted = False
        self.cap: str | None = None
        self.best_effort = False
        self.gaps: tuple[str, ...] = ()
        self.found: list[str] = []
        self.ending = ""  # the model's closing text on a text ending
        self.next: str = END
        self.wrote_up = False
        self.last: ToolTurn | None = None
        self.cache: dict[tuple[str, str], tuple[str, bool, Outcome]] = {}
        self.sent: set[tuple[str, str]] = set()  # results already in this conversation (reset on restart)
        self.repeats = 0
        self.log: list[str] = []  # each call and its result, for the best-effort step
        self.retries = 0  # evidence retries (≤ MAX_EVIDENCE_RETRIES)
        self.chunk_ids: set[str] = set()  # every chunk id the loop's searches returned (top 5 each)
        self.seen: set[str] | None = None  # `chunk_ids` when the latest retry was sent
        self.graded: dict[str, bool] = {}  # the grader's verdicts so far, by source id (never asked twice)
        self.verdicts: list[str] = []  # each evidence check, "verdict:reason"
        self.drops: tuple[Drop, ...] = ()  # passages the evidence check took out
        self.final_checked = False

    # ---- the graph

    def run(self) -> ResearchOutcome:
        g = StateGraph(LoopState)
        g.add_node("turn", self._turn)
        g.add_node("tools", self._tools)
        g.add_node("best_effort", self._best_effort)
        g.add_node("check", self._check)
        g.add_edge(START, "turn")
        g.add_conditional_edges("turn", self._route, ["tools", "turn", "check", "best_effort"])
        g.add_conditional_edges("tools", self._route, ["turn", "best_effort"])
        g.add_edge("best_effort", "check")
        g.add_conditional_edges("check", self._route, ["turn", "best_effort", END])
        app = g.compile(checkpointer=False)  # never the parent's: see the module docstring
        try:
            app.invoke({"nodes": 0}, config={"recursion_limit": LOOP_RECURSION_LIMIT})
        except GraphRecursionError:
            log.warning("research_recursion_limit", extra={"fields": {"limit": LOOP_RECURSION_LIMIT}})
            if not self.wrote_up:
                self.cap = self.cap or "steps"
                self._write_up()
            if not self.final_checked:
                self._evidence()
        return self.outcome()

    def _route(self, _: LoopState) -> str:
        return self.next

    def _stop(self, cap: str) -> None:
        self.cap, self.next = cap, "best_effort"
        self.report(self.outcome())

    def _time_left(self) -> bool:
        left = self.budget.remaining_seconds()
        return left is None or left >= LOOP_MIN_STEP_S

    def _turn(self, state: LoopState) -> LoopState:
        self.guard()
        if not self._time_left():
            self._stop("time")
            return {"nodes": state["nodes"] + 1}
        if self.conversation.size_chars() > MAX_LOOP_PROMPT_CHARS:
            self._stop("size")
            return {"nodes": state["nodes"] + 1}
        role = ROLES["research"]
        try:
            result = call_tools(
                role,
                prompt=load_prompt(PROMPTS / "research.md"),
                tools=TOOLS,
                conversation=self.conversation,
                providers=self.deps.providers,
                # the loop's first: its cap is never above the question's, so when both are blocked the
                # loop's stop is the one raised (a loop cap, not a question error)
                budgets=[self.budget, self.question],
            )
        except BudgetExceeded as exc:
            if exc.label != self.budget.label:  # the question's own cap stops the question
                raise
            self._stop("time" if exc.kind == "time" else "spend")
        except LLMStop:  # billing, auth, a cancel: the question stops
            raise
        except LLMError as exc:  # both models failed this turn
            if not self._time_left():  # it ran out of the loop's time: a time cap, not a model failure
                self._stop("time")
                return {"nodes": state["nodes"] + 1}
            fallback = role.fallback.provider if role.fallback else None
            bound = self.conversation.provider
            if not self.restarted and fallback and bound is not None and bound != fallback:
                log.warning(
                    "research_restart",
                    extra={"fields": {"from": bound, "to": fallback, "error": type(exc).__name__}},
                )
                self.restarted = True
                self.conversation = self.conversation.restart_on(fallback)
                self.sent = set()  # the new conversation holds no results yet
                self.next = "turn"
            else:
                log.warning("research_model_failed", extra={"fields": {"error": type(exc).__name__}})
                self._stop("model")
        else:
            self.turns += 1
            self.last = result.output
            if result.output.ended:
                self.ending = result.output.text[:500]
                self.next = "check"
            else:
                self.next = "tools"
        return {"nodes": state["nodes"] + 1}

    def _tools(self, state: LoopState) -> LoopState:
        assert self.last is not None
        results = []
        for i, c in enumerate(self.last.calls):
            self.guard()
            if i >= MAX_TURN_CALLS:
                result = self._refuse(c, f"at most {MAX_TURN_CALLS} calls a turn; this one wasn't run")
            elif not self._time_left():  # a call would run into the reserve
                result = self._refuse(c, "the research is out of time; this call wasn't run")
                self.cap = "time"
            else:
                result = self._call(c)
            results.append(result)
        self.conversation.add_results(results)
        if self.cap == "time" or not self._time_left():
            self._stop("time")
        elif self.turns >= MAX_LOOP_TURNS:
            self._stop("turns")
        else:
            self.next = "turn"
        return {"nodes": state["nodes"] + 1}

    # ---- one call

    def _refuse(self, c: ToolCall, why: str) -> ToolResult:
        """A call a cap won't run: answered, counted, traced and streamed like any other."""
        fields = c.input.model_dump(mode="json") if c.input is not None else {"error": c.error}
        with tracing.observe(f"tool-{c.name}", as_type="tool", input=fields) as obs:
            result = self.tools.refuse(c, why)
            obs.update(output={"outcome": "refused", "why": why})
        self._after(c, result, "refused")
        return result

    def _call(self, c: ToolCall) -> ToolResult:
        key = (c.name, c.input.model_dump_json()) if c.input is not None else None
        repeat = key is not None and key in self.cache
        fields = c.input.model_dump(mode="json") if c.input is not None else {"error": c.error}
        with tracing.observe(f"tool-{c.name}", as_type="tool", input=fields) as obs:
            if repeat:  # not run, not counted as a call; the full result only to a restarted conversation
                assert key is not None
                content, is_error, outcome = self.cache[key]
                result = ToolResult(c.id, REPEAT if key in self.sent else content, is_error)
                self.repeats += 1
            elif c.name == "search_filings" and c.valid and self.searches >= MAX_LOOP_SEARCHES:
                result = self.tools.refuse(c, f"at most {MAX_LOOP_SEARCHES} searches in all; not run")
                outcome = "refused"  # traced in this span
            else:
                result, outcome = self.tools.run_one(c)
                if c.name == "search_filings" and outcome in ("ok", "empty", "failed"):
                    self.searches += 1
                if key is not None and outcome != "failed":
                    self.cache[key] = (result.content, result.is_error, outcome)
            if key is not None:
                self.sent.add(key)
            obs.update(
                output={"outcome": outcome, "chars": len(result.content), "repeat": repeat},
                level="WARNING" if outcome == "failed" else None,
            )
        self._after(c, result, outcome, repeat=repeat)
        return result

    def _after(self, c: ToolCall, result: ToolResult, outcome: str, *, repeat: bool = False) -> None:
        line = f"{c.name} {_describe(c)} → {outcome}" + (" (repeat)" if repeat else "")
        self.log.append(line if repeat else f"{line}\n{result.content}")
        self.step(line)
        self.report(self.outcome())

    # ---- best effort

    def _best_effort(self, state: LoopState) -> LoopState:
        self._write_up()
        return {"nodes": state["nodes"] + 1}

    def _write_up(self) -> None:
        self.wrote_up = True
        self.guard()
        english = _language(self.u) == "en"
        cap = CAP_WORDS[self.cap or "steps"]
        user = "\n\n".join(
            [
                as_data("question", self.u.question),
                as_data("scope", _scope_text(self.u, self.scope)),
                f"The research stopped at its {cap}.",
                as_data("research_log", _fit_log(self.log) or "(no tool call was made)"),
                f"Write in {'English' if english else 'Korean'}.",
            ]
        )
        try:
            result = call(
                ROLES["best_effort"],
                prompt=load_prompt(PROMPTS / "best_effort.md"),
                user=user,
                schema=BestEffort,
                providers=self.deps.providers,
                budgets=[self.question],
            )
        except LLMStop:
            raise
        except LLMError as exc:  # the answer goes on with what was found; code names the gap
            log.warning("best_effort_failed", extra={"fields": {"error": type(exc).__name__}})
            self.gaps = (_code_gap(self.scope, english),)
            self.report(self.outcome())
            return
        self.best_effort = True
        self.found = [f[:200] for f in result.output.found]  # the trace only
        lines = (_gap_line(self.scope, m, english) for m in result.output.missing)
        self.gaps = tuple(dict.fromkeys(line for line in lines if line))[:MAX_GAPS]
        self.report(self.outcome())

    # ---- the evidence check

    def _check(self, state: LoopState) -> LoopState:
        self._evidence()
        return {"nodes": state["nodes"] + 1}

    def _evidence(self) -> None:
        """The evidence check on the loop's sub-question (`evidence.check`), then a retry or the end.
        After best-effort (a cap was hit) it runs once more, without a retry. A grade needs loop time
        like a turn: without it a live loop stops at its time cap (best-effort, then this check again),
        and a capped loop's check stays ungraded. The loop's own cap during the grade does the same."""
        self.guard()
        final = self.wrote_up
        self.final_checked = final
        self.chunk_ids |= self._ids()  # before the grades move anything
        floor = floor_for(self.u.question, "agent")
        figures = len(self.tools.figures)
        ruled = evidence.rules(self.tools.results, figures=figures, floor=floor, graded=self.graded)
        results = tuple(self.tools.results)
        out: evidence.Checked | None = None
        if ruled.candidates and not self._time_left():
            out = evidence.Checked("ungraded", ruled.reason, results)
            if not final:
                return self._capped("time", out)
        if out is None:
            try:
                out = evidence.check(
                    self.u.question,
                    _scope_text(self.u, self.scope),
                    results,
                    figures=figures,
                    floor=floor,
                    providers=self.deps.providers,
                    budgets=[self.budget, self.question],  # the loop's first, as for a turn
                    graded=self.graded,
                )
            except BudgetExceeded as exc:
                if exc.label != self.budget.label:
                    raise
                out = evidence.Checked("ungraded", ruled.reason, results)
                if not final:
                    return self._capped("time" if exc.kind == "time" else "spend", out)
        self._record(out)
        self.next = END
        if out.verdict == "fail":
            self._failed(final)
        self.report(self.outcome())

    def _record(self, out: evidence.Checked) -> None:
        self.tools.results[:] = out.results
        self.graded |= out.grades
        self.drops = tuple(dict.fromkeys((*self.drops, *out.drops)))
        self.verdicts.append(f"{out.verdict}:{out.reason}")
        log.info(
            "evidence_check",
            extra={"fields": {"verdict": self.verdicts[-1], "retries": self.retries, "final": self.wrote_up}},
        )

    def _capped(self, cap: str, out: evidence.Checked) -> None:
        """A loop cap reached at the grade: best-effort, then the check once more (ADR 0066's path)."""
        log.warning("evidence_grade_capped", extra={"fields": {"cap": cap}})
        self._record(out)
        self._stop(cap)

    def _failed(self, final: bool) -> None:
        """A failed check: retry through the loop's model (ADR 0061: within the loop's turns and
        searches), or report the sub-question missing."""
        why = (
            "capped"
            if final
            else "no_new_ids"
            if self.seen is not None and self.chunk_ids <= self.seen
            else "retries"
            if self.retries >= MAX_EVIDENCE_RETRIES
            else "turns"
            if self.turns >= MAX_LOOP_TURNS
            else "searches"
            if self.searches >= MAX_LOOP_SEARCHES
            else "time"
            if not self._time_left()
            else "size"
            if self.conversation.size_chars() > MAX_LOOP_PROMPT_CHARS
            else ""
        )
        if not why:
            self.seen = set(self.chunk_ids)
            self.retries += 1
            self.conversation.add_note(RETRY_NOTE)
            self.step(f"evidence check: retry {self.retries}")
            log.info("evidence_retry", extra={"fields": {"retry": self.retries}})
            self.next = "turn"
            return
        log.warning("evidence_missing", extra={"fields": {"why": why, "retries": self.retries}})
        if final:  # a capped loop: best-effort's lines (or code's, if it failed) name what's missing
            return
        line = _missing_gap(self.scope, _language(self.u) == "en")
        self.gaps = tuple(dict.fromkeys((*self.gaps, line)))[:MAX_GAPS]

    def _ids(self) -> set[str]:
        return {p.source_id for r in self.tools.results for p in (*r.passages, *r.dropped)}

    # ---- the outcome

    def outcome(self) -> ResearchOutcome:
        retrieval, financials = self.tools.collected()
        return ResearchOutcome(
            retrieval=retrieval,
            financials=financials,
            loops=1,
            tool_calls={name: replace(c) for name, c in self.tools.counts.items()},
            caps_hit=(self.cap,) if self.cap else (),
            best_effort=self.best_effort,
            gaps=self.gaps,
            evidence=tuple(self.verdicts),
            retries=self.retries,
            drops=self.drops,
        )


def _language(u: Understanding) -> str:
    return u.form.language if u.form else "ko"


def _scope_text(u: Understanding, scope: Scope) -> str:
    lines = [
        "companies: " + ", ".join(f"{c.name} ({c.stock_code})" for c in scope.companies),
        "search periods: " + (", ".join(scope.search_periods()) or "none: pass period null"),
        "financials periods: " + (", ".join(scope.asked) or "none"),
        "basis: " + (scope.basis or "not stated (연결 unless the question says otherwise)"),
    ]
    if scope.date_range:
        start, end = scope.date_range
        lines.append(f"events: filings dated {start.isoformat()} to {end.isoformat()}")
    if u.form and u.form.metric:
        lines.append(f"asked for: {u.form.metric}")
    return "\n".join(lines)


def _opening(u: Understanding, scope: Scope) -> str:
    """The loop's first message: all of it data (the question, code's scope, the suggested queries)."""
    parts = [as_data("question", u.question), as_data("scope", _scope_text(u, scope))]
    if u.queries:
        parts.append(as_data("suggested_queries", "\n".join(u.queries)))
    return "\n\n".join(parts)


def _describe(c: ToolCall) -> str:
    """A call in a few words, for the step stream and the log (no filing text; each model-written value
    cut short, since the tools check lengths only when they run)."""
    x: Any = c.input
    if x is None:
        return "(invalid input)"

    def short(values: Any) -> str:
        items = [values] if isinstance(values, str) else list(values)[:4]
        return ", ".join(str(v)[:MAX_DESCRIBE_CHARS] for v in items)

    if c.name == "search_filings":
        return f"{short(x.company)} {short(x.period or '-')}: {short(x.queries)}"
    if c.name == "get_financials":
        return f"{short(x.companies)} {short(x.periods)}: {short(x.accounts)}"
    if c.name == "calculate":
        return f"{x.op}({short(x.inputs)})"
    return ""


def _fit_log(entries: list[str]) -> str:
    """The research log within `MAX_LOG_CHARS`: every call's line kept, results trimmed first."""
    blocks = [(e.split("\n", 1)[0], e.split("\n", 1)[1] if "\n" in e else "") for e in entries]
    return fit(blocks, MAX_LOG_CHARS) if blocks else ""


def _gap_line(scope: Scope, part: MissingPart, english: bool) -> str | None:
    """A missing part as a gap line written by code (ADR 0064's rule, ADR 0066): the company only as the
    scope lists it, the period only from the scope and in house form, the model's item cut to a few words.
    A part naming a company outside the scope, or whose item holds markup or a digit (a link, an unchecked
    amount), is dropped."""
    item = " ".join(part.item.split())[:MAX_ITEM_CHARS]
    why = "markup" if MARKUP.search(part.item) else "digit" if DIGIT.search(item) else "" if item else "empty"
    try:
        company = scope.company(part.company).name
    except ValueError:
        why = why or "company outside the scope"
    if why:
        log.warning("best_effort_part_dropped", extra={"fields": {"why": why}})
        return None
    period = part.period.strip() if part.period else ""
    if period == EVENTS or period not in (*scope.search_periods(), *scope.asked):
        period = ""
    if period:
        period = _en_period(period) if english else _ko_period(period)
    return f"{company} {period}: {item}" if period else f"{company}: {item}"


def _target(scope: Scope, english: bool) -> str:
    names = ", ".join(c.name for c in scope.companies)
    show = _en_period if english else _ko_period
    periods = ", ".join(show(p) for p in (scope.periods or scope.asked))
    return " ".join(p for p in (names, periods) if p)


def _missing_gap(scope: Scope, english: bool) -> str:
    """The evidence check's line for a sub-question with no evidence after its retries (ADR 0064's
    rule: code names the companies and periods, never model text)."""
    line = (
        "No passage in the filings answers this"
        if english
        else "공시에서 질문에 답하는 근거를 찾지 못했습니다"
    )
    target = _target(scope, english)
    return f"{line}: {target}" if target else line


def _code_gap(scope: Scope, english: bool) -> str:
    names = ", ".join(c.name for c in scope.companies)
    show = _en_period if english else _ko_period
    periods = ", ".join(show(p) for p in (scope.periods or scope.asked))
    target = " ".join(p for p in (names, periods) if p)
    if english:
        line = "Research stopped at a limit before it could check everything"
    else:
        line = "조사가 한도에 걸려 끝까지 확인하지 못했습니다"
    return f"{line}: {target}" if target else line
