"""The lean agent (task L.3a): LangChain `create_agent`, a ReAct loop on LangGraph, with Claude Sonnet 5.5,
the five tools of `backend.lean.tools` and `prompt.md`. Its limits are middleware, in code, never only in
the prompt (CLAUDE.md); they are bounds, not exact guarantees (owner, 2026-12-06).

Middleware, outermost first:
- `system_prompt` (LangChain's `dynamic_prompt`): `prompt.md`, plus a line to answer in English when this
  turn's question is in English.
- `Limits` (ours): before each model call it checks the steps taken (`Caps.max_steps`, the final call
  included), the dollars spent (from each reply's `usage_metadata`) and the seconds elapsed (tool time
  included). Once one is reached it makes one final call with `tool_choice` none (tools stay bound: the
  API refuses tool_use blocks in a request without tools) and a closing line, then ends; tool calls in
  that reply never run. It also turns on prompt caching, cuts a long tool result inside its data tag,
  records the tool trace, and keeps the thread's memory to (question, answer) pairs.
  LangChain's `ModelCallLimitMiddleware` would end with no answer, so the step limit lives here.
- `ToolCallLimitMiddleware` (standard): at most `Caps.max_tool_calls` tool calls a question; past it a
  call gets an error result and the model answers.
- `ToolErrorMiddleware` (standard): a tool's exception reaches the model as an error naming its type
  only (an error's text can carry a password or key). Bad arguments, an unknown tool and malformed
  calls come back as errors from `create_agent`'s own tool node.

Known limits: the final call overshoots the spend and time limits by up to one call's cost and time, and
the last tool turn by its tools' time; an SDK retry adds to that; Voyage reranking is outside the spend
limit; a turn's tool calls run one after another, not in parallel (`max_concurrency` 1: the
toolbox's id counters are not thread-safe); two turns at once on one thread lose one of them
(callers run a thread's turns in turn).

The final reply is plain text, and its outcome label comes from one small call afterwards (task L.6a):
`with_structured_output(Label)` reads the earlier (question, answer) pairs, the question and the checked
answer, no tools and no tool text, and returns the outcome (answer, partial, refuse, clarify) and an
ask-back's candidate companies. **Never bind a reply format (`response_format`, `output_config.format`)
to a call whose tools are usable:** with one, Sonnet 5.5 made placeholder tool calls (`1+1`, the same
call again) in place of answering, up to the step limit: 62 of 96 sampled replies, 0 of 96 without
(`evals/results/README.md`, Task L.6a). An `answer` the number check cut a sentence from becomes a
`partial`; an answer whose label call failed is kept as a `partial`; no reply at all, or one cut off or
refused, is an `error`. The label call's cost counts, its step doesn't. `Result.messages` keeps this
turn's messages, the checked answer last, for the eval's agent metrics.

Memory: the agent runs with `durability="exit"`, so a thread is saved once, at the end of a turn, after
`Limits.after_agent` has replaced the turn's messages (filing text included) with the earlier pairs
and this (question, answer); the per-turn counters saved beside them are reset each turn. A turn with
no finished answer (a model error, an empty, cut-off or refused reply) is not remembered.

Untrusted filing text reaches the model inside the tags the tools write (`tools.as_data`), and the
prompt says everything inside them is data.

Tracing: Langfuse's LangChain callback handler, from `backend.tracing.langchain_callbacks` (empty while
the tracing flag is off); the thread id is the Langfuse session.

Sources (langchain 1.5.2, langchain-core 1.9.1, langchain-anthropic 1.9.0, langgraph 1.2.24, langfuse
5.2.0; checked against the installed source 2026-12-06): `create_agent(model, tools, system_prompt,
middleware, checkpointer)`, `AgentMiddleware` hooks `before_agent`, `before_model`, `wrap_model_call`
(`ModelRequest.override(tool_choice=..., messages=..., model_settings=...)`, `ExtendedModelResponse`),
`after_model` with `hook_config(can_jump_to=["end"])`, `after_agent`, `wrap_tool_call`;
`ChatAnthropic.with_structured_output(schema, method="json_schema", include_raw=True)`,
`ToolCallLimitMiddleware(run_limit, exit_behavior="continue")`,
`ToolErrorMiddleware(on_error)`,
https://docs.langchain.com/oss/python/langchain/middleware; `model_settings` reach
`bind_tools(**kwargs)`, so `cache_control` is passed per call as in
https://docs.langchain.com/oss/python/integrations/chat/anthropic#prompt-caching; `langfuse_session_id`
in the run's metadata, https://langfuse.com/integrations/frameworks/langchain
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, NotRequired

import anthropic
from langchain.agents import create_agent
from langchain.agents.middleware import (
    AgentMiddleware,
    AgentState,
    ModelRequest,
    ToolCallLimitMiddleware,
    ToolErrorMiddleware,
    dynamic_prompt,
    hook_config,
)
from langchain.agents.middleware.types import ExtendedModelResponse, ModelResponse
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, RemoveMessage, ToolMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.types import Command
from pydantic import BaseModel, Field

from backend import tracing
from backend.lean.check import check, cut, repair_note
from backend.lean.tools import Registry, lean_tools
from backend.llm.settings import SONNET, SONNET_PRICE, ModelSpec
from backend.memory.checkpointer import new_checkpointer
from backend.search.rerank import text_language

log = logging.getLogger(__name__)

PROMPT = (Path(__file__).with_name("prompt.md")).read_text(encoding="utf-8").strip()

SPEC = ModelSpec("anthropic", SONNET, "medium", 3000, SONNET_PRICE)
# First settings, to be measured in L.5–L.6: a question's spend at about ten long Sonnet turns.
MAX_STEPS = 12  # model calls per question, the final one included
MAX_USD = 0.50
MAX_SECONDS = 240.0
MAX_TOOL_CALLS = 30  # tool calls per question
RESULT_MAX_CHARS = 20_000  # one tool result's text, about; the rest is cut
CALL_SECONDS = 45.0  # one model call's timeout: 3000 output tokens fit with room
HISTORY_TURNS = 6  # earlier (question, answer) pairs a thread keeps
MAX_RETRIES = 1  # the SDK's own retries on a failed request (a known limit: a retry can pass the time cap)

# why the answer is what it is: a limit; the model's error, refusal or cut-off reply; or an empty reply
Stop = Literal["steps", "spend", "time", "model_error", "max_tokens", "refusal", "empty"]
NOT_REMEMBERED: frozenset[str] = frozenset({"model_error", "max_tokens", "refusal", "empty"})
Outcome = Literal["answer", "partial", "refuse", "clarify", "error"]  # error: no finished reply
FINAL_NOTE = (
    "No more tool calls: the {cap} limit is reached. Answer now from what the tools returned, cite "
    "their ids, and say plainly what you could not find."
)
# An English question's reply language, said at the end of the system prompt: the prompt's own line loses to
# the Korean filing text the tools return (7 of 13 English questions answered in Korean, task L.6d)
ENGLISH_NOTE = (
    "This question is in English: write the whole answer in English, the first word to the last, although "
    "the tool results are in Korean. Translate what you take from them; a Korean term may follow in "
    "parentheses where it helps. Company names in English; numbers and their [id] stay as the rules above "
    "say."
)
TOOL_ERROR = "Tool error ({name}). Try another tool or answer without it."


LABEL_NOTE = "Label the outcome of your last reply."


class Label(BaseModel):
    """What the agent's finished reply turned out to be."""

    outcome: Literal["answer", "partial", "refuse", "clarify"] = Field(
        description="answer: it answers all that was asked; partial: it answers only part and says what is "
        "missing; refuse: it answers none of it (nothing found in the filings, or the company is not "
        "covered); clarify: it asks which of several companies a name means"
    )
    candidates: list[str] = Field(
        default_factory=list, description="For clarify only: the companies it offers, as it names them"
    )


