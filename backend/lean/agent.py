"""The lean agent (task L.3): one ReAct loop as an explicit LangGraph `StateGraph`, a model node and a
tools node joined by one conditional edge, with the five tools of `backend.lean.tools`.

    model ──(tool calls, and room for another turn)──▶ tools ──▶ model
      └──(an answer, or a cap)──▶ END

Caps live here, in code, never only in the prompt (CLAUDE.md):
- steps: model calls per question, the final one included (`Caps.max_steps`);
- spend: Claude Sonnet 5.5's dollars per question, charged from each reply's usage;
- time: seconds per question, tool time included, on the clock the `Budget` reads;
- tool calls run per turn (`Caps.max_calls_per_turn`) and the tool text one turn adds
  (`Caps.turn_max_chars`, the rest cut); calls past either, or past the time left for a final call, are
  answered as refused, because every tool_use needs its tool_result or the API rejects the next call.
Before each model call the model node asks whether the call fits: if one try's worst case (its whole
prompt at the cache-write price plus `max_tokens` at the output price, `call.reserve_usd`) or one call's
timeout no longer fits, it stops with no call. A call may ask for tools only if it, its tool turn (at
most `turn_max_chars` more prompt and `tool_turn_seconds`) and a final call all fit; otherwise, or on
the last step, the call is the final one: tools stay bound (the API refuses tool_use blocks
in a request without tools) but `tool_choice` is `none`, and a closing line tells the model to answer
from what it has. Tool calls in a final reply are never run. A reply cut off at `max_tokens` or refused
is returned with that stop and never remembered.

Known limits (doubt review, task L.3): a call's SDK retry (and a `retry-after` wait) can carry the
question past its time cap; the reservation counts characters as tokens; Voyage reranking is outside
this spend cap; two turns at once on one thread lose one of them (callers run a thread's turns in
turn); a tool still running `TOOL_OVERRUN_SECONDS` past its turn's tool time costs the final call.

Memory: a thread's checkpoint holds only the question and the earlier (question, answer) pairs as plain
strings; one turn's messages, filing text included, sit in `UntrackedValue` channels LangGraph never
saves. A turn with no answer (a cap with no room, a model error) is not remembered.

Untrusted filing text reaches the model inside the tags the tools write (`tools.as_data`), and the
prompt says everything inside them is data.

Sources (langchain-anthropic 1.9.0, langchain-core 1.9.1, langgraph 1.2.24; checked against the docs
and the installed source 2026-12-06): `ChatAnthropic(model, max_tokens, timeout, max_retries, effort)`,
`bind_tools(tools, tool_choice=...)`, `invoke(..., cache_control={"type": "ephemeral"})` and
`usage_metadata["input_token_details"]` (`cache_read`, `cache_creation`; `input_tokens` is their total
with uncached input), https://docs.langchain.com/oss/python/integrations/chat/anthropic#effort,
#tools, #prompt-caching; `tool_choice={"type": "none"}` passes through `bind_tools`'s dict branch to the
Messages API. `StateGraph`, conditional edges and checkpointers:
https://docs.langchain.com/oss/python/langgraph/graph-api; `UntrackedValue`:
https://reference.langchain.com/python/langgraph/channels/
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol, TypedDict, cast

import anthropic
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.channels import UntrackedValue
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.lean.tools import Registry
from backend.llm.call import Budget, Usage, cost_usd, reserve_usd
from backend.llm.settings import SONNET, SONNET_PRICE, ModelSpec
from backend.memory.checkpointer import new_checkpointer

log = logging.getLogger(__name__)

PROMPT = (Path(__file__).with_name("prompt.md")).read_text(encoding="utf-8").strip()

SPEC = ModelSpec("anthropic", SONNET, "medium", 3000, SONNET_PRICE)
# First settings, to be measured in L.5–L.6: a question's spend at about ten long Sonnet turns, a time cap
# that leaves the loop most of it after holding back one final call.
MAX_STEPS = 12  # model calls per question, the final one included
MAX_USD = 0.50
MAX_SECONDS = 240.0
CALL_SECONDS = 45.0  # one model call's timeout: 3000 output tokens fit with room
MAX_TURN_CALLS = 6  # tool calls run per model turn
TURN_MAX_CHARS = 40_000  # tool text one turn adds to the prompt; the rest is cut, so a turn's growth is known
TOOL_TURN_SECONDS = 30.0  # held back for one turn's tool calls before the final call
TOOL_OVERRUN_SECONDS = 20.0  # and for the last tool started inside it to finish (it can't be stopped)
REPLY_CHARS_PER_TOKEN = 4  # the most prompt characters one output token of a reply can become
SHORT_REPLY = 100  # room kept per tool call still to answer; every refusal fits it
HISTORY_TURNS = 6  # earlier (question, answer) pairs a thread keeps
MAX_RETRIES = 1  # the SDK's own retries on a failed request (a known limit: a retry can pass the time cap)

# why the answer is what it is: a cap; the model's error, refusal or cut-off reply; or an empty reply
Stop = Literal["steps", "spend", "time", "model_error", "max_tokens", "refusal", "empty"]
NOT_REMEMBERED: frozenset[str] = frozenset({"max_tokens", "refusal"})
FINAL_NOTE = (
    "No more tool calls: the {cap} cap is reached. Answer now from what the tools returned, cite their "
    "ids, and say plainly what you could not find."
)


@dataclass(frozen=True)
class Caps:
    max_steps: int = MAX_STEPS
    max_usd: float = MAX_USD
    max_seconds: float = MAX_SECONDS
    call_seconds: float = CALL_SECONDS
    max_calls_per_turn: int = MAX_TURN_CALLS
    tool_turn_seconds: float = TOOL_TURN_SECONDS
    turn_max_chars: int = TURN_MAX_CHARS

    def __post_init__(self) -> None:
        if self.max_steps < 1 or self.max_calls_per_turn < 1 or self.turn_max_chars < 1:
            raise ValueError(f"steps, calls per turn and turn chars must be at least 1: {self}")
        if min(self.max_usd, self.max_seconds, self.call_seconds) <= 0 or self.tool_turn_seconds < 0:
            raise ValueError(f"spend, time and call caps must be positive: {self}")


# ---------------------------------------------------------------- tool schemas (what the model sees)


class search_filings(BaseModel):  # the class name is the tool name the model calls
    """Search the filings by meaning and keywords; returns the best passages, each with a citable id.
    The filters are hints: a filtered search that finds nothing runs again more widely and says so."""

    model_config = ConfigDict(extra="forbid")  # a misspelled argument is an error, not a default

    query: str = Field(description="What to find, in the words a filing would use")
    company: str | None = Field(None, description="Company name, e.g. 삼성전자")
    year: int | None = Field(None, description="Fiscal year, e.g. 2025")
    report_type: str | None = Field(None, description="사업보고서, 반기보고서, 분기보고서 or 주요사항보고서")
    section: str | None = Field(None, description="Section title words, e.g. 사업의 내용")


class read_section(BaseModel):
    """Read one section of a filing in order; with a blank or unknown section, list the contents."""

    model_config = ConfigDict(extra="forbid")  # a misspelled argument is an error, not a default

    filing: str = Field(description="The filing id (rcept_no) a search result showed")
    section: str = Field(description="Section path as shown, titles joined by ' > '; blank for contents")


class get_report_facts(BaseModel):
    """DART's structured report data for one item (직원 현황, 최대주주 현황, 배당, 주식의 총수, 자기주식,
    회계감사인, and event decisions such as 유상증자 결정)."""

    model_config = ConfigDict(extra="forbid")  # a misspelled argument is an error, not a default

    company: str = Field(description="Company name")
    item: str = Field(description="The item's name, e.g. 직원 현황")
    period: str | None = Field(None, description="Report period such as 2025FY, or a year for an event item")


class get_financials(BaseModel):
    """Statement figures from DART's structured financials for everyday account words and periods."""

    model_config = ConfigDict(extra="forbid")  # a misspelled argument is an error, not a default

    company: str = Field(description="Company name")
    accounts: list[str] = Field(description="Account words, e.g. ['매출액', '영업이익']")
    periods: list[str] = Field(description="Periods such as 2025FY, 2026Q3, 2026H1")
    basis: str | None = Field(None, description="연결 (default) or 별도")


