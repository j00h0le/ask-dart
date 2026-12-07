"""The lean agent's eval (task L.5): the lean agent on the test set and probes, scored by our code checks
and by Ragas, saved as an answer run that `evals.compare` reads.

    uv run --group embed python -m evals.lean [--set development probe] [--ids <id> ...] [--limit N]
        [--no-ragas] [--max-spend 10]

Needs the local stack and `ANTHROPIC_API_KEY`, `VOYAGE_API_KEY`, `OPENAI_API_KEY` (Ragas's embeddings).
Searches only the frozen corpus snapshot's filings (the toolbox's `base`). Never the held-out set.

**Per question** (`record`), in the answer-run format (`evals.answer.score`'s field names, where they
mean the same):
- **outcome** from the agent's label (answer, partial, refuse, clarify; error when no reply
  came), right as `evals.answer.outcome_ok` says: an ask-back must name the gold candidates (company
  names resolved to stock codes).
- **numbers:** `evals.answer.number_check` on the answer text of an answer or partial; a refusal or
  error matches nothing.
- **ragas:** on answers and partials where one is expected (a refusal has nothing to grade):
  faithfulness, factual correctness and agent goal accuracy against the gold answer, context precision
  and recall over the texts the tools returned, answer relevancy. Our own judge (`evals/judge.py`) is
  not run: Ragas replaces it for lean (owner, 2026-12-06), so `judged` is false and `compare` refuses
  `--metric correct` on these runs; `outcome` and `number` compare across lean and baseline runs.
  Tool-call accuracy is left out: it needs gold tool calls, which the locked test set doesn't hold
  (owner, 2026-12-06).
- A metric that fails (a model or parsing error) scores None and is logged; it is never folded into a
  mean as 0.

**Spend:** the agent's own cost per question, plus Ragas's Haiku calls metered from each reply's usage
(an httpx response hook on the Anthropic client). The run stops before the next question once the two
together reach `--max-spend`. OpenAI embedding calls (a few short texts a question) are not metered.

Messages for the agent metrics are converted here, not with `ragas.integrations.langgraph`, whose
converter reads OpenAI-style tool calls from `additional_kwargs` and string content only; Anthropic
replies carry content blocks and `AIMessage.tool_calls`.

Sources (ragas 0.4.4, read from the installed source 2026-12-06): `ragas.metrics.collections`
`Faithfulness`, `FactualCorrectness`, `ContextPrecision` (with reference), `ContextRecall`,
`AnswerRelevancy(llm, embeddings)`, `AgentGoalAccuracyWithReference`, each `await m.ascore(...)` →
`MetricResult.value`; `ragas.llms.llm_factory(model, provider="anthropic", client=AsyncAnthropic())`;
`ragas.embeddings.OpenAIEmbeddings(client=AsyncOpenAI(), model=...)` (`embedding_factory` warns it is
deprecated); `ragas.messages`
`HumanMessage`, `AIMessage(tool_calls=[ToolCall(name, args)])`, `ToolMessage`. The collections API is
the current one: https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/agents/ and
https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/factual_correctness/ mark the
`ragas.metrics` sample API deprecated in 0.4, removed in 1.0.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import json
import logging
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from statistics import fmean
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage

from backend.agent.resolve import resolve_company
from backend.lean.agent import SPEC, Caps, Mode, Result
from backend.lean.tools import Registry
from backend.llm.settings import HAIKU, HAIKU_PRICE
from evals.answer import CONTEXT_FIGURES, number_check, outcome_ok, select, testset_sha256
from evals.testset import Question

log = logging.getLogger("lean_eval")

REPO = Path(__file__).resolve().parents[1]
PROMPT = REPO / "backend" / "lean" / "prompt.md"
ANSWERED = ("answer", "partial")
EMBEDDINGS = "text-embedding-3-small"
RAGAS_MAX_TOKENS = 4096

# each metric's `ascore` inputs; "messages" goes in as the agent metric's `user_input`
INPUTS: dict[str, tuple[str, ...]] = {
    "faithfulness": ("user_input", "response", "retrieved_contexts"),
    "factual_correctness": ("response", "reference"),
    "context_precision": ("user_input", "reference", "retrieved_contexts"),
    "context_recall": ("user_input", "retrieved_contexts", "reference"),
    "answer_relevancy": ("user_input", "response"),
    "agent_goal_accuracy": ("messages", "reference"),
}
METRICS = tuple(INPUTS)

Ask = Callable[[Question], Result]
Scorer = Callable[[Question, Result], dict[str, float | None] | None]


# ---------------------------------------------------------------- per question


def candidate_codes(names: Sequence[str]) -> set[str]:
    """An ask-back's company names as stock codes; a name that isn't one covered company is dropped."""
    codes = set()
    for name in names:
        match = resolve_company(name)
        if match.status == "covered":
            codes.add(match.companies[0].stock_code)
    return codes


def record(q: Question, result: Result, ragas: Mapping[str, float | None] | None, error: str | None = None):
    error = error or (result.stop or "no_reply" if result.outcome == "error" else None)
    answered = error is None and result.outcome in ANSWERED
    codes = candidate_codes(result.candidates)
    return {
        "id": q.id,
        "set": q.set,
        "split": q.split,
        "language": q.language,
        "type": q.type,
        "expected": q.outcome,
        "outcome": result.outcome,
        "error": error,
        "outcome_ok": error is None and outcome_ok(q, result.outcome, codes),
        "candidates": sorted(codes),
        "text": result.answer,
        "numbers": number_check(q, result.answer if answered else ""),
        "judge": None,
        "ragas": dict(ragas) if ragas is not None else None,
        "mode": "lean",
        "stop": result.stop,
        "cut": result.cut,
        "cut_sentences": list(result.cut_sentences),
        "cost_usd": round(result.usd, 6),
        "seconds": result.seconds,
        "steps": result.steps,
        "tool_calls": len(result.trace),
        "tool_errors": sum(not t.ok for t in result.trace),
        "tools": [t.name for t in result.trace],
        "calls": [asdict(t) for t in result.trace],
        "sources": len(result.registry.ids()),
    }


# ---------------------------------------------------------------- Ragas


def ragas_messages(messages: Sequence[AnyMessage]) -> list[Any]:
    """LangChain messages as Ragas's own classes: text content, and tool calls by name and args."""
    from ragas.messages import AIMessage as RAI
    from ragas.messages import HumanMessage as RHuman
    from ragas.messages import ToolCall
    from ragas.messages import ToolMessage as RTool

    out: list[Any] = []
    for m in messages:
        if isinstance(m, AIMessage):
            calls = [ToolCall(name=c["name"], args=dict(c.get("args") or {})) for c in m.tool_calls]
            out.append(RAI(content=m.text, tool_calls=calls or None))
        elif isinstance(m, ToolMessage):
            out.append(RTool(content=m.text))
        elif isinstance(m, HumanMessage):
            out.append(RHuman(content=m.text))
    return out


