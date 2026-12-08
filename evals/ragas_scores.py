"""Ragas scores for both pipelines (task L.8): the same metrics, models and settings, so v1 and v2 compare.

    ragas = RagasScorer()                                           # `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`
    scores = ragas(inputs(q, outcome, reply, contexts, messages))   # None: nothing to grade
    ragas.usd, ragas.calls                                          # spent so far

On answers and partials where one is expected (a refusal has nothing to grade; the outcome score counts
it): faithfulness, answer accuracy and agent goal accuracy against the gold answer, context precision
and recall over what the pipeline read, answer relevancy. `contexts` is every source's text as the pipeline
read it, calculations included. `messages` is the conversation goal accuracy reads: v2's with its tool calls,
v1's the question and the final reply, since it has no tool loop.

**Only what the model wrote is graded**: Ragas reads a line our code adds (v1's notes on basis and period,
either pipeline's line about removed claims) as one more claim, and no source states it. v1's caveats and
gaps are the model's, so they stay.

**Answer accuracy, not factual correctness** (owner, 2026-12-08): two judges rate the reply against the gold
answer with the question in view. Factual correctness never sees the question, so a right reply scored 0 when
the gold answer left out the company the question names, and replies with more claims scored higher. The
check on known right and wrong answers is in `evals/results/README.md` (checkpoint 6b).

A metric that fails (a model or parsing error) scores None and is logged; it is never folded into a mean as
0. Spend is Ragas's Haiku calls, metered from each reply's usage (an httpx response hook on the Anthropic
client); OpenAI embedding calls (a few short texts a question) are not metered.

Sources (ragas 0.4.4, read from the installed source): `ragas.metrics.collections`, whose metrics' `ascore`
returns a `MetricResult`; `AnswerAccuracy`, two ratings of 0, 2 or 4 averaged to 0–1 (nan when neither judge
gave one), https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/nvidia_metrics/;
`ragas.llms.llm_factory(model, provider="anthropic", client=AsyncAnthropic())`;
`ragas.embeddings.OpenAIEmbeddings(client=AsyncOpenAI(), model=...)` (`embedding_factory` warns it is
deprecated). The `ragas.metrics` sample API is deprecated in 0.4 and removed in 1.0.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Callable, Mapping, Sequence
from statistics import fmean
from typing import Any

from backend.llm.settings import HAIKU, HAIKU_PRICE
from evals.testset import Question

log = logging.getLogger("ragas_scores")

ANSWERED = ("answer", "partial")
EMBEDDINGS = "text-embedding-3-small"
MAX_TOKENS = 16_000  # faithfulness lists every claim in one reply; at 4,096 long answers went unscored
# saved with each run: scores compare only under the same ones
SETTINGS = {
    "model": HAIKU,
    "embeddings": EMBEDDINGS,
    "max_tokens": MAX_TOKENS,
}

# each metric's `ascore` inputs; "messages" goes in as the agent metric's `user_input`
INPUTS: dict[str, tuple[str, ...]] = {
    "faithfulness": ("user_input", "response", "retrieved_contexts"),
    "answer_accuracy": ("user_input", "response", "reference"),
    "context_precision": ("user_input", "reference", "retrieved_contexts"),
    "context_recall": ("user_input", "retrieved_contexts", "reference"),
    "answer_relevancy": ("user_input", "response"),
    "agent_goal_accuracy": ("messages", "reference"),
}
METRICS = tuple(INPUTS)


def inputs(
    q: Question,
    outcome: str,
    response: str,
    contexts: Sequence[str],
    messages: Callable[[], list[Any]] | None = None,
) -> dict[str, Any] | None:
    """What the metrics read; None when there is nothing to grade (not an answer or partial, or none
    was expected). Without `messages`, the conversation is the question and the reply."""
    if outcome not in ANSWERED or q.outcome not in ANSWERED or not response:
        return None
    # a follow-up reads as one question only with its earlier user turns
    question = "\n".join([*(t.text for t in q.turns if t.role == "user"), q.question])
    return {
        "user_input": question,
        "response": response,
        "retrieved_contexts": list(contexts),
        "reference": q.answer,
        "messages": messages() if messages else _exchange(question, response),
    }


def _exchange(question: str, reply: str) -> list[Any]:
    from ragas.messages import AIMessage, HumanMessage

    return [HumanMessage(content=question), AIMessage(content=reply)]


async def _one(name: str, metric: Any, inputs: Mapping[str, Any]) -> float | None:
    kwargs = {("user_input" if k == "messages" else k): inputs[k] for k in INPUTS[name]}
    try:
        value = (await metric.ascore(**kwargs)).value
    except Exception as e:  # a model or parsing error: unscored, never 0
        log.warning("ragas_metric_failed %s %s: %s", name, type(e).__name__, str(e)[:300])
        return None
    return None if value is None or math.isnan(value) else round(float(value), 4)


async def score_ragas(inputs: Mapping[str, Any], metrics: Mapping[str, Any]) -> dict[str, float | None]:
    names = list(metrics)
    values = await asyncio.gather(*(_one(n, metrics[n], inputs) for n in names))
    return dict(zip(names, values, strict=True))


class Meter:
    """Ragas's Anthropic spend, from each reply's usage at Haiku's prices (its long-prompt rate is not
    applied: Ragas's prompts are short)."""

    def __init__(self) -> None:
        self.usd = 0.0
        self.calls = 0

    def add(self, usage: Mapping[str, Any]) -> None:
        p = HAIKU_PRICE
        dollars = (
            usage.get("input_tokens", 0) * p.input
            + usage.get("output_tokens", 0) * p.output
            + (usage.get("cache_read_input_tokens") or 0) * p.cache_read
            + (usage.get("cache_creation_input_tokens") or 0) * p.cache_write
        ) / 1e6
        self.usd = round(self.usd + dollars, 6)
        self.calls += 1