class calculate_metric(BaseModel):
    """Calculate in code: a named metric (operating margin, debt ratio, growth, cagr, ...) or an
    expression over account words and [ids]. Give exactly one of metric or expression."""

    model_config = ConfigDict(extra="forbid")  # a misspelled argument is an error, not a default

    metric: str | None = Field(None, description="Metric name, e.g. operating_margin, growth")
    company: str | None = Field(None, description="Company name")
    period: str | None = Field(None, description="Period such as 2025FY")
    account: str | None = Field(None, description="The account a growth or cagr metric is about")
    compare_to: str | None = Field(None, description="The earlier period for growth or cagr")
    expression: str | None = Field(None, description="e.g. '영업이익 / 매출액' or '[f3] - [f7]'")
    basis: str | None = Field(None, description="연결 (default) or 별도")
    ytd: bool = Field(False, description="Use year-to-date figures for a quarter")


TOOLS: tuple[type[BaseModel], ...] = (
    search_filings,
    read_section,
    get_report_facts,
    get_financials,
    calculate_metric,
)
SCHEMAS = {t.__name__: t for t in TOOLS}


# ---------------------------------------------------------------- the graph


class Model(Protocol):
    """A chat model that binds tools (`ChatAnthropic`, or a fake in tests)."""

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any: ...


