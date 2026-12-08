"""Langfuse traces (task 6a.16, ADR 0045): one trace per question, a span per graph node, a generation
per model call.

    from backend import tracing
    with tracing.observe("search-filings", as_type="retriever") as obs:
        ...
        obs.update(output={...})

A question's trace (`backend.agent.graph.answer_question`):

    answer-question (chain)          input: the question · output: the visitor's text
    ├── understand-question          metadata: outcome, reason, spend, seconds, run record
    │   └── call-understand (generation: model, tokens incl. cache reads and writes, cost, latency)
    ├── search-filings (retriever)   output: the passages' source ids and rerank scores
    ├── generate-answer
    │   └── call-generate
    └── verify-answer
        └── call-verify

The lean agent (`backend.lean.agent`, task L.3a) is traced by Langfuse's LangChain callback handler
instead (`langchain_callbacks`): a span per graph node and middleware hook, a generation per model call
with its cost, a tool observation per call; only the on/off switch below is shared, and the rule that an
error is its type name.

A thread is a Langfuse session (`session_id` = the thread id). Cache hits on the fixed prompt part show
as `cache_read_input_tokens` on each generation.

**The switch.** Tracing runs only with `LANGFUSE_TRACING_ENABLED=true` written out (the SDK's own
default is on; ours is off) and both keys set. The test suite forces it off (`tests/conftest.py`). With
the flag on and a key missing, a warning is logged and nothing is traced; the API refuses to start
instead (`backend.api.app.check_tracing`).

**What a trace holds** (ADR 0045 decision 3): the question, the prompts and passages each model saw
(public filings and our own prompt files), its structured reply, source ids, model ids, prompt hashes,
tokens, cost, latency, outcome and the run record. Never keys or request headers: nothing here reads
them, and errors are recorded by type name only, since a provider's error text can echo a key. An
exception passing through an observation is caught before OpenTelemetry sees it, so no message or
stack trace is attached either.

**Never in the way.** A trace that can't be started or updated is logged and skipped; the question
goes on. Spans leave in the background; the CLI calls `flush()` before it exits, and the SDK's exit
hook flushes anything else.

Model calls are traced from `backend.llm.call`, so this module sits beside both layers rather than in
`backend/agent/`.

Sources (Langfuse Python SDK 5.2.0, checked against the installed package):
`start_as_current_observation`, `as_type`, `update`, `propagate_attributes`, flush,
https://langfuse.com/docs/observability/sdk/instrumentation; `usage_details` and `cost_details` keys,
https://langfuse.com/docs/observability/features/token-and-cost-tracking; names, root input/output and
sessions, https://langfuse.com/docs/observability/best-practices; `should_export_span`,
https://langfuse.com/docs/observability/sdk/advanced-features; `LANGFUSE_TRACING_ENABLED` and the
metadata encoding, https://langfuse.com/docs/observability/sdk/upgrade-path/python-v4-to-v5
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from functools import cache
from typing import Any

log = logging.getLogger("tracing")

FLAG = "LANGFUSE_TRACING_ENABLED"
KEYS = ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY")


def enabled() -> bool:
    """Tracing is on only when the flag says `true` (any case); unset, empty or anything else is off."""
    return os.environ.get(FLAG, "").strip().lower() == "true"


@cache
def client() -> Any | None:
    """The process's Langfuse client, or None when tracing is off or can't start."""
    if not enabled():
        return None
    missing = [k for k in KEYS if not os.environ.get(k)]
    if missing:
        log.warning("tracing_disabled", extra={"fields": {"reason": "missing keys", "missing": missing}})
        return None
    try:
        return make_client()  # keys, base URL and environment from the LANGFUSE_* variables
    except Exception as exc:  # a broken install or config must not stop a question
        log.warning("tracing_disabled", extra={"fields": {"reason": type(exc).__name__}})
        return None


def make_client(**overrides: Any) -> Any:
    """A Langfuse client that exports only our own observations. The Anthropic SDK (2.14) emits a GenAI
    span for every request, which Langfuse's default filter would export too: it would count each call's
    cost twice and add the account's organization and workspace ids. Our generations already carry the
    model, tokens and cost."""
    from langfuse import Langfuse
    from langfuse.span_filter import is_langfuse_span

    return Langfuse(tracing_enabled=True, should_export_span=is_langfuse_span, **overrides)


@cache
def _run_record() -> dict[str, Any]:
    """The run record, once per process (a CLI question or an eval run)."""
    from backend.llm.record import run_record

    return run_record()


def run_record() -> dict[str, Any]:
    try:
        return _run_record()
    except Exception as exc:
        log.warning("trace_failed", extra={"fields": {"step": "run_record", "error": type(exc).__name__}})
        return {}


class Observation:
    """An open observation, or nothing when tracing is off; updates never raise."""

    def __init__(self, obs: Any | None = None):
        self._obs = obs

    def update(self, **fields: Any) -> None:
        if self._obs is None:
            return
        try:
            self._obs.update(**fields)
        except Exception as exc:
            log.warning("trace_failed", extra={"fields": {"step": "update", "error": type(exc).__name__}})


def _is_pause(exc: BaseException) -> bool:
    """LangGraph's interrupt (an ask-back) passes through a node as an exception; it isn't a failure."""
    from langgraph.errors import GraphBubbleUp

    return isinstance(exc, GraphBubbleUp)


@contextmanager
def observe(
    name: str,
    *,
    as_type: str = "span",
    session_id: str | None = None,
    trace_name: str | None = None,
    tags: list[str] | None = None,
    **fields,
) -> Iterator[Observation]:
    """An observation nested under the current one; `session_id`, `trace_name` and `tags` (on a root) apply to
    every observation beneath it. An exception is recorded by type name and raised again unchanged."""
    lf = client()
    stack = ExitStack()
    obs = Observation()
    if lf is not None:
        try:
            obs = Observation(
                stack.enter_context(lf.start_as_current_observation(name=name, as_type=as_type, **fields))
            )
            if session_id or trace_name:
                from langfuse import propagate_attributes

                stack.enter_context(
                    propagate_attributes(session_id=session_id, trace_name=trace_name, tags=tags)
                )
        except Exception as exc:
            log.warning("trace_failed", extra={"fields": {"step": name, "error": type(exc).__name__}})
            _close(stack, name)
            stack, obs = ExitStack(), Observation()
    error: BaseException | None = None
    try:
        yield obs
    except BaseException as exc:  # recorded here, so OpenTelemetry never attaches its message
        error = exc
        if _is_pause(exc):
            obs.update(status_message="paused for the visitor's reply")
        else:
            obs.update(level="ERROR", status_message=type(exc).__name__)
    _close(stack, name)
    if error is not None:
        raise error


def _close(stack: ExitStack, name: str) -> None:
    try:
        stack.close()
    except Exception as exc:
        log.warning("trace_failed", extra={"fields": {"step": name, "error": type(exc).__name__}})


def _callback_handler(**kwargs: Any) -> Any:
    from langfuse.langchain import CallbackHandler

    class TypeNameOnly(CallbackHandler):
        """Langfuse's handler records an error's text, which can carry a password or key: it is given the
        type's name instead."""

        def on_chain_error(self, error: BaseException, **kw: Any) -> None:
            super().on_chain_error(_type_name(error), **kw)

        def on_tool_error(self, error: BaseException, **kw: Any) -> None:
            super().on_tool_error(_type_name(error), **kw)

        def on_llm_error(self, error: BaseException, **kw: Any) -> None:
            super().on_llm_error(_type_name(error), **kw)

        def on_retriever_error(self, error: BaseException, **kw: Any) -> None:
            super().on_retriever_error(_type_name(error), **kw)

    return TypeNameOnly(**kwargs)  # uses the client `client()` made (the SDK keeps one per key)


def _type_name(error: BaseException) -> BaseException:
    return error if _is_pause(error) else RuntimeError(type(error).__name__)


def langchain_callbacks() -> list[Any]:
    """Langfuse's LangChain callback handler for an agent's config (the lean agent, task L.3a), or
    nothing when tracing is off or the handler can't start."""
    if client() is None:
        return []
    try:
        return [_callback_handler()]
    except Exception as exc:
        log.warning("trace_failed", extra={"fields": {"step": "callbacks", "error": type(exc).__name__}})
        return []


def flush() -> None:
    """Send what is buffered (short-lived processes: the CLI)."""
    lf = client()
    if lf is None:
        return
    try:
        lf.flush()
    except Exception as exc:
        log.warning("trace_failed", extra={"fields": {"step": "flush", "error": type(exc).__name__}})
