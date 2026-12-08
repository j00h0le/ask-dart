"""One model call per role, with a deadline, limited retries, a fallback and spend caps (task 6a.1);
tool-calling turns run through the same engine (`backend.llm.tools.call_tools`, task 6b.4).

Every LLM call in the pipeline goes through `call` (SPEC §10.3 "Model calls"; ADR 0029, 0044, 0046):

    from backend.llm.call import Budget, call, providers_from_env
    from backend.llm.prompts import as_data, load_prompt
    from backend.llm.settings import ROLES, QUESTION_MAX_USD, QUESTION_MAX_SECONDS
    question = Budget("question", QUESTION_MAX_USD, QUESTION_MAX_SECONDS)
    result = call(ROLES["understand"], prompt=load_prompt(PROMPTS / "understand.md"),
                  user=as_data("question", q), schema=QueryForm, budgets=[question, run_budget],
                  providers=providers_from_env())
    result.output         # a validated QueryForm
    result.cost_usd, result.latency_s, result.model, result.served_model, result.fallback_used

What happens on a call:
- **Prompt.** The fixed part is a `Prompt` (a file plus the data rule), sent first so it caches; the
  changing part (`user`) carries the question and passages, wrapped with `as_data`.
- **Schema.** The reply must validate against a Pydantic model (`StrictOutput`: no extra fields, every
  field required, no open dicts or field constraints: the subset both providers enforce, ADR 0044
  decision 7). Each provider is asked to enforce the schema; a reply that still fails it, or is cut off
  at `max_tokens`, is a `SchemaError`, never parsed by hand.
- **Retries.** Up to three tries per model, retrying only errors that can pass (408, 429, 5xx, a dropped
  connection), after the provider's `retry-after` or a short backoff, and only while the role's deadline
  holds. The SDKs' own retries are off (ADR 0046). Each try's timeout is the time left; httpx applies it
  per phase (connect, each read), not as a total, so a response that keeps trickling can run past it.
  The hard stop for a whole question is the graph's (task 6a.8), which cancels it at the time cap.
  A try that times out is not retried.
- **Fallback.** After the primary's tries fail, on a timeout, a refusal or a schema failure, the role's
  fallback (another provider) runs with its own deadline and the same retry rules, inside the question's
  time cap. Roles without one (the judge) fail.
- **Stops.** Billing, credit, spending-limit and authentication errors, and a budget at its cap, raise
  `LLMStop`: the question or the run stops and is saved as partial. They never switch to the fallback.
  A 400 or 404 is our bug: `LLMRequestError`, neither retried nor sent to the fallback. Every error
  `call` raises carries the call's `cost_usd` and `attempts` so far.
- **Spend.** At least one budget is required. Before each try, every budget reserves the most the try
  could cost on the model called (`reserve_usd`: the whole prompt at the cache-write price, at the
  long-prompt rate past its threshold, plus `max_tokens` at the output price; ADR 0061 decision 5).
  A try that doesn't fit waits for tries in flight to settle, and stops the call (`BudgetExceeded`)
  only if it still doesn't fit with nothing in flight. After the try, its actual cost replaces the
  reservation (a refusal and a schema failure are charged too), so parallel branches never jointly
  pass a cap. A try that times out may still be billed by the provider and isn't counted (its usage
  never arrives). Every call, failed ones included, is counted per role, with fallbacks and failures
  apart; tool turns also count the invalid tool inputs they returned.
- **Cancel.** `Budget.cancel()` (the question was abandoned) is checked before each try, retry and
  fallback, and wakes a try waiting for room: the call raises `Cancelled`. A try already in flight
  runs at most to its deadline (ADR 0061 decision 3: the sync clients stay).
- **Logs.** `llm_retry` (info), `llm_fallback` (warning), `llm_stop` (error) and one `llm_call` per call
  (info; a failed one a warning with `failed`, the error and its message cut to 300 characters) as
  structured fields: role, provider, model, tries, cost, latency. Prompt text and replies are
  never logged: a schema error names the failing fields and error types, not their values.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from typing import TYPE_CHECKING, Any, Protocol

import anthropic
import openai
from pydantic import BaseModel, ConfigDict, ValidationError

from backend import tracing
from backend.llm.prompts import Prompt
from backend.llm.settings import API_KEYS, VOYAGE_USD_PER_M, ModelSpec, RoleSpec

if TYPE_CHECKING:
    from backend.llm.tools import ToolConversation, ToolSet, ToolTurn

log = logging.getLogger(__name__)

MAX_TRIES = 3  # per model (ADR 0044 decision 5: the SDK default of max_retries=2, counted here, ADR 0046)
BACKOFF_S = (0.5, 1.0)  # wait before the 2nd and later tries when the provider gives no retry-after
MIN_TRY_S = 1.0  # don't start a try with less time than this left
MAX_LOG_DETAIL = 300  # characters of an error message a log line keeps


class StrictOutput(BaseModel):
    """Base for every schema a model fills: no extra fields; declare every field without a default."""

    model_config = ConfigDict(extra="forbid")


@dataclass(frozen=True)
class Usage:
    input_tokens: int  # uncached input
    output_tokens: int  # thinking / reasoning included
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


@dataclass(frozen=True)
class Reply[T]:
    """What a provider returns for one successful try."""

    parsed: T
    usage: Usage
    served_model: str  # the model the API reports serving


@dataclass(frozen=True)
class CallResult[T]:
    output: T
    role: str
    provider: str
    model: str  # the id we asked for
    served_model: str
    fallback_used: bool
    attempts: int  # tries across primary and fallback
    usage: Usage  # of the try that answered
    cost_usd: float  # of every try in this call, failed ones included
    latency_s: float  # the whole call, retries and fallback included
    prompt: str  # prompt file name
    prompt_sha256: str


# ---------------------------------------------------------------- errors a provider raises for one try


class ProviderError(Exception):
    def __init__(self, message: str, *, usage: Usage | None = None, retry_after: float | None = None):
        super().__init__(message)
        self.usage = usage  # set when the try returned (and billed) tokens
        self.retry_after = retry_after


class Transient(ProviderError):
    """Can pass: rate limit, overload, server error, dropped connection. Retried."""


class TimedOut(ProviderError):
    """The try used the time it was given. Not retried: the deadline is spent."""


class Refusal(ProviderError):
    """The model declined. Not retried; goes to the fallback."""


class SchemaError(ProviderError):
    """The reply failed the schema or was cut off. Not retried; goes to the fallback."""


class BillingOrAuth(ProviderError):
    """Out of credit, over a spending limit, or a bad key. Stops; never falls back."""


class BadRequest(ProviderError):
    """Our request is wrong (400, 404). Neither retried nor sent to the fallback."""


# ---------------------------------------------------------------- errors `call` raises


class LLMError(Exception):
    """Base for every error `call` raises; `cost_usd` and `attempts` are the call's so far."""

    cost_usd: float = 0.0
    attempts: int = 0


