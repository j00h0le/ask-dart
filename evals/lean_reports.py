"""v2's reports scored on their own small set (task L.10): `report_set.jsonl`, eight requests with gold
figures from DART's stored statements, written before any of them was run and locked like the test set.

    uv run --group embed python -m evals.lean_reports [--ids <id> ...] [--no-ragas] [--max-spend 5]

Needs what `evals.lean` needs, and reads only the frozen corpus snapshot. Built from its pieces (the agent
set-up, the run loop, Ragas and its metered spend).

**Per report** (`record`):
- **outcome** against the expected one (a request with a part the filings don't answer expects a partial).
- **language:** the sentences are in the request's language (added in L.10a: L.10's run missed one).
- **figures:** each gold figure stated anywhere in the report (`evals.answer.figure_matched`: display
  rounding allowed, magnitudes only), and how many of them the key-figures table holds.
- **citations:** cited chunks stored in the snapshot, a calculation's inputs in its place; DART's structured
  report facts have no chunk and are counted apart.
- **removed:** parts the report's own check left out.
- **ragas:** faithfulness and answer relevancy on the sections' sentences. The table is left out (code
  fills it from the sources) and so are the "not found" lines (no claims about a filing).

Known limits: a figure is matched by value, not by the name beside it; eight requests show what goes
wrong, not a rate to compare on.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import sys
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.lean.agent import REPORT_CAPS, REPORT_MAX_TOKENS, SPEC, Result
from backend.lean.check import cited_ids
from backend.lean.report import Report
from backend.lean.tools import Registry
from backend.llm.settings import HAIKU
from evals.answer import ChunkKey, Stored, figure_matched, stored_chunks
from evals.lean import EMBEDDINGS, REPO, Meter, _mean, _sha256, real_ask, real_metrics, run, score_ragas
from evals.testset import Figure

SET = REPO / "evals" / "report_set.jsonl"
METRICS = ("faithfulness", "answer_relevancy")
RAGAS_MAX_TOKENS = 16_000  # faithfulness lists every claim of a report in one reply
OUTCOMES = ("answer", "partial")


@dataclass(frozen=True)
class Request:
    """One report request; `question` and `turns` as the agent's set-up reads a test question."""

    id: str
    language: str
    question: str
    outcome: str
    tests: str  # what the request is there to show
    gold: tuple[dict[str, Any], ...]  # label, value, unit, and the statement row they come from
    turns: tuple[()] = ()

    @property
    def figures(self) -> tuple[Figure, ...]:
        return tuple(Figure(f["label"], f["value"], f["unit"]) for f in self.gold)


def load_requests(path: Path = SET) -> list[Request]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        d = json.loads(line)
        gold = tuple(d.pop("figures"))
        if d["outcome"] not in OUTCOMES:
            raise ValueError(f"{d['id']}: outcome {d['outcome']!r}")
        out.append(Request(**d, gold=gold))
    if len({r.id for r in out}) != len(out):
        raise ValueError("a request id is used twice")
    return out


# ---------------------------------------------------------------- per report


def _sentences(report: Report) -> str:
    return "\n".join(s.text for section in report.sections for s in section.sentences)


def _cells(report: Report) -> str:
    rows = report.table.rows if report.table else []
    return "\n".join(c.value for row in rows for c in row.cells if c)


def figure_check(request: Request, report: Report | None) -> dict[str, Any]:
    english = request.language == "en"
    table = _cells(report) if report else ""
    text = f"{table}\n{_sentences(report)}" if report else ""
    missed = [f.label for f in request.figures if not figure_matched(f, text, english)]
    return {
        "gold": len(request.figures),
        "found": len(request.figures) - len(missed),
        "in_table": sum(figure_matched(f, table, english) for f in request.figures),
        "missed": missed,
    }


def language_ok(request: Request, report: Report) -> bool:
    """The sentences are mostly in the request's language, by letters: names and terms may be in the other."""
    text = _sentences(report)
    korean = sum("가" <= c <= "힣" for c in text) > sum(c.isascii() and c.isalpha() for c in text)
    return korean is (request.language == "ko")


