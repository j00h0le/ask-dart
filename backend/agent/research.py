"""The research step (tasks 6b.8 and 6b.11; SPEC §10.3 steps 2-3; ADR 0061 decision 4, ADR 0066, ADR
0070): agent mode's evidence step. The router picks a route, the planner writes one sub-question per
target, and each sub-question gets a research loop: the model calls the research tools until it stops or
a cap in code is hit; a cap leads to the best-effort step; what the tools returned feeds 6a's generate
and verify.

    from backend.agent.research import research
    deps = Deps(..., research=research)
    answer_question(question, deps=deps, mode="agent")   # the graph calls research(u, deps=, budget=, ...)

**Routes** (`route.py`, `plan.py`, ADR 0070):
- **Simple** (one company × period target): one loop on the whole scope and the standalone question, no
  planner call; the question's time cap narrows to `AGENT_SIMPLE_MAX_SECONDS` (the graph starts agent
  mode at the complex route's cap, ADR 0061 decision 4).
- **Complex** (two or more targets): one loop per target, each on its narrowed `Scope` (its tools refuse
  anything else) and the planner's sub-question, run in parallel: one `Send` per loop in a small fan-out
  graph (`_fan_out`, `max_concurrency` `MAX_LOOPS`). Before the loops, code makes one `get_financials`
  call for every company and asked period (`graph.fetch_figures`, as pipeline mode does); a loop's
  opening names the figures fetched for its company, and they count toward its evidence check. Each step
  line carries its target's label. Companies past the loop cap are named in a gap line.
- **One loop budget for all the loops** (spend and time: the question's left less the reserve), so
  parallel loops can't jointly reach into what best-effort, generate and verify need. A loop that raises
  (a question cap, a cancel) stops its siblings at their next check (`LoopsStopped`), and its own error is
  the one the question sees.
- **Merging** (`combine`): every loop's searches in loop order, each with its sub-question's label
  (`ResearchOutcome.labels`, which generate reads each passage under), at most `MAX_GENERATE_PASSAGES`
  passages (each loop's best in turn; the rest are drops at stage `evidence`), the figures from code and
  the loops once each, the counts summed, at most `MAX_COMBINED_GAPS` gap lines.
- **The Voyage cap** stops searches only (`Budget.check(voyage=True)`): a loop whose search meets it stops
  at cap "voyage" and goes to best-effort; the question still writes its answer.
- **Evidence per sub-question:** each loop's check judges its target's label and the visitor's question
  (code's words, not the planner's), so a target with nothing found gets its own missing line, capped or
  not (closing ADR 0067 decision 2's trade-off).
- **One best-effort write-up** for every loop a cap stopped, after the loops (`_write_up_all`), so the
  reserve pays for one write-up as ADR 0066 priced it, however many loops a shared cap stops at once.

**One loop per sub-question, an explicit `StateGraph`** (ADR 0014: no `create_agent`). The loop's graph:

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

Each stopped loop records one cap in `caps_hit`: "turns", "time", "spend", "size", "model", "voyage" or
"steps".
The cap and the gaps are reported as soon as they are set, so a question stopped later keeps them.

Sources (LangGraph 1.2.24, checked against the installed package): a graph invoked from inside a node,
https://docs.langchain.com/oss/python/langgraph/use-subgraphs; `compile(checkpointer=False)` uses no
checkpointer even when a parent lends one (`Pregel._resolve_checkpointer`); an explicit `recursion_limit`
in the child's config wins over the parent's (`_internal/_config.ensure_config` merges the passed config
over the ambient one); `GraphRecursionError`, https://docs.langchain.com/oss/python/langgraph/graph-api.
"""

from __future__ import annotations