class LLMStop(LLMError):
    """Stop the question or the run and save what exists as partial (ADR 0044 decisions 4 and 6)."""


class BudgetExceeded(LLMStop):
    """A spend or time cap was reached: `label` names the budget, `kind` the cap ("spend", "time" or
    "voyage"), so a research loop's own cap can be told from the question's (task 6b.8)."""

    def __init__(self, message: str, *, label: str = "", kind: str = "") -> None:
        super().__init__(message)
        self.label, self.kind = label, kind


class Cancelled(LLMStop):
    """The question was cancelled (`Budget.cancel`): no further try starts."""


class LLMRequestError(LLMError):
    """The request itself was rejected (a bug to fix, not an outage)."""


class LLMUnavailable(LLMError):
    """Primary and fallback both failed; the graph goes to its best-effort step (ADR 0029)."""

    def __init__(self, role: str, failures: list[tuple[str, ProviderError]]):
        self.role = role
        self.failures = failures
        detail = "; ".join(f"{who}: {type(err).__name__}: {err}" for who, err in failures)
        super().__init__(f"{role}: no model answered ({detail})")


# ---------------------------------------------------------------- budgets


# One lock for every budget: a try reserves on all its budgets at once, so no thread ever holds one
# budget's reservation while waiting on another's (no deadlock), and waiters wake on any settlement.
_LEDGER = threading.Condition()
WAIT_POLL_S = 0.5  # a try waiting for room re-checks time caps at least this often