def citation_check(report: Report, registry: Registry, stored: Stored) -> dict[str, Any]:
    todo = [i for section in report.sections for s in section.sentences for i in s.ids]
    todo += [c.id for row in (report.table.rows if report.table else []) for c in row.cells if c]
    chunks: dict[str, ChunkKey | None] = {}  # None: not a chunk's id, so never stored
    facts: set[str] = set()
    seen: set[str] = set()
    while todo:
        i = todo.pop(0)
        if i in seen:
            continue
        seen.add(i)
        source = registry.get(i)
        if source and source.kind == "calc":
            todo += [x for x in cited_ids(source.text, registry) if x != i]
        elif source and source.kind == "fact":
            facts.add(i)
        else:
            rcept_no, _, rest = i.partition("#")
            index = rest.split(":", 1)[0]
            chunks[i] = (rcept_no, int(index)) if source and index.isdecimal() else None
    keys = {k for k in chunks.values() if k}
    found = stored(keys) if keys else set()
    not_stored = [i for i, k in chunks.items() if k not in found]
    return {
        "chunks": len(chunks),
        "stored": len(chunks) - len(not_stored),
        "not_stored": not_stored,
        "report_facts": len(facts),
    }


def record(
    request: Request,
    result: Result,
    ragas: Mapping[str, float | None] | None,
    error: str | None = None,
    *,
    stored: Stored,
) -> dict[str, Any]:
    error = error or (result.stop or "no_reply" if result.outcome == "error" else None)
    report = result.report
    return {
        "id": request.id,
        "language": request.language,
        "expected": request.outcome,
        "outcome": result.outcome,
        "outcome_ok": error is None and report is not None and result.outcome == request.outcome,
        "error": error,
        "language_ok": language_ok(request, report) if report else None,
        "figures": figure_check(request, report),
        "citations": citation_check(report, result.registry, stored) if report else None,
        "removed": report.removed if report else 0,
        "removed_parts": list(result.cut_sentences),
        "missing": report.missing if report else [],
        "ragas": dict(ragas) if ragas is not None else None,
        "stop": result.stop,
        "cost_usd": round(result.usd, 6),
        "seconds": result.seconds,
        "steps": result.steps,
        "calls": [asdict(t) for t in result.trace],
        "report": report.model_dump() if report else None,
        "text": result.answer,
    }


def ragas_inputs(request: Request, result: Result) -> dict[str, Any] | None:
    if result.report is None or not (text := _sentences(result.report)):
        return None
    registry = result.registry
    return {
        "user_input": request.question,
        "response": text,
        "retrieved_contexts": [s.text for i in registry.ids() if (s := registry.get(i)) is not None],
    }


# ---------------------------------------------------------------- the run


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def summarise(records: Sequence[dict[str, Any]]) -> dict[str, Any]:
    figures = {k: sum(r["figures"][k] for r in records) for k in ("gold", "found", "in_table")}
    cited = [r["citations"] for r in records if r["citations"]]
    chunks, stored = sum(c["chunks"] for c in cited), sum(c["stored"] for c in cited)
    scored = [r["ragas"] for r in records if r["ragas"]]
    return {
        "n": len(records),
        "outcome": sum(r["outcome_ok"] for r in records),
        "language": sum(r["language_ok"] is True for r in records),
        "errors": sum(r["error"] is not None for r in records),
        "figures": {**figures, "rate": _rate(figures["found"], figures["gold"])},
        "citations": {"chunks": chunks, "stored": stored, "rate": _rate(stored, chunks)},
        "removed_parts": sum(r["removed"] for r in records),
        "ragas": {
            m: {"mean": _mean([s.get(m) for s in scored]), "n": sum(s.get(m) is not None for s in scored)}
            for m in METRICS
        },
        "cost_usd": round(sum(r["cost_usd"] for r in records), 4),
        "seconds_mean": _mean([r["seconds"] for r in records]),
    }


