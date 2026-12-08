"""The 6a pipeline as a LangGraph `StateGraph` (task 6a.8, ADR 0014, 0035): understand → search (+
financials) → generate → verify; agent mode (task 6b.7) runs `research` in place of `search`.

    from backend.agent.graph import Deps, answer_question
    result = answer_question(question, turns, deps=Deps(...), on_step=print)
    result.outcome     # answer | partial | refuse | clarify | error
    result.text        # what the visitor sees (markdown)
    answer_question(question, deps=Deps(..., research=...), mode="agent")

**Modes** (ADR 0060 decision 4: pipeline mode on the same commit is the agent's baseline, and stays in
the code for step 7's and step 9's runs). Both share understand, generate, verify, the caps and the
conversation; only the evidence step differs. Pipeline mode searches each company × period once
(`search`). Agent mode calls `deps.research(understanding, deps=, budget=, guard=)`, the research loop
(task 6b.8), which returns a `tools.ResearchOutcome`: its searches and figures feed generate exactly as
the search node's do, and its counts (loops, tool calls, caps hit, best effort) ride on the result. Each
mode searches with its own cutoffs (`rerank.MODE_CUTOFFS`). Agent mode with no research step is refused
before anything runs.

The graph is explicit, per ADR 0014 (no `create_agent`, no Deep Agents): `understand` decides in code
whether to go on; on anything but "proceed" the graph ends and the result carries the refusal or the
ask-back with its options. `search` runs one search per company × period (`retrieve`) and, for a figure
question whose metric is in the catalog, one `get_financials` call (`fetch_figures`, which agent mode's
complex route also makes before its loops); with `deps.get_facts` set, a figure
question also reads notes facts per company × asked period (task 6a.15, ADR 0037 stage A). A failed
financials or facts call is logged and the text answer goes on without it. `generate` drafts and
assembles the answer (`generate`); `verify` checks its claims and numbers and decides the outcome
(`verify`, ADR 0051). Every drop (the reranker's cutoff, generate's, verify's) is kept on the state
and the result, with its stage and reason.

Conversations (task 6a.10, ADR 0045): with a `thread_id`, the thread's earlier turns come from the
checkpointer in `deps.memory` and `understand` makes a follow-up standalone from them; `remember`
adds the question and the reply to the thread (the latest `MAX_TURNS`). An ask-back pauses the
thread at `ask` with an `interrupt`; the visitor's next message in that thread resumes it there, and
`ask` hands the message back to `understand` as a reply to the ask-back:

    r = answer_question("LG 매출 알려줘", deps=deps, thread_id=t)   # clarify, options LG에너지솔루션, LG화학
    r = answer_question("화학 쪽", deps=deps, thread_id=t)          # resumes: LG화학's revenue

A checkpoint holds only `question`, `turns` and the pending `ask`. A turn's working objects
(understanding, passages, evidence, answer) sit in `UntrackedValue` channels, which LangGraph never
checkpoints: they hold plain classes (the evidence's registry and ledger) and filing text, and they are
needed only within the turn. Nothing reads them after a resume: `ask` reads only checkpointed fields.
Each turn runs on an in-memory copy of its thread, saved to `deps.memory` once the turn has ended or
paused (task L.15). LangGraph also saves a run that fails, so this is what leaves the thread as it was,
a waiting ask-back included, when a turn fails, passes a cap or is stopped, even if its worker finishes
later. The store is shared with v2, so v1's threads are kept under `v1:<thread_id>`. Two turns at once on
one thread lose one of them (callers run a thread's turns in turn). Without a `thread_id` a question
stands alone.

Caps live in code (SPEC §10.3, ADR 0044, 0046):
- **Spend and time:** each question gets its own `Budget` (its mode's caps, `MODE_CAPS`: pipeline
  `QUESTION_MAX_USD` and 60 s, agent `AGENT_MAX_USD` and the complex route's 180 s, which the router
  narrows to the simple route's 150 s, ADR 0061, task 6b.11); every model call
  checks it and every node checks it on entry, so a question past either cap stops as `spend_cap` /
  `time_cap`. A billing or auth stop ends it as `provider_stop` (the eval stops its run on it).
- **The hard stop:** a model call's timeout is per HTTP phase, not a total (ADR 0046), so the graph
  runs in a worker thread and the caller stops waiting at the time cap. The worker is told to stop
  (a cancel flag every node checks, and the budget refuses further calls); whatever it is doing
  finishes in the background and its result is discarded.
- **Steps:** `recursion_limit` on every run. Agent mode's loop is its own graph with its own limit,
  derived from its caps (`research.LOOP_RECURSION_LIMIT`), so this graph's node count is unchanged.
- **Research steps:** each tool call reaches `on_step` as a "tool" step, through LangGraph's custom
  stream (`get_stream_writer`, https://docs.langchain.com/oss/python/langgraph/streaming).

Errors are results, never raised to the caller, and their text names no internals: the detail goes to
the log only.

Sources (LangGraph 1.2.24, checked against the installed package): `StateGraph`, `add_node`,
`add_edge`, `add_conditional_edges`, `compile`, `stream(..., stream_mode="updates")` and the
`recursion_limit` config key, https://docs.langchain.com/oss/python/langgraph/graph-api and
https://docs.langchain.com/oss/python/langgraph/streaming (`"tasks"`: each node's start and end);
checkpointer, `thread_id` and `get_state`,
https://docs.langchain.com/oss/python/langgraph/persistence; `interrupt` and `Command(resume=...)` (a
resumed node runs again from its start, so `ask` does nothing before its `interrupt`),
https://docs.langchain.com/oss/python/langgraph/interrupts; `durability`,
https://docs.langchain.com/oss/python/langgraph/durable-execution; `UntrackedValue` ("never
checkpointed"), https://reference.langchain.com/python/langgraph/channels/
"""