@dataclass
class Budget:
    """A spend cap (and optionally a time cap) for one question or one eval run, plus its ledger.
    Safe to share between threads (6b runs sub-questions in parallel): reservations, charges and
    counters change under one lock (ADR 0061 decisions 3 and 5)."""

    label: str
    max_usd: float
    max_seconds: float | None = None
    clock: Callable[[], float] = time.monotonic
    max_voyage_tokens: int | None = None  # reranking tokens, capped apart from the model spend
    voyage_tokens: int = 0
    spent_usd: float = 0.0
    reserved_usd: float = 0.0  # held by tries in flight
    in_flight: int = 0
    cancelled: bool = False
    by_provider: dict[str, float] = field(default_factory=dict)
    calls: Counter[str] = field(default_factory=Counter)
    fallbacks: Counter[str] = field(default_factory=Counter)
    failures: Counter[str] = field(default_factory=Counter)
    invalid_tool_inputs: Counter[str] = field(default_factory=Counter)
    on_charge: Callable[[float], None] | None = None  # told each try's cost as it ends (the API's daily cap)
    started: float = field(init=False)

    def __post_init__(self) -> None:
        self.started = self.clock()

    def remaining_seconds(self) -> float | None:
        if self.max_seconds is None:
            return None
        return self.max_seconds - (self.clock() - self.started)

    def check(self, *, voyage: bool = False) -> None:
        """Raise on a cancel, the spend cap or the time cap; with `voyage` (a search, the only thing that
        spends Voyage tokens), on the Voyage cap too. A model call never stops on the Voyage cap, so a
        question whose searches used it up still writes its answer (task 6b.11)."""
        if self.cancelled:
            raise Cancelled(f"{self.label} cancelled")
        if self.spent_usd >= self.max_usd:
            raise BudgetExceeded(
                f"{self.label} spend cap ${self.max_usd:g} reached (${self.spent_usd:.4f})",
                label=self.label,
                kind="spend",
            )
        left = self.remaining_seconds()
        if left is not None and left <= 0:
            raise BudgetExceeded(
                f"{self.label} time cap {self.max_seconds:g} s reached", label=self.label, kind="time"
            )
        if voyage and self.max_voyage_tokens is not None and self.voyage_tokens >= self.max_voyage_tokens:
            raise BudgetExceeded(
                f"{self.label} Voyage cap of {self.max_voyage_tokens:,} tokens reached",
                label=self.label,
                kind="voyage",
            )

    def limit_seconds(self, seconds: float) -> None:
        """Lower the time cap, never raise it (the agent's simple route, task 6b.11: the question starts
        with the complex route's cap and the router narrows it)."""
        with _LEDGER:
            self.max_seconds = seconds if self.max_seconds is None else min(self.max_seconds, seconds)
            _LEDGER.notify_all()

    def cancel(self) -> None:
        """Stop every call on this budget before its next try; wakes tries waiting for room."""
        with _LEDGER:
            self.cancelled = True
            _LEDGER.notify_all()

    def charge(self, provider: str, usd: float) -> None:
        with _LEDGER:
            self.spent_usd += usd
            self.by_provider[provider] = self.by_provider.get(provider, 0.0) + usd

    def charge_voyage(self, tokens: int) -> None:
        """Count the tokens a rerank was billed (0 for a cache hit or a fallback)."""
        with _LEDGER:
            self.voyage_tokens += tokens

    def count(self, role: str, *, fallback_used: bool, failed: bool) -> None:
        with _LEDGER:
            self.calls[role] += 1
            if fallback_used:
                self.fallbacks[role] += 1
            if failed:
                self.failures[role] += 1

    def count_invalid(self, role: str, n: int) -> None:
        if n:
            with _LEDGER:
                self.invalid_tool_inputs[role] += n

    def summary(self) -> dict[str, Any]:
        """For the result file: spend per provider; calls, fallback calls, failed calls and invalid tool
        inputs per role; Voyage tokens and their list-price dollars; whether the question was cancelled."""
        return {
            "label": self.label,
            "max_usd": self.max_usd,
            "max_seconds": self.max_seconds,
            "spent_usd": round(self.spent_usd, 6),
            "spent_by_provider": {k: round(v, 6) for k, v in sorted(self.by_provider.items())},
            "calls": dict(sorted(self.calls.items())),
            "fallbacks": dict(sorted(self.fallbacks.items())),
            "failures": dict(sorted(self.failures.items())),
            "invalid_tool_inputs": dict(sorted(self.invalid_tool_inputs.items())),
            "max_voyage_tokens": self.max_voyage_tokens,
            "voyage_tokens": self.voyage_tokens,
            "voyage_usd": round(self.voyage_tokens * VOYAGE_USD_PER_M / 1e6, 6),  # list price
            "cancelled": self.cancelled,
        }


def reserve_usd(spec: ModelSpec, prompt_chars: int) -> float:
    """The most one try could cost: the whole prompt at the cache-write price, at the long-prompt rate
    past its threshold, plus `max_tokens` at the output price (ADR 0061 decision 5). The prompt is
    counted in characters, which is at least its token count for Korean and English text with both
    providers' tokenizers; the actual cost replaces the reservation when the try returns."""
    price = spec.price
    if price.long and price.long_threshold is not None and prompt_chars > price.long_threshold:
        price = price.long
    return (prompt_chars * price.cache_write + spec.max_tokens * price.output) / 1e6


def _reserve(budgets: Sequence[Budget], usd: float) -> None:
    """Hold `usd` on every budget, waiting while tries in flight could still free room. Raises at a cap,
    on cancel, and when a budget can't fit the try with nothing of its own in flight."""
    with _LEDGER:
        while True:
            for budget in budgets:
                budget.check()
            blocked = [b for b in budgets if b.spent_usd + b.reserved_usd + usd > b.max_usd]
            if not blocked:
                for budget in budgets:
                    budget.reserved_usd += usd
                    budget.in_flight += 1
                return
            idle = next((b for b in blocked if b.in_flight == 0), None)
            if idle is not None:
                raise BudgetExceeded(
                    f"{idle.label} spend cap ${idle.max_usd:g}: a try may cost up to ${usd:.4f}, "
                    f"${idle.max_usd - idle.spent_usd:.4f} left",
                    label=idle.label,
                    kind="spend",
                )
            waits = [r for b in budgets if (r := b.remaining_seconds()) is not None]
            _LEDGER.wait(timeout=min([WAIT_POLL_S, *waits]) if waits else WAIT_POLL_S)