def ragas_inputs(q: Question, result: Result) -> dict[str, Any] | None:
    """What the metrics read; None when there is nothing to grade (not an answer or partial, or none
    was expected)."""
    if result.outcome not in ANSWERED or q.outcome not in ANSWERED or not result.answer:
        return None
    contexts = [s.text for sid in result.registry.ids() if (s := result.registry.get(sid)) is not None]
    return {
        # a follow-up reads as one question only with its earlier user turns
        "user_input": "\n".join([*(t.text for t in q.turns if t.role == "user"), q.question]),
        "response": result.answer,
        "retrieved_contexts": contexts,
        "reference": q.answer,
        "messages": ragas_messages(result.messages),
    }


async def _one(name: str, metric: Any, inputs: Mapping[str, Any]) -> float | None:
    kwargs = {("user_input" if k == "messages" else k): inputs[k] for k in INPUTS[name]}
    try:
        value = (await metric.ascore(**kwargs)).value
    except Exception as e:  # a model or parsing error: unscored, never 0
        log.warning("ragas_metric_failed", extra={"fields": {"metric": name, "error": type(e).__name__}})
        return None
    return None if value is None else round(float(value), 4)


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


def real_metrics(meter: Meter, max_tokens: int = RAGAS_MAX_TOKENS) -> dict[str, Any]:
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
    llm = llm_factory(HAIKU, provider="anthropic", client=client, max_tokens=max_tokens)
    embeddings = OpenAIEmbeddings(client=AsyncOpenAI(), model=EMBEDDINGS)
    return {
        "faithfulness": rc.Faithfulness(llm=llm),
        "factual_correctness": rc.FactualCorrectness(llm=llm),
        "context_precision": rc.ContextPrecision(llm=llm),
        "context_recall": rc.ContextRecall(llm=llm),
        "answer_relevancy": rc.AnswerRelevancy(llm=llm, embeddings=embeddings),
        "agent_goal_accuracy": rc.AgentGoalAccuracyWithReference(llm=llm),
    }


