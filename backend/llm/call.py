"""One model call per role, with a deadline, limited retries, a fallback and spend caps (task 6a.1).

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
- **Spend.** At least one budget is required. Each try that returns tokens (a refusal and a schema
  failure included) is charged to every budget passed in. A budget is checked before each try, so it
  stops the next try, not one in flight: the overshoot is at most one try per call running at once,
  so 6b's parallel calls need a reservation first. A try that times out may still be billed by the
  provider and isn't counted (its usage never arrives). Every call, failed ones included, is counted
  per role, with fallbacks and failures apart.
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
from typing import Any, Protocol

import anthropic
import openai
from pydantic import BaseModel, ConfigDict, ValidationError

from backend import tracing
from backend.llm.prompts import Prompt
from backend.llm.settings import API_KEYS, ModelSpec, RoleSpec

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
class Reply[T: BaseModel]:
    """What a provider returns for one successful try."""

    parsed: T
    usage: Usage
    served_model: str  # the model the API reports serving


@dataclass(frozen=True)
class CallResult[T: BaseModel]:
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
    """A spend or time cap was reached."""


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


@dataclass
class Budget:
    """A spend cap (and optionally a time cap) for one question or one eval run, plus its ledger.
    Safe to share between threads (6b runs sub-questions in parallel)."""

    label: str
    max_usd: float
    max_seconds: float | None = None
    clock: Callable[[], float] = time.monotonic
    spent_usd: float = 0.0
    by_provider: dict[str, float] = field(default_factory=dict)
    calls: Counter[str] = field(default_factory=Counter)
    fallbacks: Counter[str] = field(default_factory=Counter)
    failures: Counter[str] = field(default_factory=Counter)
    started: float = field(init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def __post_init__(self) -> None:
        self.started = self.clock()

    def remaining_seconds(self) -> float | None:
        if self.max_seconds is None:
            return None
        return self.max_seconds - (self.clock() - self.started)

    def check(self) -> None:
        if self.spent_usd >= self.max_usd:
            raise BudgetExceeded(f"{self.label} spend cap ${self.max_usd:g} reached (${self.spent_usd:.4f})")
        left = self.remaining_seconds()
        if left is not None and left <= 0:
            raise BudgetExceeded(f"{self.label} time cap {self.max_seconds:g} s reached")

    def charge(self, provider: str, usd: float) -> None:
        with self._lock:
            self.spent_usd += usd
            self.by_provider[provider] = self.by_provider.get(provider, 0.0) + usd

    def count(self, role: str, *, fallback_used: bool, failed: bool) -> None:
        with self._lock:
            self.calls[role] += 1
            if fallback_used:
                self.fallbacks[role] += 1
            if failed:
                self.failures[role] += 1

    def summary(self) -> dict[str, Any]:
        """For the result file: spend per provider; calls, fallback calls and failed calls per role."""
        return {
            "label": self.label,
            "max_usd": self.max_usd,
            "max_seconds": self.max_seconds,
            "spent_usd": round(self.spent_usd, 6),
            "spent_by_provider": {k: round(v, 6) for k, v in sorted(self.by_provider.items())},
            "calls": dict(sorted(self.calls.items())),
            "fallbacks": dict(sorted(self.fallbacks.items())),
            "failures": dict(sorted(self.failures.items())),
        }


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
        text = "".join(block.text for block in msg.content if block.type == "text")
        try:
            parsed = schema.model_validate_json(text)
        except ValidationError as exc:
            raise SchemaError(_schema_problem(exc), usage=usage) from exc
        return Reply(parsed=parsed, usage=usage, served_model=msg.model)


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
        usage = _openai_usage(response.usage.model_dump() if response.usage else None)
        if any(
            part.type == "refusal"
            for item in response.output
            if item.type == "message"
            for part in item.content
        ):
            raise Refusal("refused", usage=usage)
        if response.status != "completed" or response.output_parsed is None:
            raise SchemaError(f"no parsed output (status {response.status})", usage=usage)
        return Reply(parsed=response.output_parsed, usage=usage, served_model=response.model)


def _openai_usage(raw: Mapping[str, Any] | None) -> Usage:
    raw = raw or {}
    total_in = raw.get("input_tokens") or 0
    cached = (raw.get("input_tokens_details") or {}).get("cached_tokens") or 0
    return Usage(
        input_tokens=total_in - cached, output_tokens=raw.get("output_tokens") or 0, cache_read_tokens=cached
    )


def _sort_openai(exc: openai.APIError) -> ProviderError:
    message = f"{type(exc).__name__}: {str(exc)[:300]}"
    if isinstance(exc, openai.APITimeoutError):
        return TimedOut(message)
    if isinstance(exc, openai.APIConnectionError):
        return Transient(message)
    if isinstance(exc, openai.AuthenticationError | openai.PermissionDeniedError):
        return BillingOrAuth(_stop_message(exc))
    # OpenAI reports an exhausted quota as a 429 with this code: retrying can't fix it.
    if isinstance(exc, openai.RateLimitError) and getattr(exc, "code", None) == "insufficient_quota":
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
    if not budgets:
        raise ValueError("call needs at least one Budget (the question's, the run's, or both)")
    check_schema(schema)
    tally = _Tally()
    messages = [{"role": "system", "content": prompt.system}, {"role": "user", "content": user}]
    meta = {"role": role.name, "prompt": prompt.name, "prompt_sha256": prompt.sha256}
    # a generation in the question's trace when tracing is on (task 6a.16); errors by type name only
    with tracing.observe(f"call-{role.name}", as_type="generation", input=messages, metadata=meta) as obs:
        try:
            result = _call(role, prompt, user, schema, providers, budgets, clock, sleep, tally)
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


def _call[T: BaseModel](
    role: RoleSpec,
    prompt: Prompt,
    user: str,
    schema: type[T],
    providers: Mapping[str, Provider],
    budgets: Sequence[Budget],
    clock: Callable[[], float],
    sleep: Callable[[float], None],
    tally: _Tally,
) -> CallResult[T]:
    start = clock()
    failures: list[tuple[str, ProviderError]] = []
    plan = [(role.primary, False)] + ([(role.fallback, True)] if role.fallback else [])

    for spec, is_fallback in plan:
        if is_fallback:
            tally.fallback = True
            log.warning("llm_fallback", extra={"fields": _fields(role, spec, failures[-1][1])})
        provider = providers[spec.provider]
        deadline = clock() + role.deadline_s
        for attempt in range(1, MAX_TRIES + 1):
            timeout = _time_left(deadline, budgets, clock)
            if timeout < MIN_TRY_S:
                failures.append((spec.provider, TimedOut(f"role deadline {role.deadline_s:g} s reached")))
                break
            tally.tries += 1
            try:
                reply = provider.complete(spec, prompt.system, user, schema, timeout)
            except ProviderError as err:
                if err.usage:
                    tally.spent += _charge(budgets, spec, err.usage)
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
            tally.spent += _charge(budgets, spec, reply.usage)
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
    """Seconds this try may use: the role deadline, shortened by any time cap. Raises at a cap, and
    when a time cap leaves less than a try needs (that is the cap stopping the question)."""
    for budget in budgets:
        budget.check()
    left = deadline - clock()
    for budget in budgets:
        remaining = budget.remaining_seconds()
        if remaining is not None and remaining < MIN_TRY_S:
            raise BudgetExceeded(f"{budget.label} time cap {budget.max_seconds:g} s reached")
        if remaining is not None:
            left = min(left, remaining)
    return left


def _charge(budgets: Sequence[Budget], spec: ModelSpec, usage: Usage) -> float:
    usd = cost_usd(spec, usage)
    for budget in budgets:
        budget.charge(spec.provider, usd)
    return usd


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
        "output": result.output.model_dump(mode="json"),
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