def _settle(budgets: Sequence[Budget], reserved: float, spec: ModelSpec, usage: Usage | None) -> float:
    """Replace a try's reservation with what it cost (nothing when no usage came back); returns the cost."""
    usd = cost_usd(spec, usage) if usage else 0.0
    with _LEDGER:
        for budget in budgets:
            budget.in_flight -= 1
            budget.reserved_usd = 0.0 if budget.in_flight == 0 else budget.reserved_usd - reserved
            if usage:
                budget.spent_usd += usd
                budget.by_provider[spec.provider] = budget.by_provider.get(spec.provider, 0.0) + usd
        _LEDGER.notify_all()
    for budget in budgets:
        if usage and budget.on_charge:
            budget.on_charge(usd)
    return usd


# ---------------------------------------------------------------- cost and schema rules


def cost_usd(spec: ModelSpec, usage: Usage) -> float:
    price = spec.price
    prompt = usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens
    if price.long and price.long_threshold is not None and prompt > price.long_threshold:
        price = price.long
    return (
        usage.input_tokens * price.input
        + usage.output_tokens * price.output
        + usage.cache_read_tokens * price.cache_read
        + usage.cache_write_tokens * price.cache_write
    ) / 1e6


@lru_cache(maxsize=128)
def check_schema(schema: type[BaseModel]) -> None:
    """Refuse a schema outside what both providers enforce. Anthropic moves constraints such as
    `max_length` into the description (`transform_schema`), so the reply could match the grammar and still
    fail here; OpenAI's strict mode rejects open-ended dicts."""
    for model in _models_in(schema):
        if model.model_config.get("extra") != "forbid":
            raise ValueError(f"{model.__name__}: set extra='forbid' (subclass StrictOutput)")
        for name, f in model.model_fields.items():
            if not f.is_required():
                raise ValueError(f"{model.__name__}.{name}: every field must be required (no default)")
            if f.metadata:
                raise ValueError(f"{model.__name__}.{name}: no field constraints; check values in code")
            if _has_dict(f.annotation):
                raise ValueError(f"{model.__name__}.{name}: no dict fields; use a list of a model")


def _has_dict(tp: Any) -> bool:
    if tp is dict or getattr(tp, "__origin__", None) is dict:
        return True
    return any(_has_dict(arg) for arg in getattr(tp, "__args__", ()) or ())


def _models_in(schema: type[BaseModel]) -> list[type[BaseModel]]:
    """The schema and every model nested in its fields (lists, unions and optionals included)."""
    found: list[type[BaseModel]] = []

    def walk(tp: Any) -> None:
        if isinstance(tp, type) and issubclass(tp, BaseModel):
            if tp in found:
                return
            found.append(tp)
            for f in tp.model_fields.values():
                walk(f.annotation)
        for arg in getattr(tp, "__args__", ()) or ():
            walk(arg)

    walk(schema)
    return found


def _schema_problem(exc: ValidationError) -> str:
    """Which fields failed and how, without the values: replies quote filings and the question."""
    parts = [
        f"{'.'.join(str(p) for p in e['loc']) or '<reply>'}: {e['type']}"
        for e in exc.errors(include_input=False, include_url=False)
    ]
    return f"{exc.error_count()} schema error(s): {'; '.join(parts)}"[:300]


# ---------------------------------------------------------------- providers


class Provider(Protocol):
    name: str

    def complete[T: BaseModel](
        self, spec: ModelSpec, system: str, user: str, schema: type[T], timeout: float
    ) -> Reply[T]:
        """One try. Raises a ProviderError subclass on any failure."""
        ...

    def complete_tools(
        self, spec: ModelSpec, system: str, tools: ToolSet, conversation: ToolConversation, timeout: float
    ) -> Reply[ToolTurn]:
        """One tool-calling turn; the same failures as `complete`."""
        ...


def _retry_after(response: Any) -> float | None:
    """Seconds to wait, from `retry-after-ms` (OpenAI) or `retry-after`."""
    headers = getattr(response, "headers", None) or {}
    for name, scale in (("retry-after-ms", 1000.0), ("retry-after", 1.0)):
        try:
            value = float(headers.get(name)) / scale
        except (TypeError, ValueError):
            continue
        if value >= 0:
            return value
    return None


def _passing(status: int) -> bool:
    return status in (408, 429) or status >= 500