from __future__ import annotations

import contextvars
import logging
import re
import threading
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal, TypedDict

from langgraph.channels import UntrackedValue
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from backend import tracing
from backend.agent import sections
from backend.agent.facts import FactsResult
from backend.agent.financials import ACCOUNTS, FinancialsResult, resolve_account
from backend.agent.financials import get_financials as real_get_financials
from backend.agent.generate import REFUSE, Answer, Drop, Evidence, gather, generate
from backend.agent.report_facts import ReportFact
from backend.agent.report_facts import fetch as real_get_report_facts
from backend.agent.resolve import Coverage, find_companies
from backend.agent.retrieve import MAX_SEARCHES, Retrieval, SearchResult, retrieve
from backend.agent.tools import TABLE_RENDER, ResearchOutcome, TableRender
from backend.agent.understand import MAX_TURNS, Turn, Understanding, understand
from backend.agent.verify import verify
from backend.llm.call import MAX_LOG_DETAIL, Budget, BudgetExceeded, LLMError, LLMStop, Provider
from backend.llm.settings import (
    AGENT_COMPLEX_MAX_SECONDS,
    AGENT_MAX_USD,
    QUESTION_MAX_SECONDS,
    QUESTION_MAX_USD,
    QUESTION_MAX_VOYAGE_TOKENS,
)
from backend.memory.checkpointer import copy_latest, new_checkpointer
from backend.search.keyword import SearchFilters
from backend.search.multi_query import Search
from backend.search.rerank import Reranker

log = logging.getLogger("graph")

# 5 nodes a turn in 6a, 7 with one ask-back reply; a backstop for 6b's loops (SPEC §10.3)
RECURSION_LIMIT = 10
HARD_STOP_SLICE_S = 0.5  # how often the caller re-reads the question's time cap while it waits
FIGURE_MEASURES = ("flow", "balance", "cash_or_equity")
# metrics that are ratios of catalog accounts: the figures the answer's calculation needs
RATIO_ACCOUNTS: dict[str, tuple[str, ...]] = {
    "영업이익률": ("operating_income", "revenue"),
    "순이익률": ("net_income", "revenue"),
    "당기순이익률": ("net_income", "revenue"),
    "매출총이익률": ("gross_profit", "revenue"),
    "부채비율": ("total_liabilities", "total_equity"),
    "유동비율": ("current_assets", "current_liabilities"),
    "roe": ("net_income_owners", "equity_owners"),
    "자기자본이익률": ("net_income_owners", "equity_owners"),
    "roa": ("net_income", "total_assets"),
    "총자산이익률": ("net_income", "total_assets"),
}