@dataclass(frozen=True)
class Caps:
    max_steps: int = MAX_STEPS
    max_usd: float = MAX_USD
    max_seconds: float = MAX_SECONDS
    max_tool_calls: int = MAX_TOOL_CALLS
    result_max_chars: int = RESULT_MAX_CHARS

    def __post_init__(self) -> None:
        if min(self.max_steps, self.max_tool_calls, self.result_max_chars) < 1:
            raise ValueError(f"steps, tool calls and result chars must be at least 1: {self}")
        if min(self.max_usd, self.max_seconds) <= 0:
            raise ValueError(f"spend and time limits must be positive: {self}")


@dataclass(frozen=True)
class ToolStep:
    name: str
    args: dict[str, Any]
    ok: bool


@dataclass(frozen=True)
class Result:
    answer: str  # "" when no answer was written
    stop: Stop | None  # the limit or failure that shaped the answer; None: the model finished
    trace: tuple[ToolStep, ...]
    registry: Registry
    usd: float = 0.0
    seconds: float = 0.0
    steps: int = 0  # model calls made
    cut_sentences: tuple[str, ...] = ()  # what the number check cut from the answer
    outcome: Outcome = "error"
    candidates: tuple[str, ...] = ()  # an ask-back's companies
    messages: tuple[AnyMessage, ...] = ()  # this turn's, the checked answer last

    @property
    def cut(self) -> int:
        return len(self.cut_sentences)