class AnthropicProvider:
    """Claude through the Messages API. Structured output via `output_config.format`, validated here
    after reading `stop_reason`: the SDK's `messages.parse` turns a refusal into a schema error."""

    name = "anthropic"

    def __init__(self, client: anthropic.Anthropic):
        self.client = client

    @classmethod
    def from_env(cls) -> AnthropicProvider:
        return cls(anthropic.Anthropic(api_key=os.environ[API_KEYS["anthropic"]], max_retries=0))

    def complete[T: BaseModel](
        self, spec: ModelSpec, system: str, user: str, schema: type[T], timeout: float
    ) -> Reply[T]:
        try:
            msg = self.client.messages.create(
                model=spec.model,
                max_tokens=spec.max_tokens,
                # The fixed part, marked for caching (a prefix shorter than the model's minimum just
                # doesn't cache); thinking is left at the model's adaptive default, effort sets its depth.
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user}],
                output_config={
                    "effort": spec.effort,
                    "format": {"type": "json_schema", "schema": anthropic.transform_schema(schema)},
                },
                timeout=timeout,
            )
        except anthropic.APIError as exc:
            raise _sort_anthropic(exc) from exc
        usage = _anthropic_checked(msg, spec)
        text = "".join(block.text for block in msg.content if block.type == "text")
        try:
            parsed = schema.model_validate_json(text)
        except ValidationError as exc:
            raise SchemaError(_schema_problem(exc), usage=usage) from exc
        return Reply(parsed=parsed, usage=usage, served_model=msg.model)

    def complete_tools(
        self, spec: ModelSpec, system: str, tools: ToolSet, conversation: ToolConversation, timeout: float
    ) -> Reply[ToolTurn]:
        """One turn with tools: strict tool schemas in a fixed order, then the system block, both in the
        cached prefix; the top-level breakpoint caches the turns so far for the next turn."""
        try:
            msg = self.client.messages.create(
                model=spec.model,
                max_tokens=spec.max_tokens,
                tools=tools.anthropic(),
                tool_choice={"type": "auto"},  # forced tool use is refused on current models
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=conversation.anthropic_messages(),
                output_config={"effort": spec.effort},
                cache_control={"type": "ephemeral"},
                timeout=timeout,
            )
        except anthropic.APIError as exc:
            raise _sort_anthropic(exc) from exc
        usage = _anthropic_checked(msg, spec)
        return Reply(parsed=tools.read_anthropic(msg.content), usage=usage, served_model=msg.model)


def _anthropic_checked(msg: Any, spec: ModelSpec) -> Usage:
    """The try's usage, after refusing a refusal or a reply cut off at `max_tokens` (both billed)."""
    u = msg.usage
    usage = Usage(
        input_tokens=u.input_tokens,
        output_tokens=u.output_tokens,
        cache_read_tokens=u.cache_read_input_tokens or 0,
        cache_write_tokens=u.cache_creation_input_tokens or 0,
    )
    if msg.stop_reason == "refusal":
        category = getattr(msg.stop_details, "category", None) if msg.stop_details else None
        raise Refusal(f"refused (category {category})", usage=usage)
    if msg.stop_reason == "max_tokens":
        raise SchemaError(f"reply cut off at max_tokens={spec.max_tokens}", usage=usage)
    return usage


_ANTHROPIC_STOPS = (
    anthropic.AuthenticationError,
    anthropic.PermissionDeniedError,
    anthropic.PaymentRequiredError,
    anthropic.EnforcedSpendLimitReachedError,  # a RateLimitError subclass: checked before retrying 429s
    anthropic.ContractSpendLimitReachedError,
    anthropic.OrganizationOnHoldError,
)


def _stop_message(exc: anthropic.APIError | openai.APIError) -> str:
    """A billing or auth stop, described without the provider's text: a wrong-key message echoes part
    of the key, and stop messages reach logs, result files and traces."""
    status = getattr(exc, "status_code", None)
    code = getattr(exc, "code", None)
    return f"{type(exc).__name__}: status {status}" + (f", code {code}" if code else "")


def _sort_anthropic(exc: anthropic.APIError) -> ProviderError:
    message = f"{type(exc).__name__}: {str(exc)[:300]}"
    if isinstance(exc, anthropic.APITimeoutError):
        return TimedOut(message)
    if isinstance(exc, anthropic.APIConnectionError):
        return Transient(message)
    if isinstance(exc, _ANTHROPIC_STOPS):
        return BillingOrAuth(_stop_message(exc))
    # A low credit balance comes back as a plain 400 with no error code of its own, so only its wording
    # tells it apart; if the wording changes it surfaces as LLMRequestError, which also stops the run.
    if isinstance(exc, anthropic.BadRequestError) and "credit balance" in str(exc).lower():
        return BillingOrAuth(_stop_message(exc))
    if isinstance(exc, anthropic.APIStatusError) and _passing(exc.status_code):
        return Transient(message, retry_after=_retry_after(exc.response))
    return BadRequest(message)