Outcome = Literal["answer", "partial", "refuse", "clarify", "error"]
Mode = Literal["pipeline", "agent"]
MODES: tuple[str, ...] = ("pipeline", "agent")
# a question's (spend, time) caps per mode (agent mode: ADR 0061 decision 4, the complex route's time; the
# router narrows a simple question to `AGENT_SIMPLE_MAX_SECONDS`, task 6b.11)
MODE_CAPS: dict[str, tuple[float, float]] = {
    "pipeline": (QUESTION_MAX_USD, QUESTION_MAX_SECONDS),
    "agent": (AGENT_MAX_USD, AGENT_COMPLEX_MAX_SECONDS),
}
MESSAGES = {
    "time_cap": ("답변 시간 한도({seconds}초)를 넘어 중단했습니다. 질문을 나눠서 다시 물어봐 주세요.",
                 "Stopped at the {seconds}-second limit. Please try a narrower question."),
    "spend_cap": ("질문당 비용 한도에 도달해 중단했습니다.", "Stopped at the per-question cost limit."),
    "internal_error": ("답변을 만드는 중 문제가 생겼습니다. 잠시 후 다시 시도해 주세요.",
                       "Something went wrong on our side. Please try again shortly."),
    "model_error": ("답변을 만드는 중 오류가 났습니다. 잠시 후 다시 시도해 주세요.",
                    "Something went wrong while answering. Please try again shortly."),
}  # fmt: skip
PROVIDER_STOP = "provider_stop"  # billing or auth: no later question can succeed (the eval stops on it)
MESSAGES[PROVIDER_STOP] = MESSAGES["model_error"]
RESUMED = "resumed with the visitor's reply"  # the `ask` node's step
STOPPED = "stopped"  # by the caller: the API's client left
MESSAGES[STOPPED] = ("중단했습니다.", "Stopped.")


class Cancelled(Exception):
    """The caller stopped waiting (the time cap, or its `stop`); the worker stops at the next node."""


@dataclass
class Deps:
    """What the graph's nodes use, injected so tests run without a database or network."""

    coverage: Coverage
    providers: Mapping[str, Provider]
    search: Search
    reranker: Reranker
    db: Any  # lends connections to get_financials and facts: `store.open_pool()` or `store.OneConnection`
    base: SearchFilters | None = None  # narrows every search (the eval's corpus snapshot)
    get_financials: Callable[..., FinancialsResult] = real_get_financials
    memory: BaseCheckpointSaver | None = None  # conversation threads (`open_checkpointer()`); None: none kept
    on_search: Callable[[SearchResult], None] | None = (
        None  # told of each of pipeline mode's searches once done
    )
    # notes facts (task 6a.15, ADR 0037 stage A): `backend.agent.facts.get_facts`; None: not used. Stage B
    # wasn't taken (task 6a.21), so only `evals.answer --facts` sets it, to reproduce stage A
    get_facts: Callable[..., FactsResult] | None = None
    # agent mode's `get_report_facts` tool (task 6b.10e): `backend.agent.report_facts.fetch`
    get_report_facts: Callable[..., list[ReportFact]] = real_get_report_facts
    # agent mode's browsing reads (task 6b.12): `backend.agent.sections`; the oracle run limits them
    browse: Any = sections
    # agent mode's `get_table` render (task 6b.13): plain, labelled, or off (no `get_table`)
    table_render: TableRender = TABLE_RENDER
    # agent mode's evidence step (`backend.agent.research.research`, task 6b.8): (understanding, *, deps,
    # budget, guard, report, step) → `tools.ResearchOutcome`; it calls `report(outcome so far)` and
    # `step(summary)` after each tool call, so a cap or failure mid-research still records its counts and
    # each call streams as a step; None: agent mode is refused
    research: Callable[..., ResearchOutcome] | None = None


class Ask(TypedDict):
    """A pending ask-back: what the visitor was shown and the choices offered."""

    text: str
    options: list[str]


def _untracked(typ: type) -> UntrackedValue:
    return UntrackedValue(typ)


class State(TypedDict, total=False):
    # checkpointed: the conversation
    question: str
    turns: list[Turn]
    ask: Ask | None
    # never checkpointed: one turn's working objects
    understanding: Annotated[Understanding, _untracked(Understanding)]
    retrieval: Annotated[Retrieval, _untracked(Retrieval)]
    financials: Annotated[FinancialsResult | None, _untracked(object)]
    facts: Annotated[FactsResult | None, _untracked(object)]
    research: Annotated[ResearchOutcome, _untracked(ResearchOutcome)]
    evidence: Annotated[Evidence, _untracked(Evidence)]
    answer: Annotated[Answer, _untracked(Answer)]
    drafted: Annotated[Answer, _untracked(Answer)]  # generate's answer, before verify (for the judge)
    drops: Annotated[list[Drop], _untracked(list)]  # every drop with its stage (ADR 0051)