class Tools(Protocol):
    registry: Registry


@dataclass(frozen=True)
class ToolStep:
    name: str
    args: dict[str, Any]
    ok: bool


@dataclass(frozen=True)
class Result:
    answer: str  # "" when no answer was written
    stop: Stop | None  # the cap or failure that shaped the answer; None: the model finished
    trace: tuple[ToolStep, ...]
    registry: Registry
    spend: dict[str, Any] = field(default_factory=dict)
    seconds: float = 0.0
    steps: int = 0  # model calls made


class State(TypedDict, total=False):
    # checkpointed: the conversation, plain strings only
    question: str
    history: list[dict[str, str]]
    # never checkpointed: one turn's working values
    messages: Annotated[list[AnyMessage], UntrackedValue(list)]
    steps: Annotated[int, UntrackedValue(int)]
    final: Annotated[bool, UntrackedValue(bool)]  # the last model call was the final one
    stop: Annotated[str | None, UntrackedValue(object)]
    answer: Annotated[str, UntrackedValue(str)]


def _usage(reply: AIMessage) -> Usage:
    meta = reply.usage_metadata or {}
    details = meta.get("input_token_details") or {}
    read = details.get("cache_read") or 0
    # langchain-anthropic moves cache writes into the per-TTL keys when the API breaks them down, and
    # leaves `cache_creation` at 0 (`_create_usage_metadata`); 1-hour writes are never asked for here
    write = details.get("cache_creation") or (
        (details.get("ephemeral_5m_input_tokens") or 0) + (details.get("ephemeral_1h_input_tokens") or 0)
    )
    return Usage(
        max(meta.get("input_tokens", 0) - read - write, 0), meta.get("output_tokens", 0), read, write
    )


def _chars(messages: list[AnyMessage]) -> int:
    return sum(len(str(m.content)) for m in messages) + sum(len(str(s.model_json_schema())) for s in TOOLS)


def _starting_messages(state: State) -> list[AnyMessage]:
    messages: list[AnyMessage] = [SystemMessage(PROMPT)]
    for turn in (state.get("history") or [])[-HISTORY_TURNS:]:
        messages += [HumanMessage(turn["question"]), AIMessage(turn["answer"])]
    return [*messages, HumanMessage(state["question"])]


def _calls(reply: AIMessage) -> list[tuple[str, dict[str, Any], str, str | None]]:
    """The tool_use blocks the next request will send back, each needing its tool_result: the tool calls,
    and malformed ones (cut-off JSON when streaming) that have an id and a name; without either,
    langchain-anthropic drops the block (`_format_messages`), and a result for it would be an orphan the
    API rejects. Each: (name, args, id, the malformed call's error or None)."""
    calls = [(tc["name"], tc["args"], tc["id"] or "", None) for tc in reply.tool_calls]
    calls += [
        (b["name"] or "", {}, b["id"] or "", b["error"] or "bad JSON")
        for b in reply.invalid_tool_calls
        if b["id"] and b["name"]
    ]
    return calls


_TAG = re.compile(r"<(\w+)>")
CUT_NOTE = "\n[cut: this turn's tool output limit; read a narrower section or search more precisely]"


def _cut(text: str, room: int) -> str:
    """`text` within `room` characters, its data tag closed again so the cut stays inside it."""
    if len(text) <= room:  # callers give at least 2 * SHORT_REPLY, so the note and tag always fit
        return text
    tag = _TAG.match(text)
    close = f"\n</{tag.group(1)}>" if tag else ""
    return text[: max(room - len(CUT_NOTE) - len(close), 0)] + CUT_NOTE + close