def real_metrics(meter: Meter) -> dict[str, Any]:
    import anthropic
    from openai import AsyncOpenAI
    from ragas.embeddings import OpenAIEmbeddings
    from ragas.llms import llm_factory
    from ragas.metrics import collections as rc

    async def on_response(response: Any) -> None:
        if response.request.url.path.endswith("/messages") and response.status_code == 200:
            await response.aread()
            meter.add(response.json().get("usage") or {})

    client = anthropic.AsyncAnthropic(
        http_client=anthropic.DefaultAsyncHttpxClient(event_hooks={"response": [on_response]})
    )
    llm = llm_factory(HAIKU, provider="anthropic", client=client, max_tokens=MAX_TOKENS)
    embeddings = OpenAIEmbeddings(client=AsyncOpenAI(), model=EMBEDDINGS)
    return {
        "faithfulness": rc.Faithfulness(llm=llm),
        "answer_accuracy": rc.AnswerAccuracy(llm=llm),
        "context_precision": rc.ContextPrecision(llm=llm),
        "context_recall": rc.ContextRecall(llm=llm),
        "answer_relevancy": rc.AnswerRelevancy(llm=llm, embeddings=embeddings),
        "agent_goal_accuracy": rc.AgentGoalAccuracyWithReference(llm=llm),
    }


class RagasScorer:
    """The metrics (all, or `only` some) on one answer at a time. One event loop: Ragas's async clients
    outlive each question."""

    def __init__(self, only: Sequence[str] = METRICS) -> None:
        self._meter = Meter()
        self._metrics = {name: m for name, m in real_metrics(self._meter).items() if name in only}
        self._loop = asyncio.new_event_loop()

    def __call__(self, given: Mapping[str, Any] | None) -> dict[str, float | None] | None:
        return self._loop.run_until_complete(score_ragas(given, self._metrics)) if given else None

    @property
    def usd(self) -> float:
        return self._meter.usd

    @property
    def calls(self) -> int:
        return self._meter.calls


# ---------------------------------------------------------------- summaries


def mean(values: Sequence[float | None]) -> float | None:
    kept = [v for v in values if v is not None]
    return round(fmean(kept), 3) if kept else None


def means(records: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Each metric's mean, and how many answers it scored."""
    scored = [r["ragas"] for r in records if r.get("ragas")]
    return {
        m: {"mean": mean([s.get(m) for s in scored]), "n": sum(s.get(m) is not None for s in scored)}
        for m in METRICS
    }