@dataclass(frozen=True)
class Result:
    outcome: Outcome
    text: str  # markdown for the visitor
    reason: str = ""  # a code: the understand node's, or time_cap / spend_cap / model_error
    options: tuple[str, ...] = ()  # ask-back choices
    answer: Answer | None = None
    drafted: Answer | None = None  # before verify: what the judge check scores (task 6a.12)
    evidence: Evidence | None = None  # what generate read, so each citation's text can be shown
    retrieval: Retrieval | None = None  # the searches (reranker fallbacks and cutoffs, for the eval)
    facts: FactsResult | None = None  # notes facts read, when `deps.get_facts` is set
    understanding: Understanding | None = None
    drops: tuple[Drop, ...] = ()
    steps: tuple[str, ...] = ()
    spend: dict[str, Any] = field(default_factory=dict)
    seconds: float = 0.0
    mode: Mode = "pipeline"
    research: ResearchOutcome | None = None  # agent mode: loops, tool calls, caps hit, best effort


def financial_accounts(metric: str | None) -> tuple[str, ...]:
    """Catalog accounts a metric needs: a ratio's parts, or the account itself; none for a metric the
    catalog doesn't hold (its figure comes from the passages, not a 'not found' gap)."""
    if not metric:
        return ()
    key = re.sub(r"\s", "", metric).casefold()
    if key in RATIO_ACCOUNTS:
        return RATIO_ACCOUNTS[key]
    account = resolve_account(metric)
    return (account.key,) if account.key in ACCOUNTS else ()


def fetch_figures(u: Understanding, deps: Deps) -> FinancialsResult | None:
    """One `get_financials` call for a figure question whose metric is in the catalog: every company and
    asked period at once (pipeline mode's search step, and agent mode's complex route before its loops,
    task 6b.11). A failed call is logged and the text answer goes on without it."""
    form = u.form
    accounts = financial_accounts(form.metric if form else None)
    periods = u.periods.asked or u.periods.periods
    if not (form and form.measure in FIGURE_MEASURES and not form.event and accounts and periods):
        return None
    try:
        with deps.db.connection() as conn:
            return deps.get_financials(
                conn, [c.corp_code for c in u.companies], list(periods), list(accounts), u.basis
            )
    except Exception as exc:  # the text answer goes on; the log keeps why
        log.warning("financials_failed", extra={"fields": {"error": f"{type(exc).__name__}: {exc}"}})
        return None


def _without(text: str, names: Sequence[str]) -> str:
    for name in names:
        text = text.replace(name, " ")
    return text


def _language(u: Understanding | None) -> str:
    return u.form.language if u and u.form else "ko"


def _gaps(u: Understanding, english: bool) -> list[str]:
    gaps = [
        f"{'Not among the covered companies' if english else '수록 대상이 아닌 회사'}: {n}"
        for n in u.not_covered
    ]
    gaps += [
        f"{'Period not in the filings' if english else '수록되지 않은 기간'}: {p}" for p in u.periods.missing
    ]
    return gaps


def _notes(u: Understanding, financials: FinancialsResult | None, english: bool) -> list[str]:
    notes = [n.text(english) for n in u.periods.notes]
    if financials and financials.figures and u.basis:
        word = {"연결": "consolidated", "별도": "separate"}[u.basis]
        notes.append(f"Financial figures are {word}." if english else f"재무 수치는 {u.basis} 기준입니다.")
    return notes


def _ignore(_: Any) -> None:
    pass