def cost_usd(reply: AIMessage) -> float:
    """One reply's dollars from its `usage_metadata` (`input_tokens` is the total, cache included)."""
    meta = reply.usage_metadata or {}
    details: dict[str, Any] = dict(meta.get("input_token_details") or {})
    read = details.get("cache_read") or 0
    # langchain-anthropic moves cache writes into the per-TTL keys when the API breaks them down, and
    # leaves `cache_creation` at 0; 1-hour writes are never asked for here
    write = details.get("cache_creation") or (
        (details.get("ephemeral_5m_input_tokens") or 0) + (details.get("ephemeral_1h_input_tokens") or 0)
    )
    uncached = max(meta.get("input_tokens", 0) - read - write, 0)
    price = SPEC.price
    if price.long and price.long_threshold is not None and uncached + read + write > price.long_threshold:
        price = price.long
    out = meta.get("output_tokens", 0)
    return (
        uncached * price.input + out * price.output + read * price.cache_read + write * price.cache_write
    ) / 1e6


_TAG = re.compile(r"<(\w+)>")
CUT_NOTE = "\n[cut: the tool output limit; read a narrower section or search more precisely]"


def _cut(text: str, room: int) -> str:
    """`text` within `room` characters, its data tag closed again so the cut stays inside it."""
    if len(text) <= room:
        return text
    tag = _TAG.match(text)
    close = f"\n</{tag.group(1)}>" if tag else ""
    return text[: max(room - len(CUT_NOTE) - len(close), 0)] + CUT_NOTE + close


class LeanState(AgentState):
    # one turn's counters, reset by `before_agent`
    turn_start: NotRequired[int]  # index of this turn's question in `messages`
    steps: NotRequired[int]
    usd: NotRequired[float]
    started: NotRequired[float]
    cap: NotRequired[str | None]  # the limit reached: the next model call is the final one
    stop: NotRequired[str | None]
    answer: NotRequired[str]
    repaired: NotRequired[bool]  # the number check's one repair turn is used
    cut_sentences: NotRequired[list[str]]
    outcome: NotRequired[str]
    candidates: NotRequired[list[str]]
    turn: NotRequired[list[AnyMessage]]  # this turn's messages, for `Result.messages`