import logging
import operator
import re
import threading
from collections.abc import Callable, Sequence
from dataclasses import fields, replace
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from backend import tracing
from backend.agent import evidence
from backend.agent.financials import Figure, FinancialsResult
from backend.agent.generate import MARKUP, Drop
from backend.agent.graph import fetch_figures
from backend.agent.plan import Planned, Sub, plan
from backend.agent.resolve import _en_period, _ko_period, english_name
from backend.agent.retrieve import Retrieval, SearchResult
from backend.agent.route import Route, route
from backend.agent.tools import (
    EVENTS,
    Outcome,
    ResearchOutcome,
    ResearchTools,
    Scope,
    ToolCounts,
    fit,
    toolset,
)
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
    AGENT_SIMPLE_MAX_SECONDS,
    MAX_EVIDENCE_RETRIES,
    MAX_LOOP_SEARCHES,
    MAX_LOOP_TURNS,
    MAX_LOOPS,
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
# the complex route's fan-out graph: one step runs every loop (`Send`), plus LangGraph's input step
FAN_RECURSION_LIMIT = 2 + RECURSION_MARGIN
# passages the complex route hands generate (3 a loop at 6 loops, 9 at 2), so generate's whole prompt
# stays under the 50,000 characters ADR 0066's spend reserve is priced for, with every figure, label and
# gap line of the worst case (a test builds it: 24 passages came to 52,758 characters)
MAX_GENERATE_PASSAGES = 18
# a loop's conversation, in characters: past it the loop goes to best-effort, so a turn's prompt stays under
# Haiku's long-prompt rate (100,000) and its reservation small (ADR 0066)
MAX_LOOP_PROMPT_CHARS = 60_000
MAX_LOG_CHARS = 40_000  # of the research log the best-effort step reads (within the spend reserve's 50,000)
MAX_GAPS = 5
MAX_COMBINED_GAPS = 2 * MAX_GAPS  # gap lines from every loop together (each loop keeps MAX_GAPS)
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
    "voyage": "search budget",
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
    """Agent mode's research step (`graph.Deps.research`): route, plan, then one loop per sub-question
    (task 6b.11; see the module docstring)."""
    r = route(u)
    english = _language(u) == "en"
    if r.kind == "simple":
        budget.limit_seconds(AGENT_SIMPLE_MAX_SECONDS)
    if r.kind == "complex":  # on the record before planning, so a question stopped there counts by route
        report(ResearchOutcome(Retrieval((), ()), None, loops=0, tool_calls={}, route="complex", planner=""))
    with tracing.observe("plan-research", as_type="chain", input={"route": r.kind}) as obs:
        planned = plan(u, r, providers=deps.providers, budgets=[budget])
        obs.update(output={"source": planned.source, "sub_questions": [s.label for s in planned.subs]})
    complex_ = r.kind == "complex"
    # figures for the companies the loops research: none for one past the loop cap, named as not searched
    searched = tuple(c for c in u.companies if c not in r.skipped)
    fetched = fetch_figures(replace(u, companies=searched), deps) if complex_ else None
    if complex_:
        step(f"route: complex · {len(planned.subs)} sub-questions ({planned.source})")
    left = budget.remaining_seconds()
    shared = Budget(  # every loop's, so parallel loops can't jointly reach into the reserve
        "research loop",
        max_usd=max(budget.max_usd - budget.spent_usd - AGENT_RESERVE_USD, 0.0),
        max_seconds=None if left is None else left - AGENT_RESERVE_SECONDS,
        clock=budget.clock,
    )
    latest: list[ResearchOutcome | None] = [None] * len(planned.subs)
    lock = threading.Lock()
    stop = threading.Event()  # a loop that raised: its siblings stop at their next check

    def loop_guard() -> None:
        if stop.is_set():
            raise LoopsStopped
        guard()

    def reporter(i: int) -> Callable[[ResearchOutcome], None]:
        def keep(out: ResearchOutcome) -> None:
            with lock:  # reported under the lock too, so a stale merge never lands after a newer one
                latest[i] = out
                report(combine(r, planned, list(latest), fetched, english))

        return keep

    loops = [
        Loop(
            u,
            sub=sub,
            deps=deps,
            budget=budget,
            loop_budget=shared,
            guard=loop_guard,
            report=reporter(i),
            step=(lambda line, label=sub.label: step(f"[{label}] {line}")) if complex_ else step,
            fetched=fetched,
            deferred=complex_,
        )
        for i, sub in enumerate(planned.subs)
    ]

    first: list[BaseException] = []  # the error the question sees: the first loop's, not a sibling's stop

    def run_one(i: int) -> None:
        try:
            _run_loop(loops[i])
        except BaseException as exc:
            with lock:
                if not first and not isinstance(exc, LoopsStopped):
                    first.append(exc)
            stop.set()
            raise

    if len(loops) == 1:
        run_one(0)
    else:
        try:
            _fan_out(run_one, len(loops))
        except BaseException:
            # LangGraph waits for every branch, then re-raises any one failure (a set's order): the first
            # loop's own error, never a sibling's `LoopsStopped`
            if first:
                raise first[0] from None
            raise
    outs = [loop.outcome() for loop in loops]
    capped = [loop for loop in loops if loop.deferred and loop.wrote_up]
    if not capped:
        return combine(r, planned, outs, fetched, english)
    report(combine(r, planned, outs, fetched, english))  # a stop during the write-up keeps the loops
    gaps, wrote = _write_up_all(u, capped, deps=deps, budget=budget, guard=guard, english=english)
    return combine(r, planned, outs, fetched, english, written=gaps, best_effort=wrote)