def build_graph(
    deps: Deps,
    budget: Budget,
    cancel: threading.Event,
    checkpointer: BaseCheckpointSaver | None = None,
    mode: Mode = "pipeline",
    on_research: Callable[[ResearchOutcome], None] | None = None,
):
    """The compiled graph for one question (its budget and cancel flag are bound in); threads are
    kept in `checkpointer`. `mode` picks the evidence step: `search` or `research`. `on_research`
    gets each partial outcome the research step reports, so a cap mid-research keeps its counts."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
    if mode == "agent" and deps.research is None:
        raise ValueError("agent mode needs deps.research, the research loop (task 6b.8)")
    evidence_node = "research" if mode == "agent" else "search"

    def guard() -> None:
        if cancel.is_set():
            raise Cancelled
        budget.check()

    def understand_node(state: State) -> State:
        guard()
        with tracing.observe("understand-question", input={"question": state["question"]}) as obs:
            u = understand(
                state["question"],
                state.get("turns", []),
                coverage=deps.coverage,
                providers=deps.providers,
                budgets=[budget],
            )
            obs.update(output=_understood(u))
        ask = Ask(text=_ask_text(u), options=list(u.options)) if u.decision == "ask_back" else None
        return {"understanding": u, "ask": ask}

    def route(state: State) -> str:
        decision = state["understanding"].decision
        return {"proceed": evidence_node, "ask_back": "ask"}.get(decision, "remember")

    def ask_node(state: State) -> State:
        # Runs again from here on a resume, so nothing before `interrupt` may have an effect.
        ask = state["ask"]
        assert ask is not None
        with tracing.observe("ask-back", input=dict(ask)) as obs:
            reply = interrupt(ask)  # pauses here; on a resume it returns the visitor's reply
            obs.update(output={"reply": str(reply)})
        guard()
        turns = [*state.get("turns", []), Turn("user", state["question"]), Turn("assistant", ask["text"])]
        return {"turns": turns[-MAX_TURNS:], "question": str(reply), "ask": None}

    def remember_node(state: State) -> State:
        guard()  # a run the caller stopped waiting for leaves the thread as it was
        reply = _reply_text(state)
        turns = [*state.get("turns", []), Turn("user", state["question"]), Turn("assistant", reply)]
        return {"turns": turns[-MAX_TURNS:]}

    def search_node(state: State) -> State:
        guard()
        u = state["understanding"]
        with tracing.observe(
            "search-filings", as_type="retriever", input={"queries": list(u.queries)}
        ) as obs:
            retrieval = retrieve(
                u,
                search=deps.search,
                reranker=deps.reranker,
                base=deps.base,
                budgets=[budget],
                on_search=deps.on_search,
            )
            guard()
            financials, facts = fetch_figures(u, deps), _facts(u)
            obs.update(output=_searched(retrieval, financials, facts))
        return {"retrieval": retrieval, "financials": financials, "facts": facts}

    def research_node(state: State) -> State:
        guard()
        assert deps.research is not None, "answer_question refuses agent mode without a research step"
        u = state["understanding"]
        writer = get_stream_writer()  # each tool call streams as a "tool" step (stream mode "custom")

        def step(summary: str) -> None:
            writer({"tool": summary})

        with tracing.observe("research", as_type="chain", input={"queries": list(u.queries)}) as obs:
            out = deps.research(
                u, deps=deps, budget=budget, guard=guard, report=on_research or _ignore, step=step
            )
            guard()
            obs.update(output=_researched(out))
        return {"research": out, "retrieval": out.retrieval, "financials": out.financials}

    def _facts(u: Understanding) -> FactsResult | None:
        """Notes facts for a figure question: one call per company × asked period (the search cap),
        found by the question, its report-term queries and the metric; a failed call is logged."""
        form = u.form
        periods = u.periods.asked or u.periods.periods
        if deps.get_facts is None or not (form and form.measure in FIGURE_MEASURES and not form.event):
            return None
        # company names left out: breakdown labels name companies (특수관계자), so a name would rank
        # every fact about that company above the ones the question asks for
        texts = (u.question, *u.queries, form.metric or "")
        written = {m.text for t in texts for m in find_companies(t)}  # nicknames too (삼전, LG엔솔)
        names = sorted({c.name for c in u.companies} | written, key=len, reverse=True)
        queries = [q for q in (_without(t, names) for t in texts) if q.strip()]
        rcept_nos = deps.base.rcept_nos if deps.base else ()
        found, missing = [], []
        pairs = [(c.corp_code, p) for c in u.companies for p in periods]
        if len(pairs) > MAX_SEARCHES:
            log.warning("facts_capped", extra={"fields": {"skipped": pairs[MAX_SEARCHES:]}})
        for corp, period in pairs[:MAX_SEARCHES]:
            try:
                with deps.db.connection() as conn:
                    out = deps.get_facts(conn, corp, period, queries, u.basis, rcept_nos=rcept_nos)
            except Exception as exc:  # the answer goes on without them; the log keeps why
                log.warning("facts_failed", extra={"fields": {"error": f"{type(exc).__name__}: {exc}"}})
                continue
            found += out.facts
            missing += out.missing
        return FactsResult(tuple(found), tuple(missing))

    def generate_node(state: State) -> State:
        guard()
        u = state["understanding"]
        english = _language(u) == "en"
        financials = state.get("financials")
        names = {c.corp_code: c.name for c in u.companies}
        research = state.get("research")
        evidence = gather(
            state.get("retrieval"),
            financials,
            names,
            english=english,
            gaps=[*_gaps(u, english), *(research.gaps if research else ())],
            facts=state.get("facts"),
            labels=research.labels if research else (),
            report_facts=research.report_facts if research else (),
        )
        with tracing.observe("generate-answer") as obs:
            answer = generate(
                u, evidence, providers=deps.providers, budgets=[budget], notes=_notes(u, financials, english)
            )
            obs.update(output=_answered(answer))
        return {"answer": answer, "evidence": evidence}

    def verify_node(state: State) -> State:
        guard()
        with tracing.observe("verify-answer") as obs:
            checked = verify(
                state["answer"],
                state["evidence"],
                state["understanding"],
                providers=deps.providers,
                budgets=[budget],
            )
            obs.update(output=_answered(checked))
        return {
            "answer": checked,
            "drafted": state["answer"],
            "drops": [
                *_cutoff_drops(state.get("retrieval")),
                *(research.drops if (research := state.get("research")) else ()),
                *checked.drops,
            ],
        }

    g = StateGraph(State)
    g.add_node("understand", understand_node)
    if mode == "agent":
        g.add_node("research", research_node)
    else:
        g.add_node("search", search_node)
    g.add_node("generate", generate_node)
    g.add_node("verify", verify_node)
    g.add_node("ask", ask_node)
    g.add_node("remember", remember_node)
    g.add_edge(START, "understand")
    g.add_conditional_edges("understand", route, [evidence_node, "ask", "remember"])
    g.add_edge("ask", "understand")
    g.add_edge(evidence_node, "generate")
    g.add_edge("generate", "verify")
    g.add_edge("verify", "remember")
    g.add_edge("remember", END)
    return g.compile(checkpointer=checkpointer)


def _ask_text(u: Understanding) -> str:
    """The ask-back as the visitor sees it: why, then the choices (the thread keeps it, so a reply
    like "화학 쪽" finds LG화학 written in its history)."""
    options = "\n".join(f"- {o}" for o in u.options)
    return "\n".join(p for p in (u.detail, options) if p)


def _reply_text(state: State) -> str:
    """What the thread remembers of a reply: the answer's text without its sources, or the refusal."""
    answer = state.get("answer")
    if answer is not None:
        return answer.text or REFUSE[answer.language]
    return state["understanding"].detail