class Limits(AgentMiddleware[LeanState]):
    """Steps, spend and time limits with one final answer; the number check (one repair turn, then the
    cut); prompt caching; the tool trace; memory."""

    state_schema = LeanState

    def __init__(
        self, model: Any, caps: Caps, clock: Callable[[], float], trace: list[ToolStep], registry: Registry
    ):
        super().__init__()
        self.caps, self.clock, self.trace, self.registry = caps, clock, trace, registry
        self.labeller = model.with_structured_output(Label, method="json_schema", include_raw=True)

    def before_agent(self, state: LeanState, runtime: Any) -> dict[str, Any]:
        return {
            "turn_start": len(state["messages"]) - 1,
            "steps": 0,
            "usd": 0.0,
            "started": self.clock(),
            "cap": None,
            "stop": None,
            "answer": "",
            "repaired": False,
            "cut_sentences": [],
        }

    def before_model(self, state: LeanState, runtime: Any) -> dict[str, Any] | None:
        steps = state.get("steps", 0)
        cap: Stop | None = None
        if steps + 1 >= self.caps.max_steps:
            cap = "steps"
        elif state.get("usd", 0.0) >= self.caps.max_usd:
            cap = "spend"
        elif self.clock() - state.get("started", self.clock()) >= self.caps.max_seconds:
            cap = "time"
        if cap is None:
            return None
        log.info("lean_final_call", extra={"fields": {"cap": cap, "steps": steps}})
        return {"cap": cap}

    def wrap_model_call(self, request: ModelRequest, handler: Callable[[ModelRequest], Any]) -> Any:
        settings = {**request.model_settings, "cache_control": {"type": "ephemeral"}}
        cap = request.state.get("cap")
        if cap:
            request = request.override(
                messages=[*request.messages, HumanMessage(FINAL_NOTE.format(cap=cap))],
                model_settings=settings,
                tool_choice={"type": "none"},
            )
        else:
            request = request.override(model_settings=settings)
        try:
            return handler(request)
        except anthropic.APIError as e:
            log.error("lean_model_error", extra={"fields": {"error": type(e).__name__}})
            return ExtendedModelResponse(
                model_response=ModelResponse(result=[AIMessage("")]),
                command=Command(update={"stop": "model_error"}),
            )

    @hook_config(can_jump_to=["end", "model"])
    def after_model(self, state: LeanState, runtime: Any) -> dict[str, Any]:
        reply = state["messages"][-1]
        usd = state.get("usd", 0.0) + (cost_usd(reply) if isinstance(reply, AIMessage) else 0.0)
        update: dict[str, Any] = {"steps": state.get("steps", 0) + 1, "usd": usd}
        if state.get("cap") or state.get("stop"):
            update["jump_to"] = "end"
        elif self._repairable(state, reply) and (
            problems := check(reply.text, self.registry, english=_english(state))
        ):
            log.info("lean_repair", extra={"fields": {"sentences": len(problems)}})
            update.update(repaired=True, messages=[HumanMessage(repair_note(problems))], jump_to="model")
        return update

    @staticmethod
    def _repairable(state: LeanState, reply: AnyMessage) -> bool:
        """A finished answer (no tool calls, not cut off or refused) before its one repair turn."""
        return (
            isinstance(reply, AIMessage)
            and not reply.tool_calls
            and not state.get("repaired")
            and reply.response_metadata.get("stop_reason") not in ("max_tokens", "refusal")
        )

    def wrap_tool_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        call = request.tool_call
        result = handler(request)
        if isinstance(result, ToolMessage):
            ok = result.status != "error"
            if ok and isinstance(result.content, str):
                result.content = _cut(result.content, self.caps.result_max_chars)
            self.trace.append(ToolStep(call["name"], dict(call.get("args") or {}), ok))
            log.info("lean_tool", extra={"fields": {"tool": call["name"], "ok": ok}})
        return result

    def after_agent(self, state: LeanState, runtime: Any) -> dict[str, Any]:
        messages = state["messages"]
        start = state.get("turn_start", len(messages) - 1)
        reply = messages[-1] if isinstance(messages[-1], AIMessage) else AIMessage("")
        stop = state.get("stop") or state.get("cap")
        if (reason := reply.response_metadata.get("stop_reason")) in ("max_tokens", "refusal"):
            stop = reason
        answer = "" if stop in NOT_REMEMBERED else reply.text.strip()
        if not answer and stop is None:
            stop = "empty"
        english = _english({**state, "turn_start": start})
        problems = check(answer, self.registry, english=english)
        answer = cut(answer, problems, english=english)
        outcome, candidates, usd = "error", [], 0.0
        if answer:
            earlier = [_plain(m) for m in messages[:start]]
            outcome, candidates, usd = self._label([*earlier, HumanMessage(_text(messages[start]))], answer)
            if problems and outcome == "answer":
                outcome = "partial"
        turn = (
            [*messages[start:-1], AIMessage(answer)]
            if isinstance(messages[-1], AIMessage)
            else messages[start:]
        )
        kept: list[AnyMessage] = [_plain(m) for m in messages[:start]]
        if answer and stop not in NOT_REMEMBERED:
            kept += [HumanMessage(_text(messages[start])), AIMessage(answer)]
        kept = kept[-2 * HISTORY_TURNS :]
        return {
            "messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES), *kept],
            "answer": answer,
            "stop": stop,
            "cut_sentences": [p.sentence for p in problems],
            "outcome": outcome,
            "candidates": candidates,
            "usd": state.get("usd", 0.0) + usd,
            "turn": turn,
        }

    def _label(self, asked: list[AnyMessage], answer: str) -> tuple[str, list[str], float]:
        """The checked answer's outcome and candidates, and the call's dollars; a failed label is a
        partial, so the answer is kept."""
        try:
            out = self.labeller.invoke([*asked, AIMessage(answer), HumanMessage(LABEL_NOTE)])
        except anthropic.APIError as e:
            log.error("lean_label_error", extra={"fields": {"error": type(e).__name__}})
            return "partial", [], 0.0
        label, usd = out["parsed"], cost_usd(out["raw"])
        if label is None:
            log.warning("lean_label_unread", extra={"fields": {"error": type(out["parsing_error"]).__name__}})
            return "partial", [], usd
        return label.outcome, label.candidates, usd


