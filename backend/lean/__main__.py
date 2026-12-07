"""Ask the lean agent one question, or for a report, from the command line (tasks L.4, L.9, L.11):

    uv run --group embed python -m backend.lean "삼성전자의 2025년 영업이익률은?"
    uv run --group embed python -m backend.lean --report "삼성전자의 2025년 실적을 보고서로 정리해줘"
    uv run --group embed python -m backend.lean --thread t1 "그럼 2024년은?"

With `--thread`, questions with the same id are one conversation, kept in Postgres between runs.
Needs the local stack (`SUPABASE_DB_URL`), `ANTHROPIC_API_KEY` and `VOYAGE_API_KEY` in `.env`. Searches
the whole local corpus. Prints the checked answer, the sources it cites (with DART viewer links) and the
tool trace; a report numbers its sources. With
`LANGFUSE_TRACING_ENABLED=true` the question is traced to Langfuse.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from backend import tracing
from backend.agent.citations import RCEPT_NO, dart_url
from backend.lean.agent import Mode, Result, answer
from backend.lean.check import cited_ids
from backend.memory.checkpointer import open_checkpointer

REPO = Path(__file__).resolve().parents[2]

Setup = Callable[..., AbstractContextManager[tuple[Any, Any]]]


@contextmanager
def real_setup(mode: Mode = "answer") -> Iterator[tuple[Any, Any]]:
    """Sonnet and a toolbox on the local database: hybrid search with BGE-M3 (loaded before the
    question, outside its time limit) and Voyage reranking, cached on disk."""
    from backend.ingest import store
    from backend.lean.agent import new_model
    from backend.lean.tools import Toolbox
    from backend.search import hybrid, vector
    from backend.search.rerank import CachedReranker, VoyageReranker

    embedder = vector.default_embedder()
    embedder.embed(["warm-up"])
    with store.open_pool() as pool:

        def search(query, filters, k):
            with pool.connection() as conn:
                return hybrid.search_hybrid(conn, query, filters, k, embedder=embedder)

        reranker = CachedReranker(VoyageReranker.from_env())
        yield new_model(mode=mode), Toolbox(db=pool, search=search, reranker=reranker)


def _args(args: dict[str, Any]) -> str:
    return ", ".join(f"{k}={v!r}" for k, v in args.items() if v not in (None, "", [], False))


def render(result: Result) -> str:
    ids = cited_ids(result.answer, result.registry)
    # a report cites many sources: short numbers keep its table and sentences readable
    shown = {sid: str(n) if result.report else sid for n, sid in enumerate(ids, 1)}
    text = result.answer
    if result.report:
        for sid, n in shown.items():
            text = text.replace(f"[{sid}]", f"[{n}]")
    lines = [text or "(no answer)"]
    if result.candidates:
        lines.append(f"Candidates: {', '.join(result.candidates)}")
    lines += ["", "Sources"]
    for sid in ids:
        s = result.registry.get(sid)
        if s is None:
            continue
        where = " · ".join(x for x in (s.company, s.report, s.period, s.section, s.basis) if x)
        link = f" · {dart_url(s.rcept_no)}" if RCEPT_NO.fullmatch(s.rcept_no) else ""
        lines.append(f"  [{shown[sid]}] {where}{link}")
    lines += ["", "Tool trace"]
    lines += [
        f"  {i}. {t.name}({_args(t.args)}){'' if t.ok else ' · error'}" for i, t in enumerate(result.trace, 1)
    ]
    stop = result.stop or "done"
    lines += [
        "",
        f"— {result.outcome} · {stop} · {result.steps} steps · {result.seconds:.1f} s · ${result.usd:.4f}"
        f" · {result.cut} cut",
    ]
    return "\n".join(lines)


def main(
    argv: Sequence[str] | None = None,
    *,
    setup: Setup = real_setup,
    open_memory: Callable[[], AbstractContextManager[Any]] = open_checkpointer,
) -> int:
    parser = argparse.ArgumentParser(prog="python -m backend.lean", description="Ask the lean agent.")
    parser.add_argument("question")
    parser.add_argument("--report", action="store_true", help="write a report instead of an answer")
    parser.add_argument("--thread", help="a conversation's id: a later question with it is a follow-up")
    args = parser.parse_args(argv)
    load_dotenv(REPO / ".env")
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr, format="%(levelname)s %(name)s %(message)s")
    mode: Mode = "report" if args.report else "answer"
    with (
        open_memory() if args.thread else nullcontext() as memory,
        setup(**({"mode": mode} if args.report else {})) as (model, toolbox),
    ):
        result = answer(
            args.question, model=model, toolbox=toolbox, mode=mode, memory=memory, thread_id=args.thread
        )
    tracing.flush()  # send the trace before the process exits
    print(render(result))
    return 0 if result.answer else 1


if __name__ == "__main__":
    sys.exit(main())