def _cutoff_drops(retrieval: Retrieval | None) -> list[Drop]:
    return [
        Drop(p.source_id, "cutoff", f"rerank score {p.rerank_score}", stage="cutoff", target="passage")
        for r in (retrieval.results if retrieval else ())
        for p in r.dropped
    ]


def _understood(u: Understanding) -> dict[str, Any]:
    """The understand node in a trace: the query form and what code resolved from it."""
    return {
        "form": u.form.model_dump(mode="json") if u.form else None,
        "companies": [c.name for c in u.companies],
        "not_covered": list(u.not_covered),
        "periods": list(u.periods.periods),
        "missing_periods": list(u.periods.missing),
        "basis": u.basis,
        "queries": list(u.queries),
        "decision": u.decision,
        "reason": u.reason,
    }


def _searched(
    retrieval: Retrieval, financials: FinancialsResult | None, facts: FactsResult | None
) -> dict[str, Any]:
    """The search node in a trace: each search's passages by source id and rerank score (their text is
    in the generate call's input)."""
    return {
        "searches": [
            {
                "target": f"{r.target.company.name} {r.target.period or r.target.date_range}"
                if r.target
                else None,
                "passages": [[p.source_id, p.rerank_score] for p in r.passages],
                "dropped": [[p.source_id, p.rerank_score] for p in r.dropped],
                "reranker_fallback": r.fallback,
                "rerank_cached": r.cached,
                "vector_error": r.vector_error,
            }
            for r in retrieval.results
        ],
        "skipped": len(retrieval.skipped),
        "figures": len(financials.figures) if financials else None,
        "notes_facts": len(facts.facts) if facts else None,
    }


def _researched(out: ResearchOutcome) -> dict[str, Any]:
    """The research node in a trace: its counts (each tool call has its own span, task 6b.8)."""
    return {
        "loops": out.loops,
        "tool_calls": {name: vars(c) for name, c in out.tool_calls.items()},
        "caps_hit": list(out.caps_hit),
        "best_effort": out.best_effort,
        "evidence": list(out.evidence),
        "evidence_retries": out.retries,
        "searches": sum(not r.read for r in out.retrieval.results),
        "sections_read": sum(bool(r.read) for r in out.retrieval.results),
        "figures": len(out.financials.figures) if out.financials else None,
    }


def _answered(a: Answer) -> dict[str, Any]:
    """The generate and verify nodes in a trace: the outcome, the claims kept and every drop."""
    return {
        "outcome": a.outcome,
        "claims": [{"text": c.text, "sources": list(c.source_ids)} for c in a.claims],
        "missing": list(a.missing),
        "caveats": list(a.caveats),
        "drops": [
            {"what": d.what, "reason": d.reason, "stage": d.stage, "target": d.target} for d in a.drops
        ],
    }


