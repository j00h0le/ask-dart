"""Models, prices, deadlines and spend caps per role: the one settings file ADR 0044 names (decision 8).

The run record (`backend.llm.record`) copies all of it into every trace and eval result, so a score can
always be tied to the models and caps that produced it. Change a model or a price here and nowhere else.

Prices are US dollars per million tokens, checked 2026-11-28/29: Anthropic's model table and caching
rates (Claude Haiku 5.5: a second rate card when the prompt passes 100K tokens; cache reads 0.1x input,
5-minute cache writes 1.25x; Claude Sonnet 5.5: cache reads $0.10); OpenAI's pricing page for
`gpt-5-mini` (cached input $0.025, no write surcharge). Thinking and reasoning tokens bill as output, and
both providers already count them in the output tokens they report.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Price:
    input: float  # $ per million uncached input tokens
    output: float  # $ per million output tokens (thinking included)
    cache_read: float
    cache_write: float
    long_threshold: int | None = None  # prompt tokens (input + cache) above which `long` applies
    long: Price | None = None


@dataclass(frozen=True)
class ModelSpec:
    provider: str  # "anthropic" | "openai"
    model: str  # the id sent to the API (OpenAI: a dated snapshot)
    effort: str  # Anthropic output_config.effort / OpenAI reasoning.effort
    max_tokens: int  # thinking counts against it
    price: Price


@dataclass(frozen=True)
class RoleSpec:
    name: str
    primary: ModelSpec
    fallback: ModelSpec | None  # None: no fallback (the judge, ADR 0044 decision 2)
    deadline_s: float  # for the primary's tries, retries included; the fallback gets its own


HAIKU_PRICE = Price(
    input=0.10,
    output=0.50,
    cache_read=0.01,
    cache_write=0.125,
    long_threshold=100_000,
    long=Price(input=0.50, output=2.50, cache_read=0.05, cache_write=0.625),
)
SONNET_PRICE = Price(input=2.0, output=10.0, cache_read=0.10, cache_write=2.50)
GPT5_MINI_PRICE = Price(input=0.25, output=2.0, cache_read=0.025, cache_write=0.25)

HAIKU = "claude-haiku-5-5"
SONNET = "claude-sonnet-5-5"
GPT5_MINI = "gpt-5-mini-2025-08-07"  # pinned snapshot; the record also keeps the model the API reports


def _haiku(effort: str, max_tokens: int) -> ModelSpec:
    return ModelSpec("anthropic", HAIKU, effort, max_tokens, HAIKU_PRICE)


def _gpt5_mini(effort: str, max_tokens: int) -> ModelSpec:
    return ModelSpec("openai", GPT5_MINI, effort, max_tokens, GPT5_MINI_PRICE)


ROLES: dict[str, RoleSpec] = {
    "understand": RoleSpec("understand", _haiku("low", 4000), _gpt5_mini("low", 4000), deadline_s=10),
    "generate": RoleSpec("generate", _haiku("medium", 8000), _gpt5_mini("medium", 8000), deadline_s=25),
    "verify": RoleSpec("verify", _haiku("medium", 6000), _gpt5_mini("medium", 6000), deadline_s=20),
    # The only role that calls tools (ADR 0061 decision 1): one turn of a research loop. Its fallback
    # switches a whole loop, never one turn (decision 2; `backend.llm.tools.ToolConversation.restart_on`).
    "research": RoleSpec("research", _haiku("medium", 3000), _gpt5_mini("medium", 3000), deadline_s=20),
    # The complex route's planner: each target's sub-question and queries (ADR 0061 decision 1, ADR 0070).
    "plan": RoleSpec("plan", _haiku("medium", 3000), _gpt5_mini("medium", 3000), deadline_s=15),
    # A loop stopped by a cap writes up what it found and names what's missing (ADR 0061, ADR 0066).
    "best_effort": RoleSpec("best_effort", _haiku("medium", 8000), _gpt5_mini("medium", 8000), deadline_s=25),
    # The evidence check's grader, only for passages the rules can't settle (ADR 0061, ADR 0055 decision 8).
    "grade": RoleSpec("grade", _haiku("low", 1500), _gpt5_mini("low", 1500), deadline_s=10),
    # Outside the per-question cap; never falls back, so two judges never mix in one comparison.
    "judge": RoleSpec(
        "judge", ModelSpec("anthropic", SONNET, "low", 8000, SONNET_PRICE), None, deadline_s=90
    ),
}

# Caps (ADR 0044 decision 6): each is a stop, saved as partial when reached. Reset at task 6a.14 from the
# first 10-question answer run (evals/results/2026-12-01T160055_answer_development.json, ADR 0044
# Outcome): a question's cap is 10x the costliest question ($0.0038), rounded up; a run's is about 2.5x
# a full ~145-question run at the measured $0.008 a question with the judge. The time cap stays (max 21 s).
QUESTION_MAX_USD = 0.04
QUESTION_MAX_SECONDS = 60
RUN_MAX_USD = 3.0  # default for an eval run; `--max-spend` overrides it
# Voyage reranking, counted apart from the model spend (ADR 0061 decisions 4 and 6): a question's token
# cap, and rerank-3's list price for the run record (https://docs.voyageai.com/docs/pricing).
QUESTION_MAX_VOYAGE_TOKENS = 1_000_000
VOYAGE_USD_PER_M = 0.05

# Agent mode's caps (ADR 0061 decision 4; built at task 6b.8, ADR 0066). Each stops a research loop and
# goes to the best-effort step, so the question ends as partial, never as an error.
AGENT_MAX_USD = 0.08  # per question, model calls
AGENT_SIMPLE_MAX_SECONDS = 150  # per question on the simple route
# per question on the complex route (task 6b.11): agent mode's hard stop; the router narrows a simple
# question's budget to the simple route's cap
AGENT_COMPLEX_MAX_SECONDS = 180
# kept back from the loops for best-effort, generate and verify at their primary deadlines (25 + 25 + 20 s)
AGENT_RESERVE_SECONDS = 70
# and their spend: the three primaries' reservations (`call.reserve_usd`) with prompts up to 50,000
# characters each (ADR 0066); a loop gets the question's spend less this
AGENT_RESERVE_USD = 0.03
MAX_LOOPS = 6  # research loops per question (the simple route runs one)
MAX_LOOP_TURNS = 6  # tool turns per loop, a fallback restart's included
MAX_TURN_CALLS = 4  # tool calls run per turn; the rest are answered as refused
MAX_LOOP_SEARCHES = 4  # search_filings calls per loop, evidence retries included (task 6b.9)
MAX_EVIDENCE_RETRIES = 2  # evidence check retries per sub-question (ADR 0055 decision 8, task 6b.9)

API_KEYS = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}