def run_meta(args: argparse.Namespace) -> dict[str, Any]:
    from backend.llm.record import git_state
    from evals.snapshot import SNAPSHOT_PATH

    prompts = ("backend/lean/prompt.md", "backend/lean/report.md")
    ragas = {"model": HAIKU, "embeddings": EMBEDDINGS, "max_tokens": RAGAS_MAX_TOKENS}
    return {
        "ids": args.ids,
        "report_set": {"sha256": _sha256(SET)},
        "snapshot": {"sha256": _sha256(SNAPSHOT_PATH)},
        "record": {
            "git": git_state(REPO),
            "models": {
                "agent": {**asdict(SPEC), "max_tokens": REPORT_MAX_TOKENS},
                "ragas": None if args.no_ragas else ragas,
            },
            "prompts": {"files": {p: _sha256(REPO / p) for p in prompts}},
            "caps": asdict(REPORT_CAPS),
        },
    }


@contextlib.contextmanager
def real_stored() -> Iterator[Stored]:
    from backend.ingest import store
    from evals.snapshot import load_snapshot

    with store.connect() as conn:
        yield stored_chunks(conn, load_snapshot().rcept_nos)


def main(argv: Sequence[str] | None = None) -> int:
    from dotenv import load_dotenv

    from backend import tracing

    parser = argparse.ArgumentParser(prog="python -m evals.lean_reports", description="Eval v2's reports.")
    parser.add_argument("--ids", nargs="+")
    parser.add_argument("--no-ragas", action="store_true")
    parser.add_argument("--max-spend", type=float, default=5.0, help="agent plus Ragas, in dollars")
    parser.add_argument("--out", type=Path, default=REPO / "evals" / "results")
    args = parser.parse_args(argv)
    load_dotenv(REPO / ".env")
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr, format="%(levelname)s %(name)s %(message)s")
    requests = load_requests()
    if unknown := set(args.ids or ()) - {r.id for r in requests}:
        parser.error(f"unknown ids: {', '.join(sorted(unknown))}")
    requests = [r for r in requests if not args.ids or r.id in args.ids]
    meta = run_meta(args)  # before the run: the commit it ran on
    meter = Meter()
    loop = asyncio.new_event_loop()  # one loop: Ragas's async clients outlive each report
    every = {} if args.no_ragas else real_metrics(meter, max_tokens=RAGAS_MAX_TOKENS)
    metrics = {m: every[m] for m in METRICS if m in every}

    def scorer(request: Request, result: Result) -> dict[str, float | None] | None:
        inputs = ragas_inputs(request, result) if metrics else None
        return loop.run_until_complete(score_ragas(inputs, metrics)) if inputs else None

    with real_stored() as stored, real_ask(mode="report") as ask:

        def make(request: Request, result: Result, ragas: Any, error: str | None = None) -> dict[str, Any]:
            return record(request, result, ragas, error, stored=stored)

        records, stopped = run(
            requests, ask, scorer, max_spend=args.max_spend, spent=lambda: meter.usd, make=make
        )
    tracing.flush()
    agent_usd = round(sum(r["cost_usd"] for r in records), 4)
    saved = {
        "kind": "report",
        "mode": "lean",
        "created": datetime.now().isoformat(timespec="seconds"),
        **meta,
        "stopped": stopped,
        "complete": stopped is None and len(records) == len(requests),
        "spend": {"agent_usd": agent_usd, "ragas_usd": meter.usd, "ragas_calls": meter.calls},
        "summary": summarise(records),
        "reports": records,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"{datetime.now().strftime('%Y-%m-%dT%H%M%S')}_report_lean.json"
    path.write_text(json.dumps(saved, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"spend": saved["spend"], "summary": saved["summary"]}, ensure_ascii=False, indent=1))
    print(f"saved {path}" + (f" (stopped: {stopped})" if stopped else ""))
    return 0 if saved["complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