def _text(message: AnyMessage) -> str:
    return message.text if isinstance(message.content, list) else str(message.content)


def _plain(message: AnyMessage) -> AnyMessage:
    """A remembered message as a fresh plain one (no ids, tool calls or usage carried over)."""
    cls = AIMessage if isinstance(message, AIMessage) else HumanMessage
    return cls(_text(message))


def _english(state: Any) -> bool:
    """Whether this turn's question is in English (no Hangul), whatever the earlier turns were."""
    return text_language(_text(state["messages"][state["turn_start"]])) == "en"


@dynamic_prompt
def system_prompt(request: ModelRequest) -> str:
    """The prompt, with the reply language spelled out for an English question."""
    return f"{PROMPT}\n\n{ENGLISH_NOTE}" if _english(request.state) else PROMPT


def build_agent(
    model: Any,
    toolbox: Any,
    caps: Caps,
    trace: list[ToolStep],
    clock: Callable[[], float],
    checkpointer: BaseCheckpointSaver | None,
) -> Any:
    def on_error(e: Exception, request: Any) -> str:
        log.error("lean_tool_error", exc_info=e, extra={"fields": {"tool": request.tool_call["name"]}})
        return TOOL_ERROR.format(name=type(e).__name__)

    return create_agent(
        model,
        lean_tools(toolbox),
        middleware=[
            system_prompt,
            Limits(model, caps, clock, trace, toolbox.registry),
            ToolCallLimitMiddleware(run_limit=caps.max_tool_calls, exit_behavior="continue"),
            ToolErrorMiddleware(on_error=on_error),
        ],
        checkpointer=checkpointer,
    )


def answer(
    question: str,
    *,
    model: Any,
    toolbox: Any,
    memory: BaseCheckpointSaver | None = None,
    thread_id: str | None = None,
    history: Sequence[tuple[str, str]] = (),
    caps: Caps | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> Result:
    """One question through the agent within its limits. With `memory` and `thread_id` the question
    joins that conversation; the toolbox is this turn's (its registry holds every id the tools returned).
    `history` is earlier (role, text) turns to put before the question (the eval's recorded follow-ups)."""
    if thread_id is not None and memory is None:
        raise ValueError("a thread_id needs memory, the checkpointer that keeps threads")
    caps = caps or Caps()
    start = clock()
    trace: list[ToolStep] = []
    app = build_agent(model, toolbox, caps, trace, clock, memory or new_checkpointer())
    thread = thread_id or uuid.uuid4().hex
    config: dict[str, Any] = {
        # several supersteps a model call (middleware, model, tools), and room: the step limit stops first
        "recursion_limit": 8 * caps.max_steps + 10,
        "configurable": {"thread_id": thread},
        # one turn's tool calls run one at a time: the toolbox's registry and ledger number new ids
        # as they go (`expr:N`), so parallel calls could share one
        "max_concurrency": 1,
        "callbacks": tracing.langchain_callbacks(),
        "metadata": {"langfuse_session_id": thread},
    }
    earlier = [AIMessage(text) if role == "assistant" else HumanMessage(text) for role, text in history]
    out = app.invoke({"messages": [*earlier, HumanMessage(question)]}, config=config, durability="exit")
    return Result(
        answer=out.get("answer", ""),
        stop=out.get("stop"),
        trace=tuple(trace),
        registry=toolbox.registry,
        usd=round(out.get("usd", 0.0), 6),
        seconds=round(clock() - start, 3),
        steps=out.get("steps", 0),
        cut_sentences=tuple(out.get("cut_sentences", ())),
        outcome=out.get("outcome", "error"),
        candidates=tuple(out.get("candidates", ())),
        messages=tuple(out.get("turn", ())),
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