def _step_summary(node: str, update: Mapping[str, Any]) -> str:
    if node == "ask":
        return RESUMED
    if node == "understand":
        u: Understanding = update["understanding"]
        names = ", ".join(c.name for c in u.companies) or "-"
        return f"understood: {names} · {', '.join(u.periods.periods) or '-'} · {u.decision}"
    if node == "search":
        r: Retrieval = update["retrieval"]
        fin = update.get("financials")
        figures = f" · {len(fin.figures)} figures" if fin else ""
        if facts := update.get("facts"):
            figures += f" · {len(facts.facts)} notes facts"
        return f"searched {len(r.results)}× · {sum(len(x.passages) for x in r.results)} passages{figures}"
    if node == "research":
        out: ResearchOutcome = update["research"]
        passages = sum(len(x.passages) for x in out.retrieval.results)
        figures = len(out.financials.figures) if out.financials else 0
        tail = f" · caps hit: {', '.join(out.caps_hit)}" if out.caps_hit else ""
        tail += " · best effort" if out.best_effort else ""
        counts = f"{out.loops} loops · {out.calls} tool calls · {passages} passages · {figures} figures"
        return f"researched: {counts}{tail}"
    a: Answer = update["answer"]
    if node == "generate":
        return f"drafted: {len(a.claims)} claims · {len(a.drops)} dropped"
    checked = sum(1 for d in a.drops if d.stage == "verify")
    return f"verified: {a.outcome} · {len(a.claims)} claims · {checked} dropped"


def _from_state(state: State, steps: list[str], budget: Budget, start: float, mode: Mode) -> Result:
    u = state.get("understanding")
    common = {
        "mode": mode,
        "research": state.get("research"),
        "understanding": u,
        "steps": tuple(steps),
        "spend": budget.summary(),
        "seconds": round(time.monotonic() - start, 2),
    }
    answer = state.get("answer")
    if answer is not None:
        drops = tuple(state.get("drops", answer.drops))
        return Result(
            answer.outcome,
            answer.markdown(),
            answer=answer,
            drafted=state.get("drafted"),
            evidence=state.get("evidence"),
            retrieval=state.get("retrieval"),
            facts=state.get("facts"),
            drops=drops,
            **common,
        )
    assert u is not None
    if u.decision == "ask_back":
        options = "\n".join(f"- {o}" for o in u.options)
        return Result(
            "clarify", "\n".join(p for p in (u.detail, options) if p), u.reason, u.options, **common
        )
    return Result("refuse", u.detail, u.reason, **common)