def _write_up_all(
    u: Understanding,
    capped: Sequence[Loop],
    *,
    deps: Any,
    budget: Budget,
    guard: Callable[[], None],
    english: bool,
) -> tuple[tuple[str, ...], bool]:
    """The complex route's best-effort step: one call over every capped loop's log (ADR 0070), so the
    reserve pays for one write-up as ADR 0066 priced it, however many loops a shared cap stopped at once.
    Gap lines are code's, checked against the whole question's scope; if the call fails, code names each
    capped loop's target."""
    guard()
    scope = Scope.from_understanding(u)
    share = MAX_LOG_CHARS // len(capped)
    logs = "\n\n".join(
        f"## {loop.label} (stopped at its {CAP_WORDS[loop.cap or 'steps']})\n"
        + (_fit_log(loop.log, share) or "(no tool call was made)")
        for loop in capped
    )
    user = "\n\n".join(
        [
            as_data("question", u.question),
            as_data("scope", _scope_text(u, scope)),
            "The research on the parts below stopped at a limit.",
            as_data("research_log", logs),
            f"Write in {'English' if english else 'Korean'}.",
        ]
    )
    with tracing.observe("best-effort", input={"loops": [loop.label for loop in capped]}) as obs:
        try:
            result = call(
                ROLES["best_effort"],
                prompt=load_prompt(PROMPTS / "best_effort.md"),
                user=user,
                schema=BestEffort,
                providers=deps.providers,
                budgets=[budget],
            )
        except LLMStop:
            raise
        except LLMError as exc:  # the answer goes on with what was found; code names each gap
            log.warning("best_effort_failed", extra={"fields": {"error": type(exc).__name__}})
            return tuple(_code_gap(loop.scope, english) for loop in capped), False
        lines = (_gap_line(scope, m, english) for m in result.output.missing)
        gaps = tuple(dict.fromkeys(line for line in lines if line))[:MAX_GAPS]
        obs.update(output={"found": [f[:200] for f in result.output.found], "gaps": list(gaps)})
    return gaps, True


class LoopsStopped(Exception):
    """A sibling loop raised (a question cap, a cancel): this loop stops; the sibling's error is the one
    the question sees."""


class FanState(TypedDict, total=False):
    i: int  # the loop a `Send` runs
    done: Annotated[int, operator.add]


def _fan_out(run_one: Callable[[int], None], n: int) -> None:
    """Run loops 0..n-1 in parallel, one `Send` each (LangGraph runs a step's sync tasks in a thread pool,
    `max_concurrency` at a time). No state but a counter: each loop's working objects stay on its `Loop`,
    so nothing is merged through channels and no filing text is ever in one."""

    def branch(state: FanState) -> FanState:
        run_one(state["i"])
        return {"done": 1}

    g = StateGraph(FanState)
    g.add_node("loop", branch)
    g.add_conditional_edges(START, lambda _: [Send("loop", {"i": i}) for i in range(n)], ["loop"])
    g.add_edge("loop", END)
    app = g.compile(checkpointer=False)
    app.invoke({"done": 0}, config={"recursion_limit": FAN_RECURSION_LIMIT, "max_concurrency": MAX_LOOPS})


