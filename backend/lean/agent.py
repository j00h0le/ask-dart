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
limit; a turn's tool calls run one after another, not in parallel (`wrap_tool_call` sees to it: the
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
no finished answer (a model error, an empty, cut-off or refused reply) is not remembered. `turn`, the
copy of the turn's messages for `Result.messages`, is an `UntrackedValue`, never saved. LangGraph also
saves on an exception, with the turn half done, so `answer` then puts the thread back to its earlier
pairs (a killed process saves nothing). Known limit: if the database fails during that clean-up too, the
thread can be lost or keep the half-done turn.

Reports (`mode="report"`, task L.9): the same agent, tools and middleware with `REPORT_CAPS` and
`REPORT_NOTE` on the prompt. Its last reply is short notes, not the report; `after_agent` then has
`backend.lean.report.write` write the report from this turn's tool results in a call with no tools, for the
reason above. An ask-back or a refusal is the reply as it is. The report as markdown is the turn's answer
(`Result.answer`, the thread's memory); `Result.report` is its structured form. Known limit: the writing
calls (two at most) come after the limits, so they add to the spend and time.

Untrusted filing text reaches the model inside the tags the tools write (`tools.as_data`), and the
prompt says everything inside them is data.

Tracing: Langfuse's LangChain callback handler, from `backend.tracing.langchain_callbacks` (empty while
the tracing flag is off); the thread id is the Langfuse session, the pipeline and mode its tags. `callbacks`
adds the caller's own (the API's daily cost cap).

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
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Literal, NotRequired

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
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, RemoveMessage, ToolMessage
from langgraph.channels import UntrackedValue
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.types import Command
from pydantic import BaseModel, Field

from backend import tracing
from backend.lean import report as reports
from backend.lean.check import check, cut, repair_note
from backend.lean.tools import Registry, lean_tools
from backend.lean.trace import SearchTrace
from backend.llm.settings import SONNET, SONNET_PRICE, ModelSpec
from backend.memory.checkpointer import new_checkpointer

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
REPORT_MAX_TOKENS = 12_000  # one reply's room in report mode: the whole report is one reply
REPORT_CALL_SECONDS = 180.0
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
REPORT_NOTE = (
    "This request is for a report, which a later step writes from your tool results alone. Research every "
    "part of it: the figures for each period it covers, what the filings say about the causes, and the "
    "events it names. Fetch the figures with get_financials or get_report_facts and each ratio with "
    "calculate_metric, for every period: the report's table can only use those results. When the results "
    "cover the request, do not write the report. Reply with short notes: which parts of the request the "
    "results cover, and what the request itself asks for that you did not find, with no figures. If the "
    "company is not covered or its name is ambiguous, refuse or ask back as above instead."
)
REPORT_FINAL_NOTE = (
    "No more tool calls: the {cap} limit is reached. Reply now with the short notes: which parts of the "
    "request the results cover, and what you did not find."
)
TOOL_ERROR = "Tool error ({name}). Try another tool or answer without it."


LABEL_NOTE = "Label the outcome of your last reply."
REPORT_LABEL_NOTE = (
    "Your last reply is notes on the research for a report that is written next. Label what the research "
    "found: answer or partial when it found evidence for all or some of the request, refuse when it found "
    "none or the company is not covered, clarify when the reply asks which company is meant."
)
Mode = Literal["answer", "report"]


