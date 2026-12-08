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
- **ragas:** `evals/ragas_scores.py`, the same for v1 (task L.8), over the texts the tools returned. Our own
  judge (`evals/judge.py`) is not run: Ragas replaces it for lean (owner, 2026-12-06), so `judged` is false
  and `compare` refuses `--metric correct` on these runs. Tool-call accuracy is left out: it needs gold
  tool calls, which the locked test set doesn't hold (owner, 2026-12-06).

**Spend:** the agent's own cost per question plus Ragas's. The run stops before the next question once the
two together reach `--max-spend`.

Messages for the agent metrics are converted here, not with `ragas.integrations.langgraph`, whose
converter reads OpenAI-style tool calls from `additional_kwargs` and string content only; Anthropic
replies carry content blocks and `AIMessage.tool_calls`.

Sources: `ragas.messages` `HumanMessage`, `AIMessage(tool_calls=[ToolCall(name, args)])`, `ToolMessage` (ragas
0.4.4, installed source), https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/agents/; the
rest of Ragas is in `evals/ragas_scores.py`.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import logging
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage

from backend.agent.resolve import resolve_company
from backend.lean.agent import SPEC, Caps, Mode, Result
from backend.lean.check import without_cut_note
from backend.lean.tools import Registry, Source, Toolbox
from evals import ragas_scores
from evals.answer import ANSWERED, CONTEXT_FIGURES, number_check, outcome_ok, select, testset_sha256
from evals.ragas_scores import mean as _mean
from evals.testset import Question

log = logging.getLogger("lean_eval")

REPO = Path(__file__).resolve().parents[1]
PROMPT = REPO / "backend" / "lean" / "prompt.md"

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
            out.append(RAI(content=without_cut_note(m.text), tool_calls=calls or None))
        elif isinstance(m, ToolMessage):
            out.append(RTool(content=m.text))
        elif isinstance(m, HumanMessage):
            out.append(RHuman(content=m.text))
    return out


def _context(s: Source) -> str:
    """A source as Ragas reads it: its text under the company and report the tool's reply named. Alone, a
    figure's line names no company, and a right answer reads as unsupported (checkpoint 6b)."""
    return " · ".join(p for p in (s.company, s.report, s.period, s.section, s.basis) if p) + f"\n{s.text}"


def ragas_inputs(q: Question, result: Result) -> dict[str, Any] | None:
    contexts = [_context(s) for sid in result.registry.ids() if (s := result.registry.get(sid)) is not None]
    reply = without_cut_note(result.answer)
    return ragas_scores.inputs(q, result.outcome, reply, contexts, lambda: ragas_messages(result.messages))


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


def summarise(records: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per set and overall: outcome and number rates, each Ragas metric's mean (with how many it
    scored), cost and time. Description only; headline claims come from `evals.compare`."""
    groups: dict[str, list[dict[str, Any]]] = {"all": list(records)}
    for r in records:
        groups.setdefault(r["set"], []).append(r)
    out = {}
    for name, rs in groups.items():
        numbers = [float(r["numbers"]["ok"]) for r in rs if r["numbers"]]
        out[name] = {
            "n": len(rs),
            "outcome": _mean([float(r["outcome_ok"]) for r in rs]),
            "numbers": _mean(numbers),
            "errors": sum(r["error"] is not None for r in rs),
            "ragas": ragas_scores.means(rs),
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
                "ragas": None if args.no_ragas else ragas_scores.SETTINGS,
            },
            "prompts": {"files": {"backend/lean/prompt.md": _sha256(PROMPT)}},
            "caps": asdict(Caps()),
        },
    }


@contextlib.contextmanager
def real_toolboxes() -> Iterator[Callable[[], Toolbox]]:
    """Makes a fresh toolbox each call, as `backend.lean`'s CLI builds it, narrowed to the corpus snapshot."""
    from backend.ingest import store
    from backend.search import hybrid, vector
    from backend.search.keyword import SearchFilters
    from backend.search.rerank import CachedReranker, VoyageReranker
    from evals.snapshot import load_snapshot

    base = SearchFilters(rcept_nos=load_snapshot().rcept_nos)
    embedder = vector.default_embedder()
    embedder.embed(["warm-up"])
    reranker = CachedReranker(VoyageReranker.from_env())
    with store.open_pool() as pool:

        def search(query, filters, k):
            with pool.connection() as conn:
                return hybrid.search_hybrid(conn, query, filters, k, embedder=embedder)

        yield lambda: Toolbox(db=pool, search=search, reranker=reranker, base=base)


@contextlib.contextmanager
def real_ask(mode: Mode = "answer") -> Iterator[Ask]:
    """The lean agent with a fresh toolbox each question; a follow-up's recorded turns go in as history."""
    from backend.lean.agent import answer, new_model

    model = new_model(mode=mode)
    with real_toolboxes() as new_toolbox:

        def ask(q: Question) -> Result:
            history = tuple((t.role, t.text) for t in q.turns)
            return answer(q.question, model=model, toolbox=new_toolbox(), history=history, mode=mode)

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
    ragas = None if args.no_ragas else ragas_scores.RagasScorer()

    def scorer(q: Question, result: Result) -> dict[str, float | None] | None:
        return ragas(ragas_inputs(q, result)) if ragas else None

    with real_ask() as ask:
        records, stopped = run(
            questions,
            ask,
            scorer,
            max_spend=args.max_spend,
            spent=lambda: ragas.usd if ragas else 0.0,
        )
    tracing.flush()
    result = result_file(records, stopped, len(questions), meta)
    result["spend"] = {
        "agent_usd": round(sum(r["cost_usd"] for r in records), 4),
        "ragas_usd": ragas.usd if ragas else 0.0,
        "ragas_calls": ragas.calls if ragas else 0,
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