def build_graph(
    model: Model,
    toolbox: Tools,
    budget: Budget,
    caps: Caps,
    trace: list[ToolStep],
    checkpointer: BaseCheckpointSaver | None = None,
) -> Any:
    loop = model.bind_tools(list(TOOLS))
    last = model.bind_tools(list(TOOLS), tool_choice={"type": "none"})

    # the most one tool turn adds before the final call: the reply (text and tool_use blocks as `_chars`
    # counts them), the turn's tool messages (all of them within `turn_max_chars`), the closing line
    growth = REPLY_CHARS_PER_TOKEN * SPEC.max_tokens + caps.turn_max_chars + len(FINAL_NOTE) + 20

    def room_for_one(size: int) -> Stop | None:
        """The cap one final call now (worst case) would break, if any."""
        if budget.spent_usd + reserve_usd(SPEC, size + len(FINAL_NOTE) + 20) > caps.max_usd:
            return "spend"
        left = budget.remaining_seconds()
        return "time" if left is not None and left < caps.call_seconds else None

    def room_for_loop(size: int) -> Stop | None:
        """The cap that a tool-calling call now, its tool turn and then a final call would break."""
        if budget.spent_usd + reserve_usd(SPEC, size) + reserve_usd(SPEC, size + growth) > caps.max_usd:
            return "spend"
        left = budget.remaining_seconds()
        need = 2 * caps.call_seconds + caps.tool_turn_seconds + TOOL_OVERRUN_SECONDS
        return "time" if left is not None and left < need else None

    def model_node(state: State) -> State:
        messages = state.get("messages") or _starting_messages(state)
        steps = state.get("steps", 0)
        size = _chars(messages)
        if (blocked := room_for_one(size)) is not None:
            log.info("lean_stop", extra={"fields": {"stop": blocked, "steps": steps}})
            return {"messages": messages, "final": True, "stop": blocked, "answer": ""}
        cap: Stop | None = "steps" if steps + 1 >= caps.max_steps else room_for_loop(size)
        prompt = [*messages, HumanMessage(FINAL_NOTE.format(cap=cap))] if cap else messages
        try:
            reply = (last if cap else loop).invoke(prompt, cache_control={"type": "ephemeral"})
        except anthropic.APIError as e:
            budget.count("lean", fallback_used=False, failed=True)
            log.error("lean_model_error", extra={"fields": {"error": type(e).__name__, "steps": steps}})
            return {"messages": messages, "final": True, "stop": "model_error", "answer": ""}
        budget.charge(SPEC.provider, cost_usd(SPEC, _usage(reply)))
        budget.count("lean", fallback_used=False, failed=False)
        out: State = {"messages": [*messages, reply], "steps": steps + 1, "stop": cap}
        if cap or not _calls(reply):
            answer = reply.text.strip()
            reason = reply.response_metadata.get("stop_reason")
            stop: Stop | None = cap
            if reason in NOT_REMEMBERED:  # cut off at max_tokens, or refused: never a finished answer
                stop = cast(Stop, reason)
            elif not answer and stop is None:
                stop = "empty"
            out |= {"final": True, "answer": answer, "stop": stop}
            if answer and stop not in NOT_REMEMBERED:
                turn = {"question": state["question"], "answer": answer}
                out["history"] = [*(state.get("history") or []), turn][-HISTORY_TURNS:]
        return out

    def tools_node(state: State) -> State:
        reply = cast(AIMessage, state["messages"][-1])  # the router sends only a reply with tool calls here
        results: list[AnyMessage] = []
        used = 0  # characters of every tool message this turn, refusals included

        def room(i: int) -> int:  # what call i may add, keeping SHORT_REPLY for each call after it
            return caps.turn_max_chars - used - SHORT_REPLY * (len(calls) - i - 1)

        def refuse(tid: str, text: str) -> None:
            nonlocal used
            text = text[:SHORT_REPLY]
            used += len(text)
            results.append(ToolMessage(text, tool_call_id=tid, status="error"))

        calls = _calls(reply)
        start = budget.remaining_seconds()
        for i, (name, args, tid, malformed) in enumerate(calls):
            left = budget.remaining_seconds()
            # a tool starts only inside the turn's tool time, so the final call keeps its own (a slow tool
            # can overrun by its own length; tools can't be stopped mid-call)
            late = left is not None and start is not None and start - left >= caps.tool_turn_seconds
            if i >= caps.max_calls_per_turn:
                refuse(tid, f"Refused: only {caps.max_calls_per_turn} tool calls run per turn.")
            elif late or (left is not None and left < caps.call_seconds):
                refuse(tid, "Refused: no time left for tools. Answer from what you have.")
            elif room(i) < 2 * SHORT_REPLY:
                refuse(tid, "Refused: this turn's tool output is full. Call it again next turn.")
            elif malformed is not None or (schema := SCHEMAS.get(name)) is None:
                refuse(
                    tid, "Malformed tool call." if malformed is not None else f"Unknown tool '{name[:40]}'."
                )
                trace.append(ToolStep(name, args, ok=False))
            else:
                try:
                    valid = schema.model_validate(args).model_dump(exclude_unset=True)
                except ValidationError as e:
                    errors = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['type']}" for x in e.errors())
                    refuse(tid, f"Invalid input for {name}: {errors}")
                    trace.append(ToolStep(name, args, ok=False))
                    continue
                try:
                    text = str(getattr(toolbox, name)(**valid))
                except Exception as e:  # a tool's outage (database, reranker) is the model's to work around
                    log.error("lean_tool_error", exc_info=e, extra={"fields": {"tool": name}})
                    refuse(tid, f"Tool error ({type(e).__name__}). Try another tool or answer without it.")
                    trace.append(ToolStep(name, valid, ok=False))
                    continue
                text = _cut(text, room(i))
                used += len(text)
                results.append(ToolMessage(text, tool_call_id=tid))
                trace.append(ToolStep(name, valid, ok=True))
                log.info("lean_tool", extra={"fields": {"tool": name, "chars": len(text)}})
        return {"messages": [*state["messages"], *results]}

    def route(state: State) -> Literal["tools", "__end__"]:  # the one conditional edge
        return END if state.get("final") else "tools"

    g = StateGraph(State)
    g.add_node("model", model_node)
    g.add_node("tools", tools_node)
    g.add_edge(START, "model")
    g.add_conditional_edges("model", route, ["tools", END])
    g.add_edge("tools", "model")
    return g.compile(checkpointer=checkpointer)