# ---------------------------------------------------------------- the run


def run(
    questions: Sequence[Question],
    ask: Ask,
    scorer: Scorer,
    *,
    max_spend: float,
    spent: Callable[[], float] = lambda: 0.0,  # Ragas's spend so far
    make: Callable[..., dict[str, Any]] = record,
) -> tuple[list[dict[str, Any]], str | None]:
    records: list[dict[str, Any]] = []
    for i, q in enumerate(questions, 1):
        total = sum(r["cost_usd"] for r in records) + spent()
        if total >= max_spend:
            return records, f"spend limit ${max_spend} reached (${total:.2f}) after {len(records)} questions"
        try:
            result = ask(q)
        except Exception as e:  # one question's crash is recorded; the run goes on
            log.error("lean_question_failed", exc_info=e, extra={"fields": {"id": q.id}})
            records.append(make(q, Result("", None, (), Registry()), None, error=type(e).__name__))
            continue
        rec = make(q, result, scorer(q, result))
        records.append(rec)
        print(
            f"[{i}/{len(questions)}] {q.id} {rec['outcome']} ok={rec['outcome_ok']} "
            f"${rec['cost_usd']:.3f} {rec['seconds']:.0f}s",
            file=sys.stderr,
        )
    return records, None


def _mean(values: Sequence[float | None]) -> float | None:
    kept = [v for v in values if v is not None]
    return round(fmean(kept), 3) if kept else None