class Label(BaseModel):
    """What the agent's finished reply turned out to be."""

    outcome: Literal["answer", "partial", "refuse", "clarify"] = Field(
        description="answer: it answers all that was asked, or cites filings against what the question "
        "takes for granted (asked why something happened, it shows that the filings have no such event); "
        "a gap it mentions in something the question didn't ask for changes nothing. partial: something "
        "the question asked for is missing, and it gives the rest or related figures. refuse: it gives "
        "nothing from the filings that bears on the question (nothing found, or the company is not "
        "covered). clarify: it asks which of several companies a name means"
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


# A report's limits, checked on a few live reports (task L.9)
REPORT_CAPS = Caps(max_steps=24, max_usd=1.50, max_seconds=480.0, max_tool_calls=60)


@dataclass(frozen=True)
class ToolStep:
    name: str
    args: dict[str, Any]
    ok: bool


@dataclass(frozen=True)
class Step:
    """One thing the agent did, as `stream_answer` reports it: a tool `call`, its `result`, or `writing`
    (it replied with no tool call, and the reply is being checked or the report written)."""

    kind: Literal["call", "result", "writing"]
    id: str = ""
    name: str = ""
    args: dict[str, Any] = field(default_factory=dict)
    ok: bool = True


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
    report: reports.Report | None = None  # report mode: the checked report, `answer` its markdown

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


_KOREAN_WORD = re.compile(r"[가-힣]+")
_ENGLISH_WORD = re.compile(r"[A-Za-z]+")
_SMALL_WORD = re.compile(
    r"\b(?:an?|and|are|about|between|by|compare|did|do|does|for|from|give|had|has|have|how|in|is|it|its|me|of|on"
    r"|or|show|tell|than|that|the|their|to|was|were|what|when|which|who|why|with|write)\b",
    re.IGNORECASE | re.ASCII,
)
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
    # this turn's messages, for `Result.messages`; never checkpointed, since they hold filing text
    turn: NotRequired[Annotated[list[AnyMessage], UntrackedValue]]
    report: NotRequired[dict[str, Any] | None]  # the report as plain data: checkpoints load no own types


class Limits(AgentMiddleware[LeanState]):
    """Steps, spend and time limits with one final answer; the number check (one repair turn, then the
    cut); prompt caching; the tool trace; memory."""

    state_schema = LeanState

    def __init__(
        self,
        model: Any,
        caps: Caps,
        clock: Callable[[], float],
        trace: list[ToolStep],
        registry: Registry,
        mode: Mode = "answer",
    ):
        super().__init__()
        # one turn's tool calls run one at a time, in the model's order: the toolbox numbers new ids as it
        # goes (`expr:N`), so parallel calls could share one. Not `max_concurrency` 1: LangGraph's live
        # `custom` stream holds a worker while it waits, and with only one no tool would ever start
        self.one_tool = threading.Condition()
        self.finished: set[str | None] = set()  # tool call ids
        self.caps, self.clock, self.trace, self.registry = caps, clock, trace, registry
        self.labeller = model.with_structured_output(Label, method="json_schema", include_raw=True)
        self.writer = (
            model.with_structured_output(reports.Draft, method="json_schema", include_raw=True)
            if mode == "report"
            else None
        )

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
            "report": None,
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
            note = REPORT_FINAL_NOTE if self.writer else FINAL_NOTE
            request = request.override(
                messages=[*request.messages, HumanMessage(note.format(cap=cap))],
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
            problems := check(reply.text, self.registry, english=_english(state), question=_question(state))
        ):
            log.info("lean_repair", extra={"fields": {"sentences": len(problems)}})
            update.update(repaired=True, messages=[HumanMessage(repair_note(problems))], jump_to="model")
        return update

    def _repairable(self, state: LeanState, reply: AnyMessage) -> bool:
        """A finished answer (no tool calls, not cut off or refused) before its one repair turn;
        a report's notes are not the answer, and the report has its own repair."""
        return (
            self.writer is None
            and isinstance(reply, AIMessage)
            and not reply.tool_calls
            and not state.get("repaired")
            and reply.response_metadata.get("stop_reason") not in ("max_tokens", "refusal")
        )

    def wrap_tool_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        call = request.tool_call
        reply = next(m for m in reversed(request.state["messages"]) if isinstance(m, AIMessage))
        ids = [c["id"] for c in reply.tool_calls]
        earlier = set(ids[: ids.index(call["id"])])
        with self.one_tool:
            self.one_tool.wait_for(lambda: earlier <= self.finished)
            try:
                result = handler(request)
            finally:
                self.finished.add(call["id"])
                self.one_tool.notify_all()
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
        usd, report = state.get("usd", 0.0), None
        outcome, candidates = "error", []
        earlier = [_plain(m) for m in messages[:start]]
        question = _text(messages[start])
        evidence = [_text(m) for m in messages[start:] if isinstance(m, ToolMessage) and m.status != "error"]
        writing = bool(self.writer and answer and evidence)
        if writing:
            outcome, candidates, cost = self._label(
                [*earlier, HumanMessage(question)], answer, REPORT_LABEL_NOTE
            )
            usd += cost
            writing = outcome in ("answer", "partial")
        if writing:
            written = reports.write(
                self.writer,
                question=question,
                earlier=earlier,
                notes=answer,
                evidence=evidence,
                registry=self.registry,
                english=english,
                language_note=ENGLISH_NOTE if english else "",
            )
            usd += sum(cost_usd(r) for r in written.replies)
            report, removed = written.report, list(written.cut)
            answer = reports.markdown(report, english=english) if report else ""
            stop = stop if report else written.stop
            outcome = _report_outcome(report)
        else:
            problems = check(answer, self.registry, english=english, question=question)
            removed = [p.sentence for p in problems]
            answer = cut(answer, problems, english=english)
            if answer and outcome == "error":  # not labelled yet
                outcome, candidates, cost = self._label([*earlier, HumanMessage(question)], answer)
                usd += cost
            if problems and outcome == "answer":
                outcome = "partial"
        turn = (
            [*messages[start:-1], AIMessage(answer)]
            if isinstance(messages[-1], AIMessage)
            else messages[start:]
        )
        kept: list[AnyMessage] = list(earlier)
        if answer and stop not in NOT_REMEMBERED:
            kept += [HumanMessage(question), AIMessage(answer)]
        kept = kept[-2 * HISTORY_TURNS :]
        return {
            "messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES), *kept],
            "answer": answer,
            "stop": stop,
            "cut_sentences": removed,
            "outcome": outcome,
            "candidates": candidates,
            "usd": usd,
            "turn": turn,
            "report": report.model_dump() if report else None,
        }

    def _label(
        self, asked: list[AnyMessage], answer: str, note: str = LABEL_NOTE
    ) -> tuple[str, list[str], float]:
        """The checked answer's outcome and candidates, and the call's dollars; a failed label is a
        partial, so the answer is kept."""
        try:
            out = self.labeller.invoke([*asked, AIMessage(answer), HumanMessage(note)])
        except anthropic.APIError as e:
            log.error("lean_label_error", extra={"fields": {"error": type(e).__name__}})
            return "partial", [], 0.0
        label, usd = out["parsed"], cost_usd(out["raw"])
        if label is None:
            log.warning("lean_label_unread", extra={"fields": {"error": type(out["parsing_error"]).__name__}})
            return "partial", [], usd
        return label.outcome, label.candidates, usd


def _report_outcome(report: reports.Report | None) -> Outcome:
    if report is None:
        return "error"
    if report.empty:
        return "refuse"
    return "partial" if report.missing or report.removed else "answer"


def _text(message: AnyMessage) -> str:
    return message.text if isinstance(message.content, list) else str(message.content)


def _plain(message: AnyMessage) -> AnyMessage:
    """A remembered message as a fresh plain one (no ids, tool calls or usage carried over)."""
    cls = AIMessage if isinstance(message, AIMessage) else HumanMessage
    return cls(_text(message))


def _question(state: Any) -> str:
    return _text(state["messages"][state["turn_start"]])


def _english(state: Any) -> bool:
    """Whether this turn's question is in English, whatever the earlier turns were."""
    return in_english(_question(state))


def in_english(text: str) -> bool:
    """Whether a question's sentence is English: no Hangul, or Hangul names and terms inside an English
    sentence (two of its small words, and no fewer English words than Korean ones). The reranker's
    `text_language` calls any Hangul Korean, which its cutoffs need (ADR 0055). Known limit: a Korean
    question quoting a long English sentence reads as English."""
    korean = _KOREAN_WORD.findall(text)
    if not korean:
        return True
    return len(_SMALL_WORD.findall(text)) >= 2 and len(_ENGLISH_WORD.findall(text)) >= len(korean)


@dynamic_prompt
def system_prompt(request: ModelRequest) -> str:
    """The prompt, with the reply language spelled out for an English question."""
    return f"{PROMPT}\n\n{ENGLISH_NOTE}" if _english(request.state) else PROMPT


@dynamic_prompt
def report_system_prompt(request: ModelRequest) -> str:
    """The same prompt for a report's research, which ends in notes."""
    notes = [PROMPT, *([ENGLISH_NOTE] if _english(request.state) else []), REPORT_NOTE]
    return "\n\n".join(notes)


def build_agent(
    model: Any,
    toolbox: Any,
    caps: Caps,
    trace: list[ToolStep],
    clock: Callable[[], float],
    checkpointer: BaseCheckpointSaver | None,
    mode: Mode = "answer",
) -> Any:
    def on_error(e: Exception, request: Any) -> str:
        log.error("lean_tool_error", exc_info=e, extra={"fields": {"tool": request.tool_call["name"]}})
        return TOOL_ERROR.format(name=type(e).__name__)

    return create_agent(
        model,
        lean_tools(toolbox),
        middleware=[
            report_system_prompt if mode == "report" else system_prompt,
            Limits(model, caps, clock, trace, toolbox.registry, mode),
            ToolCallLimitMiddleware(run_limit=caps.max_tool_calls, exit_behavior="continue"),
            ToolErrorMiddleware(on_error=on_error),
        ],
        checkpointer=checkpointer,
    )


def _steps(update: dict[str, Any], capped: bool) -> Iterator[Step]:
    """The steps in one `updates` part: {node: its state update, or several}."""
    for node, change in update.items():
        for part in change if isinstance(change, list | tuple) else [change]:
            for m in (part or {}).get("messages", ()):
                if isinstance(m, ToolMessage):
                    yield Step("result", m.tool_call_id, m.name or "", ok=m.status != "error")
                elif node == "model" and isinstance(m, AIMessage):
                    if m.tool_calls and not capped:  # past a limit its calls never run
                        yield from (Step("call", c["id"] or "", c["name"], c["args"]) for c in m.tool_calls)
                    else:
                        yield Step("writing")


def stream_answer(
    question: str,
    *,
    model: Any,
    toolbox: Any,
    memory: BaseCheckpointSaver | None = None,
    thread_id: str | None = None,
    history: Sequence[tuple[str, str]] = (),
    caps: Caps | None = None,
    clock: Callable[[], float] = time.monotonic,
    mode: Mode = "answer",
    callbacks: Sequence[BaseCallbackHandler] = (),
) -> Iterator[Step | SearchTrace | Result]:
    """One question through the agent within its limits. With `memory` and `thread_id` the question
    joins that conversation; the toolbox is this turn's (its registry holds every id the tools returned).
    `history` is earlier (role, text) turns to put before the question (the eval's recorded follow-ups).
    `mode="report"` returns a report (`Result.report`) within `REPORT_CAPS`; give it
    `new_model(mode="report")`, whose replies have room for one.

    Yields each step as it happens (between a filing search's call and its result, its `SearchTrace` each
    time it moves on), then the `Result`. Closing it early stops the agent before its next
    step and leaves the thread as it was."""
    if thread_id is not None and memory is None:
        raise ValueError("a thread_id needs memory, the checkpointer that keeps threads")
    caps = caps or (REPORT_CAPS if mode == "report" else Caps())
    start = clock()
    trace: list[ToolStep] = []
    app = build_agent(model, toolbox, caps, trace, clock, memory or new_checkpointer(), mode)
    thread = thread_id or uuid.uuid4().hex
    config: dict[str, Any] = {
        # several supersteps a model call (middleware, model, tools), and room: the step limit stops first
        "recursion_limit": 8 * caps.max_steps + 10,
        "configurable": {"thread_id": thread},
        "callbacks": [*tracing.langchain_callbacks(), *callbacks],
        "metadata": {"langfuse_session_id": thread, "langfuse_tags": ["v2", mode]},
    }
    earlier = [AIMessage(text) if role == "assistant" else HumanMessage(text) for role, text in history]
    before = app.get_state(config).values.get("messages", []) if memory else []
    out: dict[str, Any] = {}
    try:
        stream = app.stream(
            {"messages": [*earlier, HumanMessage(question)]},
            config=config,
            durability="exit",
            stream_mode=["updates", "values", "custom"],
            version="v2",
        )
        with closing(stream):
            for part in stream:
                if part["type"] == "values":
                    out = part["data"]
                elif part["type"] == "custom":
                    yield part["data"]  # only `trace.stream` writes there
                else:
                    yield from _steps(part["data"], capped=bool(out.get("cap")))
    except (
        BaseException
    ):  # an interrupt or an early close too: LangGraph saves the unfinished turn, filing text included
        if memory:
            memory.delete_thread(thread)
            if before:
                app.update_state(config, {"messages": before}, as_node="Limits.after_agent")
        raise
    yield Result(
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
        report=reports.Report(**out["report"]) if out.get("report") else None,
    )


def answer(question: str, **kwargs: Any) -> Result:
    """`stream_answer`'s result, without its steps; same arguments."""
    *_, result = stream_answer(question, **kwargs)
    assert isinstance(result, Result)
    return result


def new_model(api_key: str | None = None, *, mode: Mode = "answer") -> Any:
    """Claude Sonnet 5.5 as `SPEC` sets it, with longer replies for a report; the key comes from
    ANTHROPIC_API_KEY unless given."""
    from langchain_anthropic import ChatAnthropic

    keys = {"api_key": api_key} if api_key else {}
    return ChatAnthropic(
        model=SPEC.model,
        max_tokens=REPORT_MAX_TOKENS if mode == "report" else SPEC.max_tokens,
        effort=SPEC.effort,
        timeout=REPORT_CALL_SECONDS if mode == "report" else CALL_SECONDS,
        max_retries=MAX_RETRIES,
        **keys,
    )