class OpenAIProvider:
    """The fallback, through the Responses API with a strict JSON schema (`responses.parse`)."""

    name = "openai"

    def __init__(self, client: openai.OpenAI):
        self.client = client

    @classmethod
    def from_env(cls) -> OpenAIProvider:
        return cls(openai.OpenAI(api_key=os.environ[API_KEYS["openai"]], max_retries=0))

    def complete[T: BaseModel](
        self, spec: ModelSpec, system: str, user: str, schema: type[T], timeout: float
    ) -> Reply[T]:
        try:
            # The raw wrapper keeps the usage when the parsed body then fails validation.
            raw = self.client.responses.with_raw_response.parse(
                model=spec.model,
                instructions=system,  # OpenAI caches a repeated prefix on its own
                input=user,
                text_format=schema,
                reasoning={"effort": spec.effort},
                max_output_tokens=spec.max_tokens,
                store=False,  # nothing kept on OpenAI's side beyond the call
                timeout=timeout,
            )
        except openai.APIError as exc:
            raise _sort_openai(exc) from exc
        try:
            response = raw.parse()
        except ValidationError as exc:
            usage = _openai_usage(raw.http_response.json().get("usage"))
            raise SchemaError(_schema_problem(exc), usage=usage) from exc
        usage = _openai_checked(response)
        if response.output_parsed is None:
            raise SchemaError(f"no parsed output (status {response.status})", usage=usage)
        return Reply(parsed=response.output_parsed, usage=usage, served_model=response.model)

    def complete_tools(
        self, spec: ModelSpec, system: str, tools: ToolSet, conversation: ToolConversation, timeout: float
    ) -> Reply[ToolTurn]:
        """One turn with strict function tools. Nothing is stored on OpenAI's side, so the reasoning items
        come back encrypted and go back with the tool outputs (ADR 0061 decision 2)."""
        try:
            response = self.client.responses.create(
                model=spec.model,
                instructions=system,
                input=conversation.openai_input(),
                tools=tools.openai(),
                tool_choice="auto",
                parallel_tool_calls=True,
                reasoning={"effort": spec.effort},
                max_output_tokens=spec.max_tokens,
                store=False,
                include=["reasoning.encrypted_content"],
                timeout=timeout,
            )
        except openai.APIError as exc:
            raise _sort_openai(exc) from exc
        usage = _openai_checked(response)
        return Reply(parsed=tools.read_openai(response.output), usage=usage, served_model=response.model)


def _openai_checked(response: Any) -> Usage:
    """The try's usage, after refusing a refusal or an incomplete reply (both billed)."""
    usage = _openai_usage(response.usage.model_dump() if response.usage else None)
    if any(
        part.type == "refusal" for item in response.output if item.type == "message" for part in item.content
    ):
        raise Refusal("refused", usage=usage)
    if response.status != "completed":
        raise SchemaError(f"no complete reply (status {response.status})", usage=usage)
    return usage


def _openai_usage(raw: Mapping[str, Any] | None) -> Usage:
    raw = raw or {}
    total_in = raw.get("input_tokens") or 0
    cached = (raw.get("input_tokens_details") or {}).get("cached_tokens") or 0
    return Usage(
        input_tokens=total_in - cached, output_tokens=raw.get("output_tokens") or 0, cache_read_tokens=cached
    )


_OPENAI_QUOTA_CODES = ("insufficient_quota", "credit_balance_exhausted")


def _sort_openai(exc: openai.APIError) -> ProviderError:
    message = f"{type(exc).__name__}: {str(exc)[:300]}"
    if isinstance(exc, openai.APITimeoutError):
        return TimedOut(message)
    if isinstance(exc, openai.APIConnectionError):
        return Transient(message)
    if isinstance(exc, openai.AuthenticationError | openai.PermissionDeniedError):
        return BillingOrAuth(_stop_message(exc))
    # OpenAI reports exhausted credit as a 429 (seen 2026-12-03: code `credit_balance_exhausted`, type
    # `insufficient_quota`; earlier the code itself was `insufficient_quota`): retrying can't fix it.
    if isinstance(exc, openai.RateLimitError) and (
        getattr(exc, "code", None) in _OPENAI_QUOTA_CODES
        or getattr(exc, "type", None) == "insufficient_quota"
    ):
        return BillingOrAuth(_stop_message(exc))
    if isinstance(exc, openai.APIStatusError) and _passing(exc.status_code):
        return Transient(message, retry_after=_retry_after(exc.response))
    return BadRequest(message)