def summarise(records: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per set and overall: outcome and number rates, each Ragas metric's mean (with how many it
    scored), cost and time. Description only; headline claims come from `evals.compare`."""
    groups: dict[str, list[dict[str, Any]]] = {"all": list(records)}
    for r in records:
        groups.setdefault(r["set"], []).append(r)
    out = {}
    for name, rs in groups.items():
        numbers = [float(r["numbers"]["ok"]) for r in rs if r["numbers"]]
        scored = [r["ragas"] for r in rs if r["ragas"]]
        out[name] = {
            "n": len(rs),
            "outcome": _mean([float(r["outcome_ok"]) for r in rs]),
            "numbers": _mean(numbers),
            "errors": sum(r["error"] is not None for r in rs),
            "ragas": {
                m: {"mean": _mean([s.get(m) for s in scored]), "n": sum(s.get(m) is not None for s in scored)}
                for m in METRICS
            },
            "cost_usd": round(sum(r["cost_usd"] for r in rs), 4),
            "seconds_mean": _mean([r["seconds"] for r in rs]),
        }
    return out


def result_file(
    records: Sequence[dict[str, Any]], stopped: str | None, total: int, meta: Mapping[str, Any]
) -> dict[str, Any]:
    return {
        "kind": "answer",
        "mode": "lean",
        "created": datetime.now().isoformat(timespec="seconds"),
        "judged": False,  # Ragas, not our judge: `compare --metric correct` refuses this run
        **meta,
        "stopped": stopped,
        "complete": stopped is None and len(records) == total,
        "summary": summarise(records),
        "questions": list(records),
    }


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_meta(args: argparse.Namespace) -> dict[str, Any]:
    from backend.llm.record import git_state
    from evals.snapshot import SNAPSHOT_PATH

    return {
        "sets": args.set,
        "ids": args.ids,
        "limit": args.limit,
        "testset": {"sha256": testset_sha256(args.set)},
        "snapshot": {"sha256": _sha256(SNAPSHOT_PATH)},
        "context_figures": {"sha256": _sha256(CONTEXT_FIGURES)},
        "record": {
            "git": git_state(REPO),
            "models": {
                "agent": asdict(SPEC),
                "ragas": None if args.no_ragas else {"model": HAIKU, "embeddings": EMBEDDINGS},
            },
            "prompts": {"files": {"backend/lean/prompt.md": _sha256(PROMPT)}},
            "caps": asdict(Caps()),
        },
    }


@contextlib.contextmanager
def real_ask(mode: Mode = "answer") -> Iterator[Ask]:
    """The lean agent as `backend.lean`'s CLI builds it, a fresh toolbox each question, narrowed to the
    corpus snapshot; a follow-up's recorded turns go in as history."""
    from backend.ingest import store
    from backend.lean.agent import answer, new_model
    from backend.lean.tools import Toolbox
    from backend.search import hybrid, vector
    from backend.search.keyword import SearchFilters
    from backend.search.rerank import CachedReranker, VoyageReranker
    from evals.snapshot import load_snapshot

    base = SearchFilters(rcept_nos=load_snapshot().rcept_nos)
    embedder = vector.default_embedder()
    embedder.embed(["warm-up"])
    reranker = CachedReranker(VoyageReranker.from_env())
    model = new_model(mode=mode)
    with store.open_pool() as pool:

        def search(query, filters, k):
            with pool.connection() as conn:
                return hybrid.search_hybrid(conn, query, filters, k, embedder=embedder)

        def ask(q: Question) -> Result:
            toolbox = Toolbox(db=pool, search=search, reranker=reranker, base=base)
            history = tuple((t.role, t.text) for t in q.turns)
            return answer(q.question, model=model, toolbox=toolbox, history=history, mode=mode)

        yield ask


def main(argv: Sequence[str] | None = None) -> int:
    from dotenv import load_dotenv

    from backend import tracing

    parser = argparse.ArgumentParser(prog="python -m evals.lean", description="Eval the lean agent.")
    parser.add_argument("--set", nargs="+", default=["development", "probe"])
    parser.add_argument("--ids", nargs="+")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--no-ragas", action="store_true")
    parser.add_argument("--max-spend", type=float, default=10.0, help="agent plus Ragas, in dollars")
    parser.add_argument("--out", type=Path, default=REPO / "evals" / "results")
    args = parser.parse_args(argv)
    load_dotenv(REPO / ".env")
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr, format="%(levelname)s %(name)s %(message)s")
    questions = select(args.set, args.ids, args.limit)
    meta = run_meta(args)  # before the run: the commit it ran on
    meter = Meter()
    loop = asyncio.new_event_loop()  # one loop: Ragas's async clients outlive each question
    metrics = {} if args.no_ragas else real_metrics(meter)

    def scorer(q: Question, result: Result) -> dict[str, float | None] | None:
        inputs = ragas_inputs(q, result) if metrics else None
        return loop.run_until_complete(score_ragas(inputs, metrics)) if inputs else None

    with real_ask() as ask:
        records, stopped = run(questions, ask, scorer, max_spend=args.max_spend, spent=lambda: meter.usd)
    tracing.flush()
    result = result_file(records, stopped, len(questions), meta)
    result["spend"] = {
        "agent_usd": round(sum(r["cost_usd"] for r in records), 4),
        "ragas_usd": meter.usd,
        "ragas_calls": meter.calls,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%dT%H%M%S")
    path = args.out / f"{stamp}_answer_lean_{'-'.join(args.set)}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {"spend": result["spend"], "summary": result["summary"]["all"]}, ensure_ascii=False, indent=1
        )
    )
    print(f"saved {path}" + (f" (stopped: {stopped})" if stopped else ""))
    return 0 if result["complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
