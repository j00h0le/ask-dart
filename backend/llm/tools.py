"""Tool calling on both providers from one definition (task 6b.4; ADR 0061 decisions 2, 3 and 5).

A research loop (task 6b.8) drives it one turn at a time:

    from backend.llm.tools import Tool, ToolConversation, ToolResult, ToolSet, call_tools
    tools = ToolSet((Tool("search_filings", "...", SearchInput), ...))   # fixed order: it is cached
    conversation = ToolConversation(as_data("question", sub_question))
    result = call_tools(ROLES["research"], prompt=..., tools=tools, conversation=conversation,
                        providers=providers, budgets=[question, run_budget])
    turn = result.output                  # a ToolTurn: validated calls, or a text ending
    results = turn.error_results()        # invalid inputs go back to the model as tool errors
    results += [ToolResult(c.id, as_data("passages", run(c.input))) for c in turn.calls if c.valid]
    conversation.add_results(results)     # every call answered, in one message

- **Definitions.** A `Tool`'s input is a `StrictOutput` model (the same subset both providers enforce,
  `check_schema`); it becomes Anthropic's strict tool and OpenAI's strict function. The `ToolSet`'s order
  is fixed, so the tool definitions stay byte-identical in the cached prefix (tools, then the system
  block).
- **Model-written inputs are untrusted.** Every call is validated in code against its tool's model before
  anything runs, whatever the provider promised: an unknown tool, input that isn't JSON or fails the
  model, is a `ToolCall` with `error` set and no `input`, counted per role in every budget
  (`invalid_tool_inputs`). The error names fields and error types, never the values sent. Values the
  types can't check (lengths, formats, ranges) are each tool's own job. Tool results carry filing text:
  wrap them with `as_data`.
- **Retries, deadlines, reservations, charging, logs and traces** are `call`'s (`run_tries`).
- **Fallback switches a whole loop** (decision 2): a fresh conversation may fall back on its first turn
  and stays on whichever provider answered; once it has turns, a failure raises `LLMUnavailable` and the
  loop restarts its sub-question with `conversation.restart_on(role.fallback.provider)`. A failed turn
  leaves the conversation as it was.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

import anthropic
import openai
from pydantic import ValidationError

from backend.llm.call import (
    Budget,
    CallResult,
    Plan,
    Provider,
    StrictOutput,
    _schema_problem,
    check_schema,
    role_plan,
    run_tries,
)
from backend.llm.prompts import Prompt
from backend.llm.settings import RoleSpec

_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")  # what both providers accept as a tool name


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input: type[StrictOutput]

    def __post_init__(self) -> None:
        if not _NAME.fullmatch(self.name):
            raise ValueError(f"tool name must be 1-64 of A-Z a-z 0-9 _ -, got {self.name!r}")
        check_schema(self.input)

    def anthropic_param(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": anthropic.transform_schema(self.input),
            "strict": True,
        }

    def openai_param(self) -> dict[str, Any]:
        strict = openai.pydantic_function_tool(self.input, name=self.name, description=self.description)
        return {
            "type": "function",
            "name": self.name,
            "description": self.description,
            "parameters": strict["function"]["parameters"],
            "strict": True,
        }


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: StrictOutput | None  # validated; None when invalid
    error: str | None = None  # why it is invalid, without the values sent

    @property
    def valid(self) -> bool:
        return self.error is None


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    content: str
    is_error: bool = False


@dataclass(frozen=True)
class ToolTurn:
    """What one turn returned: its calls (valid and invalid), any text, and the provider's own items for
    the history (thinking or encrypted reasoning included: they must go back unchanged)."""

    calls: list[ToolCall]
    text: str
    ended: bool  # no calls: the model answered in text and the loop is done
    history: list[dict[str, Any]] = field(repr=False)

    @property
    def invalid(self) -> int:
        return sum(not c.valid for c in self.calls)

    def error_results(self) -> list[ToolResult]:
        return [ToolResult(c.id, c.error or "", is_error=True) for c in self.calls if not c.valid]

    def trace(self) -> dict[str, Any]:
        """For the Langfuse generation: calls and text, not the provider items."""
        return {
            "calls": [
                {"id": c.id, "name": c.name, "input": c.input.model_dump(mode="json")}
                if c.input is not None
                else {"id": c.id, "name": c.name, "error": c.error}
                for c in self.calls
            ],
            "text": self.text,
            "invalid": self.invalid,
        }


class ToolSet:
    """Tools in a fixed order, read from either provider's reply."""

    def __init__(self, tools: Iterable[Tool]):
        self.tools = tuple(tools)
        names = [t.name for t in self.tools]
        if dupes := sorted({n for n in names if names.count(n) > 1}):
            raise ValueError(f"two tools share a name: {', '.join(dupes)}")
        self._by_name = {t.name: t for t in self.tools}

    @cached_property
    def _anthropic(self) -> list[dict[str, Any]]:
        return [t.anthropic_param() for t in self.tools]

    @cached_property
    def _openai(self) -> list[dict[str, Any]]:
        return [t.openai_param() for t in self.tools]

    def anthropic(self) -> list[dict[str, Any]]:
        return self._anthropic

    def openai(self) -> list[dict[str, Any]]:
        return self._openai

    @cached_property
    def sha256(self) -> str:
        """Of both providers' definitions, for the trace: a changed tool changes the system."""
        body = json.dumps([self._anthropic, self._openai], ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(body.encode()).hexdigest()

    @cached_property
    def size_chars(self) -> int:
        return len(json.dumps(self._anthropic, ensure_ascii=False))

    def validate(self, call_id: str, name: str, raw: Any) -> ToolCall:
        """A model-written call checked in code: the tool exists, the input is JSON and fits the model."""
        tool = self._by_name.get(name)
        if tool is None:
            known = ", ".join(self._by_name)
            return ToolCall(call_id, name, None, f"unknown tool {name[:64]!r}; the tools are: {known}")
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except json.JSONDecodeError:
                return ToolCall(call_id, name, None, f"{name}: the arguments are not valid JSON")
        try:
            return ToolCall(call_id, name, tool.input.model_validate(raw))
        except ValidationError as exc:
            return ToolCall(call_id, name, None, f"{name}: {_schema_problem(exc)}")

    def read_anthropic(self, content: Sequence[Any]) -> ToolTurn:
        blocks = [b.model_dump(mode="json", exclude_none=True) for b in content]
        calls = [self.validate(b["id"], b["name"], b.get("input")) for b in blocks if b["type"] == "tool_use"]
        text = "".join(b["text"] for b in blocks if b["type"] == "text")
        return ToolTurn(calls, text, not calls, [{"role": "assistant", "content": blocks}])

    def read_openai(self, output: Sequence[Any]) -> ToolTurn:
        items = [i.model_dump(mode="json", exclude_none=True) for i in output]
        calls = [
            self.validate(i["call_id"], i["name"], i["arguments"])
            for i in items
            if i["type"] == "function_call"
        ]
        text = "".join(
            part.get("text", "")
            for i in items
            if i["type"] == "message"
            for part in i.get("content", [])
            if part.get("type") == "output_text"
        )
        return ToolTurn(calls, text, not calls, items)


NO_REPLY = "(no reply)"  # what an ended turn with no text says when a note follows it


class ToolConversation:
    """One loop's history on one provider. Not shared between threads: each loop has its own."""

    def __init__(self, user: str, provider: str | None = None):
        self.user = user  # the opening message, already wrapped with `as_data`
        self.provider = provider  # bound on the first turn, or pinned by `restart_on`
        self.history: list[dict[str, Any]] = []
        self.turns = 0
        self._open: list[str] = []  # call ids waiting for results

    def anthropic_messages(self) -> list[dict[str, Any]]:
        return [{"role": "user", "content": self.user}, *self.history]

    def openai_input(self) -> list[dict[str, Any]]:
        return [{"role": "user", "content": self.user}, *self.history]

    @property
    def pending(self) -> bool:
        return bool(self._open)

    def size_chars(self) -> int:
        return len(self.user) + len(json.dumps(self.history, ensure_ascii=False))

    def record(self, turn: ToolTurn, *, provider: str) -> None:
        if self.provider is not None and provider != self.provider:
            raise ValueError(f"this loop runs on {self.provider}; a turn from {provider} can't join it")
        self.provider = provider
        self.history.extend(turn.history)
        self.turns += 1
        self._open = [c.id for c in turn.calls]

    def add_results(self, results: Sequence[ToolResult]) -> None:
        """Answer every call of the last turn, valid or not, in one message."""
        if not self.turns:
            raise ValueError("no turn to answer yet")
        if sorted(r.call_id for r in results) != sorted(self._open):
            raise ValueError("results must answer each call of the last turn exactly once")
        if self.provider == "anthropic":
            self.history.append({"role": "user", "content": [_anthropic_result(r) for r in results]})
        else:
            self.history.extend(
                {
                    "type": "function_call_output",
                    "call_id": r.call_id,
                    "output": f"Error: {r.content}" if r.is_error else r.content,
                }
                for r in results
            )
        self._open = []

    def add_note(self, text: str) -> None:
        """A message of code's own after a turn that ended in text (the evidence check's retry, task 6b.9):
        the next turn reads it as the user's. Never filing text."""
        if not self.turns or self._open:
            raise ValueError("a note follows a turn that ended, with no call waiting for its result")
        last = self.history[-1] if self.history else {}
        if self.provider == "anthropic":
            # an ended turn may hold no text (an empty or thinking-only reply), which the API refuses as a
            # past assistant message: give it a placeholder text block, its other blocks unchanged
            blocks = last.get("content") if last.get("role") == "assistant" else None
            if isinstance(blocks, list) and not any(
                b.get("type") == "text" and b.get("text", "").strip() for b in blocks
            ):
                last["content"] = [*blocks, {"type": "text", "text": NO_REPLY}]
        elif last.get("type") == "reasoning" or not self.history:
            # a reasoning item must be followed by the item it produced
            self.history.append({"role": "assistant", "content": NO_REPLY})
        self.history.append({"role": "user", "content": text})

    def restart_on(self, provider: str) -> ToolConversation:
        """The same opening message, pinned to `provider`, with no turns (a whole-loop fallback)."""
        return ToolConversation(self.user, provider)


def _anthropic_result(r: ToolResult) -> dict[str, Any]:
    block: dict[str, Any] = {"type": "tool_result", "tool_use_id": r.call_id, "content": r.content}
    if r.is_error:
        block["is_error"] = True
    return block


def _plan(role: RoleSpec, conversation: ToolConversation) -> Plan:
    """A fresh loop may fall back on its first turn; a bound or pinned loop runs on its provider only."""
    if conversation.pending:
        raise ValueError("answer the last turn's calls (add_results) before the next turn")
    plan = role_plan(role)
    if conversation.provider is None:  # set by every recorded turn, so this loop is fresh
        return plan
    pinned = [(spec, fb) for spec, fb in plan if spec.provider == conversation.provider]
    if not pinned:
        raise ValueError(f"{role.name} has no model on {conversation.provider}")
    return pinned[:1]


def call_tools(
    role: RoleSpec,
    *,
    prompt: Prompt,
    tools: ToolSet,
    conversation: ToolConversation,
    providers: Mapping[str, Provider],
    budgets: Sequence[Budget],
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> CallResult[ToolTurn]:
    """One tool-calling turn of `conversation`; on success the turn joins it, invalid inputs counted."""
    result = run_tries(
        role,
        plan=_plan(role, conversation),
        complete=lambda provider, spec, left: provider.complete_tools(
            spec, prompt.system, tools, conversation, left
        ),
        prompt=prompt,
        prompt_chars=len(prompt.system) + tools.size_chars + conversation.size_chars(),
        trace_input=[
            {"role": "system", "content": prompt.system},
            {"role": "user", "content": conversation.user},
        ],
        trace_metadata={"tools_sha256": tools.sha256, "turn": conversation.turns + 1},
        providers=providers,
        budgets=budgets,
        clock=clock,
        sleep=sleep,
    )
    conversation.record(result.output, provider=result.provider)
    for budget in budgets:
        budget.count_invalid(role.name, result.output.invalid)
    return result