def require_keys(roles: Iterable[RoleSpec]) -> None:
    """Fail at startup, naming the variable, when a key the roles need is missing (ADR 0044 decision 4)."""
    needed = {spec.provider for role in roles for spec in (role.primary, role.fallback) if spec}
    missing = sorted(API_KEYS[p] for p in needed if not os.environ.get(API_KEYS[p]))
    if missing:
        raise RuntimeError(f"missing in .env: {', '.join(missing)}")


def providers_from_env() -> dict[str, Provider]:
    return {"anthropic": AnthropicProvider.from_env(), "openai": OpenAIProvider.from_env()}


# ---------------------------------------------------------------- the call


@dataclass
class _Tally:
    spent: float = 0.0
    tries: int = 0
    fallback: bool = False


type Plan = list[tuple[ModelSpec, bool]]  # (model, is it the role's fallback), tried in order
type Complete[T] = Callable[[Provider, ModelSpec, float], Reply[T]]  # one try, given the time it may use


def role_plan(role: RoleSpec) -> Plan:
    return [(role.primary, False)] + ([(role.fallback, True)] if role.fallback else [])


def call[T: BaseModel](
    role: RoleSpec,
    *,
    prompt: Prompt,
    user: str,
    schema: type[T],
    providers: Mapping[str, Provider],
    budgets: Sequence[Budget],
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> CallResult[T]:
    """Ask the role's model for `schema`; see the module docstring for retries, fallback and stops."""
    check_schema(schema)
    return run_tries(
        role,
        plan=role_plan(role),
        complete=lambda provider, spec, left: provider.complete(spec, prompt.system, user, schema, left),
        prompt=prompt,
        prompt_chars=len(prompt.system) + len(user),
        trace_input=[{"role": "system", "content": prompt.system}, {"role": "user", "content": user}],
        providers=providers,
        budgets=budgets,
        clock=clock,
        sleep=sleep,
    )


def run_tries[T](
    role: RoleSpec,
    *,
    plan: Plan,
    complete: Complete[T],
    prompt: Prompt,
    prompt_chars: int,
    trace_input: Any,
    providers: Mapping[str, Provider],
    budgets: Sequence[Budget],
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    trace_metadata: Mapping[str, Any] | None = None,
) -> CallResult[T]:
    """The engine under `call` and `call_tools`: each model in `plan` in turn, with retries, deadlines,
    reservations, charging, counting, logs and the trace."""
    if not budgets:
        raise ValueError("call needs at least one Budget (the question's, the run's, or both)")
    tally = _Tally()
    meta = {"role": role.name, "prompt": prompt.name, "prompt_sha256": prompt.sha256}
    meta |= trace_metadata or {}
    # a generation in the question's trace when tracing is on (task 6a.16); errors by type name only
    with tracing.observe(f"call-{role.name}", as_type="generation", input=trace_input, metadata=meta) as obs:
        try:
            result = _tries(
                role, plan, complete, prompt, prompt_chars, providers, budgets, clock, sleep, tally
            )
        except LLMError as exc:
            exc.cost_usd, exc.attempts = tally.spent, tally.tries
            if tally.tries:
                for budget in budgets:
                    budget.count(role.name, fallback_used=tally.fallback, failed=True)
            obs.update(
                cost_details={"total": tally.spent},
                metadata={"attempts": tally.tries, "fallback_used": tally.fallback},
            )
            log.warning("llm_call", extra={"fields": _failed_fields(role, tally, exc)})
            raise
        obs.update(**_trace_fields(result))
    for budget in budgets:
        budget.count(role.name, fallback_used=result.fallback_used, failed=False)
    log.info("llm_call", extra={"fields": _call_fields(result)})
    return result


def _tries[T](
    role: RoleSpec,
    plan: Plan,
    complete: Complete[T],
    prompt: Prompt,
    prompt_chars: int,
    providers: Mapping[str, Provider],
    budgets: Sequence[Budget],
    clock: Callable[[], float],
    sleep: Callable[[float], None],
    tally: _Tally,
) -> CallResult[T]:
    start = clock()
    failures: list[tuple[str, ProviderError]] = []

    for spec, is_fallback in plan:
        if is_fallback:
            tally.fallback = True
            if failures:
                log.warning("llm_fallback", extra={"fields": _fields(role, spec, failures[-1][1])})
        provider = providers[spec.provider]
        deadline = clock() + role.deadline_s
        for attempt in range(1, MAX_TRIES + 1):
            if _time_left(deadline, budgets, clock) < MIN_TRY_S:
                failures.append((spec.provider, TimedOut(f"role deadline {role.deadline_s:g} s reached")))
                break
            reserved = reserve_usd(spec, prompt_chars)
            _reserve(budgets, reserved)  # may wait for tries in flight to settle
            try:
                timeout = _time_left(deadline, budgets, clock)
            except LLMError:
                _settle(budgets, reserved, spec, None)
                raise
            if timeout < MIN_TRY_S:
                _settle(budgets, reserved, spec, None)
                failures.append((spec.provider, TimedOut(f"role deadline {role.deadline_s:g} s reached")))
                break
            tally.tries += 1
            try:
                reply = complete(provider, spec, timeout)
            except ProviderError as err:
                tally.spent += _settle(budgets, reserved, spec, err.usage)
                if isinstance(err, BillingOrAuth):
                    log.error("llm_stop", extra={"fields": _fields(role, spec, err)})
                    raise LLMStop(f"{role.name}: {spec.provider} stopped the run: {err}") from err
                if isinstance(err, BadRequest):
                    raise LLMRequestError(
                        f"{role.name}: {spec.provider} rejected the request: {err}"
                    ) from err
                if isinstance(err, Transient) and attempt < MAX_TRIES:
                    backoff = BACKOFF_S[min(attempt, len(BACKOFF_S)) - 1]
                    wait = err.retry_after if err.retry_after is not None else backoff
                    if _time_left(deadline, budgets, clock) - wait >= MIN_TRY_S:
                        log.info("llm_retry", extra={"fields": _fields(role, spec, err) | {"wait_s": wait}})
                        sleep(wait)
                        continue
                failures.append((spec.provider, err))
                break
            except BaseException:
                _settle(budgets, reserved, spec, None)
                raise
            tally.spent += _settle(budgets, reserved, spec, reply.usage)
            return CallResult(
                output=reply.parsed,
                role=role.name,
                provider=spec.provider,
                model=spec.model,
                served_model=reply.served_model,
                fallback_used=is_fallback,
                attempts=tally.tries,
                usage=reply.usage,
                cost_usd=tally.spent,
                latency_s=clock() - start,
                prompt=prompt.name,
                prompt_sha256=prompt.sha256,
            )
    raise LLMUnavailable(role.name, failures)


def _time_left(deadline: float, budgets: Sequence[Budget], clock: Callable[[], float]) -> float:
    """Seconds this try may use: the role deadline, shortened by any time cap. Raises at a cap, on cancel,
    and when a time cap leaves less than a try needs (that is the cap stopping the question)."""
    for budget in budgets:
        budget.check()
    left = deadline - clock()
    for budget in budgets:
        remaining = budget.remaining_seconds()
        if remaining is not None and remaining < MIN_TRY_S:
            raise BudgetExceeded(
                f"{budget.label} time cap {budget.max_seconds:g} s reached", label=budget.label, kind="time"
            )
        if remaining is not None:
            left = min(left, remaining)
    return left


def _fields(role: RoleSpec, spec: ModelSpec, err: ProviderError) -> dict[str, Any]:
    return {
        "role": role.name,
        "provider": spec.provider,
        "model": spec.model,
        "error_type": type(err).__name__,
        "error": str(err)[:300],
    }


def _trace_fields(result: CallResult) -> dict[str, Any]:
    """A successful call as a Langfuse generation: the served model, the answering try's tokens (cache
    reads show whether the fixed prompt part hit the cache), the cost of every try, and the reply."""
    u = result.usage
    return {
        "model": result.served_model,
        "output": (
            result.output.model_dump(mode="json")
            if isinstance(result.output, BaseModel)
            else result.output.trace()
        ),
        "usage_details": {
            "input": u.input_tokens,
            "output": u.output_tokens,
            "cache_read_input_tokens": u.cache_read_tokens,
            "cache_creation_input_tokens": u.cache_write_tokens,
        },
        "cost_details": {"total": result.cost_usd},
        "metadata": {
            "provider": result.provider,
            "requested_model": result.model,
            "fallback_used": result.fallback_used,
            "attempts": result.attempts,
            "latency_s": round(result.latency_s, 3),
        },
    }


def _failed_fields(role: RoleSpec, tally: _Tally, exc: LLMError) -> dict[str, Any]:
    """A failed call's log line: why, in the error's own words (provider text cut, stop messages already
    rebuilt without it), so an unattended run can be debugged from the log."""
    return {
        "role": role.name,
        "failed": True,
        "error": type(exc).__name__,
        "detail": str(exc)[:MAX_LOG_DETAIL],
        "fallback_used": tally.fallback,
        "attempts": tally.tries,
        "cost_usd": round(tally.spent, 6),
    }


def _call_fields(result: CallResult) -> dict[str, Any]:
    return {
        "role": result.role,
        "provider": result.provider,
        "model": result.model,
        "served_model": result.served_model,
        "prompt": result.prompt,
        "fallback_used": result.fallback_used,
        "attempts": result.attempts,
        "cost_usd": round(result.cost_usd, 6),
        "latency_s": round(result.latency_s, 3),
        "input_tokens": result.usage.input_tokens,
        "output_tokens": result.usage.output_tokens,
        "cache_read_tokens": result.usage.cache_read_tokens,
    }