def answer_question(
    question: str,
    turns: Sequence[Turn] = (),
    *,
    deps: Deps,
    max_seconds: float | None = None,
    max_usd: float | None = None,
    on_step: Callable[[str, str], None] | None = None,
    thread_id: str | None = None,
    mode: Mode = "pipeline",
    on_start: Callable[[str], None] | None = None,
    on_spend: Callable[[float], None] | None = None,
    stop: threading.Event | None = None,
) -> Result:
    """Run one question through the graph within its caps; every failure comes back as a result.

    With `thread_id` (and `deps.memory`), the question joins that conversation: a thread paused at an
    ask-back resumes with it as the visitor's reply, any other thread goes on from its earlier turns.
    `turns` seed a thread that has none yet (the eval's follow-ups); a thread's own turns win.
    `mode` is "pipeline" (6a's search) or "agent" (`deps.research`); see the module docstring. The caps
    default to the mode's (`MODE_CAPS`).

    `on_step` is told of each node once it is done, `on_start` before it runs, `on_spend` each model call's
    cost as it ends, one that outlasts the time cap included. Setting `stop` ends the question before its
    next node, its thread as it was."""
    if thread_id is not None and deps.memory is None:
        raise ValueError("a thread_id needs deps.memory, the checkpointer that keeps threads")
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
    if mode == "agent" and deps.research is None:
        raise ValueError("agent mode needs deps.research, the research loop (task 6b.8)")
    start = time.monotonic()
    usd_cap, seconds_cap = MODE_CAPS[mode]
    max_usd = usd_cap if max_usd is None else max_usd
    max_seconds = seconds_cap if max_seconds is None else max_seconds
    budget = Budget(
        "question",
        max_usd,
        max_seconds,
        max_voyage_tokens=QUESTION_MAX_VOYAGE_TOKENS,
        on_charge=on_spend,
    )
    cancel = stop or threading.Event()
    memory = deps.memory if thread_id is not None else None
    working = new_checkpointer()  # this turn's copy of the thread
    partial: list[ResearchOutcome | None] = [None]  # the research step's latest report

    def keep(out: ResearchOutcome) -> None:
        partial[0] = out

    app = build_graph(deps, budget, cancel, working, mode, on_research=keep)
    config = {
        "recursion_limit": RECURSION_LIMIT,
        "configurable": {"thread_id": f"v1:{thread_id or uuid.uuid4().hex}"},
    }
    state: State = {}
    steps: list[str] = []
    english = [False]

    def work() -> None:
        if memory:
            copy_latest(memory, working, config)
        saved = app.get_state(config)
        inputs: State | Command
        if saved.interrupts:
            inputs = Command(resume=question)
        else:
            inputs = {"question": question}
            if turns and not saved.values.get("turns"):
                inputs["turns"] = list(turns)
        modes = ["updates", "custom", *(["tasks"] if on_start else [])]
        for kind, update in app.stream(inputs, config=config, stream_mode=modes, durability="exit"):
            if kind == "custom":  # a research tool call (agent mode)
                steps.append(str(update["tool"]))
                if on_step:
                    on_step("tool", steps[-1])
                continue
            if kind == "tasks":  # a node's start (it has its input), then its end
                if on_start and "input" in update:
                    on_start(update["name"])
                continue
            for node, out in update.items():
                if node == "__interrupt__" or node == "remember":
                    continue
                state.update(out)
                if node == "understand":
                    english[0] = _language(out["understanding"]) == "en"
                steps.append(_step_summary(node, out))
                if on_step:
                    on_step(node, steps[-1])

    def failed(reason: str, exc: BaseException | None = None) -> Result:
        if exc is not None:  # the message and, for a bug, the traceback: the log only, never the visitor
            fields = {"reason": reason, "error": type(exc).__name__, "detail": str(exc)[:MAX_LOG_DETAIL]}
            log.error(
                "question_failed",
                exc_info=exc if reason == "internal_error" else None,
                extra={"fields": fields},
            )
        cap = budget.max_seconds or max_seconds  # the router may have narrowed it (agent, simple route)
        text = MESSAGES[reason][1 if english[0] else 0].format(seconds=f"{cap:g}")
        return Result(
            "error",
            text,
            reason,
            mode=mode,
            research=state.get("research") or partial[0],
            understanding=state.get("understanding"),
            steps=tuple(steps),
            spend=budget.summary(),
            seconds=round(time.monotonic() - start, 2),
        )

    def run() -> Result:
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="question")
        # the worker runs in this context, so its spans nest under the question's trace
        future = pool.submit(contextvars.copy_context().run, work)
        try:
            # waits in slices against the budget's own clock, so a cap the router narrows (the agent's
            # simple route, task 6b.11) is the hard stop too
            # (no exception marks the cap: a worker's own `TimeoutError` is the same class as
            # `concurrent.futures.TimeoutError`, and must read as its own error)
            while not future.done():
                left = budget.remaining_seconds()
                if left is not None and left <= 0:
                    cancel.set()
                    return failed("time_cap")
                wait([future], timeout=HARD_STOP_SLICE_S if left is None else min(left, HARD_STOP_SLICE_S))
            future.result()  # the worker's own outcome, its error included
            if memory and not cancel.is_set():  # only a turn that ended or paused gets here
                copy_latest(working, memory, config)
        except Cancelled:  # by `stop`: the time cap returns above
            return failed(STOPPED)
        except BudgetExceeded as exc:
            return failed("time_cap" if "time cap" in str(exc) else "spend_cap", exc)
        except LLMStop as exc:  # billing or auth (call.py): the visitor sees a model error
            return failed(PROVIDER_STOP, exc)
        except LLMError as exc:
            return failed("model_error", exc)
        except Exception as exc:  # anything else (a dropped database connection, a broken invariant)
            return failed("internal_error", exc)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        return _from_state(state, steps, budget, start, mode)

    with tracing.observe(
        "answer-question",
        as_type="chain",
        input={"question": question},
        session_id=thread_id,
        trace_name="answer-question",
        tags=["v1", "answer"] if mode == "pipeline" else ["staged"],
    ) as trace:
        result = run()
        trace.update(
            output=result.text,
            level="ERROR" if result.outcome == "error" and result.reason != STOPPED else None,
            metadata={
                "mode": mode,
                "outcome": result.outcome,
                "reason": result.reason,
                "spend": result.spend,
                "seconds": result.seconds,
                "steps": list(result.steps),
                "run": tracing.run_record(),
            },
        )
    return result