def _run_loop(loop: Loop) -> ResearchOutcome:
    with tracing.observe("research-loop", as_type="agent", input={"question": loop.u.question}) as obs:
        out = loop.run()
        obs.update(
            output={
                "label": loop.label,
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


def combine(
    r: Route,
    planned: Planned,
    outs: Sequence[ResearchOutcome | None],
    fetched: FinancialsResult | None,
    english: bool,
    *,
    written: Sequence[str] = (),
    best_effort: bool = False,
) -> ResearchOutcome:
    """The loops' outcomes as one: on the simple route the one loop's, marked with its route; on the
    complex route every loop's searches with their labels, the figures fetched in code and by the loops
    (each once), the counts summed, and the companies past the loop cap named as not searched."""
    if r.kind == "simple":
        assert len(outs) == 1
        out = outs[0] or ResearchOutcome(Retrieval((), ()), None, loops=0, tool_calls={})
        return replace(out, route="simple", planner=planned.source)
    done = [(s, o) for s, o in zip(planned.subs, outs, strict=True) if o is not None]
    kept, trimmed = _trim([list(o.retrieval.results) for _, o in done])
    results = [x for group in kept for x in group]
    labels = [s.label for (s, _), group in zip(done, kept, strict=True) for _ in group]
    sources = [f for f in (fetched, *(o.financials for _, o in done)) if f is not None]
    figures = {(f.corp_code, f.period, f.account, f.basis, f.kind): f for x in sources for f in x.figures}
    found = {(k[0], k[1], k[2]) for k in figures}
    missing = dict.fromkeys(
        m for x in sources for m in x.missing if (m.corp_code, m.period, m.account) not in found
    )
    counts: dict[str, ToolCounts] = {}
    for _, o in done:
        for name, c in o.tool_calls.items():
            total = counts.setdefault(name, ToolCounts())
            for f in fields(ToolCounts):
                setattr(total, f.name, getattr(total, f.name) + getattr(c, f.name))
    skipped = "Not searched (search cap)" if english else "검색 상한으로 찾지 않음"
    names = [english_name(c) if english else c.name for c in r.skipped]
    # every "not searched" line, then each loop's lines in turn (each loop's first line before any
    # loop's second), then the write-up's, within the cap
    lines = [f"{skipped}: {n}" for n in names]
    per_loop = [o.gaps for _, o in done]
    lines += [g[k] for k in range(max((len(g) for g in per_loop), default=0)) for g in per_loop if k < len(g)]
    gaps = [*lines, *written]
    return ResearchOutcome(
        retrieval=Retrieval(tuple(results), ()),
        financials=FinancialsResult(tuple(figures.values()), tuple(missing)) if sources else None,
        loops=len(done),
        tool_calls=counts,
        caps_hit=tuple(c for _, o in done for c in o.caps_hit),
        best_effort=best_effort or any(o.best_effort for _, o in done),
        gaps=tuple(dict.fromkeys(gaps))[: max(MAX_COMBINED_GAPS, len(names) + len(done))],
        evidence=tuple(e for _, o in done for e in o.evidence),
        retries=sum(o.retries for _, o in done),
        drops=tuple(dict.fromkeys([*(d for _, o in done for d in o.drops), *trimmed])),
        route="complex",
        planner=planned.source,
        labels=tuple(labels),
        report_facts=tuple({f.source_id: f for _, o in done for f in o.report_facts}.values()),
    )


def _trim(groups: list[list[SearchResult]]) -> tuple[list[list[SearchResult]], list[Drop]]:
    """The complex route's passages within `MAX_GENERATE_PASSAGES` (generate's prompt stays inside the
    size ADR 0066's reserve was priced for): each loop's best-scored passages in turn, round-robin, a
    passage two loops found counted once. Each passage left out is a drop at stage `evidence`."""
    ranked = [
        sorted(
            {p.source_id: p for x in g for p in x.passages}.values(),
            key=lambda p: -(p.rerank_score if p.rerank_score is not None else -1.0),
        )
        for g in groups
    ]
    keep: set[str] = set()
    for depth in range(max((len(r) for r in ranked), default=0)):
        for r in ranked:
            if depth < len(r) and len(keep) < MAX_GENERATE_PASSAGES:
                keep.add(r[depth].source_id)
    seen: set[str] = set()
    trimmed: list[Drop] = []
    kept: list[list[SearchResult]] = []
    for g in groups:
        out = []
        for x in g:
            passages = []
            for p in x.passages:
                if p.source_id in keep:
                    passages.append(p)
                elif p.source_id not in seen:
                    detail = f"evidence size cap ({MAX_GENERATE_PASSAGES} passages)"
                    trimmed.append(Drop(p.source_id, "trimmed", detail, stage="evidence", target="passage"))
                seen.add(p.source_id)
            out.append(replace(x, passages=tuple(passages)))
        kept.append(out)
    return kept, trimmed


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
        sub: Sub | None = None,
        loop_budget: Budget | None = None,
        fetched: FinancialsResult | None = None,
        deferred: bool = False,
    ):
        # a planner's sub-question narrows the loop: its scope, question and queries (task 6b.11)
        original = u.question
        if sub is not None:
            u = replace(u, question=sub.question, queries=sub.queries)
        # the complex route: the evidence check judges code's words (the target's label and the visitor's
        # question), never the planner's, so a drifted sub-question can't pass the wrong item; and the
        # best-effort write-up is left to one call for every capped loop (`_write_up_all`)
        self.check_question = f"{sub.label}: {original}" if deferred and sub is not None else u.question
        self.deferred = deferred
        self.u, self.deps, self.question = u, deps, budget
        self.guard, self.report, self.step = guard, report, step
        self.scope = sub.scope if sub is not None else Scope.from_understanding(u)
        self.label = sub.label if sub is not None else ""
        corps, asked = {c.corp_code for c in self.scope.companies}, set(self.scope.asked)
        # figures code fetched for the whole question before the loops: this loop's companies and asked
        # periods only, so another target's figure never passes this loop's evidence check
        self.fetched = tuple(
            f for f in (fetched.figures if fetched else ()) if f.corp_code in corps and f.period in asked
        )
        self.tools = ResearchTools(
            self.scope,
            question=u.question,
            search=deps.search,
            reranker=deps.reranker,
            db=deps.db,
            base=deps.base,
            budgets=[budget],  # Voyage tokens and the question's caps; the loop's own caps hold at each turn
            get_financials=deps.get_financials,
            get_report_facts=deps.get_report_facts,
            browse=deps.browse,
            table_render=deps.table_render,
        )
        self.conversation = ToolConversation(_opening(u, self.scope, self.fetched))
        left = budget.remaining_seconds()
        self.budget = loop_budget or Budget(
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
                tools=toolset(self.deps.table_render),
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
        if self.cap == "voyage":
            self._stop("voyage")
        elif self.cap == "time" or not self._time_left():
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
                try:
                    result, outcome = self.tools.run_one(c)
                except BudgetExceeded as exc:
                    # the question's Voyage tokens are used up: no search can run anywhere, so this loop
                    # stops at a cap of its own and the question goes on to a partial answer (ADR 0070)
                    if exc.kind != "voyage":
                        raise
                    result = self.tools.refuse(c, "the question's search budget is used up; not run")
                    outcome, self.cap = "refused", "voyage"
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
        if self.deferred:  # the complex route: one write-up after the loops (`_write_up_all`)
            self.report(self.outcome())
            return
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
        figures = len(self.tools.figures) + len(self.fetched) + len(self.tools.unique_report_facts())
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
                    self.check_question,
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
        # a capped loop on the simple route: best-effort's lines (or code's, if it failed) name what's
        # missing (ADR 0067). On the complex route the write-up comes after every loop and reads them all,
        # so a target with no evidence is named here, by code (ADR 0070)
        if final and not self.deferred:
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
            report_facts=self.tools.unique_report_facts(),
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


def _opening(u: Understanding, scope: Scope, fetched: Sequence[Figure] = ()) -> str:
    """The loop's first message: all of it data (the question, code's scope, the suggested queries), and
    on the complex route the figures code already fetched for this loop's companies."""
    parts = [as_data("question", u.question), as_data("scope", _scope_text(u, scope))]
    if u.queries:
        parts.append(as_data("suggested_queries", "\n".join(u.queries)))
    if fetched:
        lines = dict.fromkeys(f"{f.account_name} {f.period}" for f in fetched)
        parts.append(
            "Figures code already fetched for the answer step, which reads them (don't fetch them again; "
            "they aren't among your tools' results, so calculate can't use them):\n"
            + as_data("fetched_figures", "\n".join(lines))
        )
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
    if c.name == "list_filings":
        return short(x.company)
    if c.name == "list_sections":
        return short(x.filing)
    if c.name == "read_section":
        return f"{short(x.filing)}: {' › '.join(str(t)[:MAX_DESCRIBE_CHARS] for t in x.section[:4])}"
    return ""


def _fit_log(entries: list[str], cap: int = MAX_LOG_CHARS) -> str:
    """The research log within `cap` characters: every call's line kept, results trimmed first."""
    blocks = [(e.split("\n", 1)[0], e.split("\n", 1)[1] if "\n" in e else "") for e in entries]
    return fit(blocks, cap) if blocks else ""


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
    target = _target(scope, english)
    if english:
        line = "Research stopped at a limit before it could check everything"
    else:
        line = "조사가 한도에 걸려 끝까지 확인하지 못했습니다"
    return f"{line}: {target}" if target else line