def answer(
    question: str,
    *,
    model: Model,
    toolbox: Tools,
    memory: BaseCheckpointSaver | None = None,
    thread_id: str | None = None,
    caps: Caps | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> Result:
    """One question through the loop within its caps. With `memory` and `thread_id` the question joins
    that conversation; the toolbox is this turn's (its registry holds every id the tools returned)."""
    if thread_id is not None and memory is None:
        raise ValueError("a thread_id needs memory, the checkpointer that keeps threads")
    caps = caps or Caps()
    start = clock()
    budget = Budget("lean question", caps.max_usd, caps.max_seconds, clock=clock)
    trace: list[ToolStep] = []
    app = build_graph(model, toolbox, budget, caps, trace, memory or new_checkpointer())
    config = {
        # two supersteps (model, tools) a step, and room: the step cap stops the loop first
        "recursion_limit": 2 * caps.max_steps + 4,
        "configurable": {"thread_id": thread_id or uuid.uuid4().hex},
    }
    fresh: State = {
        "question": question,
        "messages": [],
        "steps": 0,
        "final": False,
        "stop": None,
        "answer": "",
    }
    out = app.invoke(fresh, config=config, durability="exit")
    return Result(
        answer=out.get("answer", ""),
        stop=out.get("stop"),
        trace=tuple(trace),
        registry=toolbox.registry,
        spend=budget.summary(),
        seconds=round(clock() - start, 3),
        steps=out.get("steps", 0),
    )


def new_model(api_key: str | None = None) -> Any:
    """Claude Sonnet 5.5 as `SPEC` sets it; the key comes from ANTHROPIC_API_KEY unless given."""
    from langchain_anthropic import ChatAnthropic

    keys = {"api_key": api_key} if api_key else {}
    return ChatAnthropic(
        model=SPEC.model,
        max_tokens=SPEC.max_tokens,
        effort=SPEC.effort,
        timeout=CALL_SECONDS,
        max_retries=MAX_RETRIES,
        **keys,
    )
