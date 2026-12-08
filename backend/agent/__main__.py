"""Ask one question from the command line (tasks 6a.8, L.15):

    uv run --group embed python -m backend.agent "삼성전자의 2025년 영업이익률은?"
    uv run --group embed python -m backend.agent --thread t1 "LG 매출 알려줘"
    uv run --group embed python -m backend.agent --thread t1 "화학 쪽"

With `--thread`, questions with the same id are one conversation, kept in Postgres between runs (apart
from v2's); a question after an ask-back is the reply to it.

Needs the local stack (`SUPABASE_DB_URL`), `ANTHROPIC_API_KEY` (and `OPENAI_API_KEY` for the fallback)
and `VOYAGE_API_KEY` in `.env`. Searches the whole local corpus; relative periods resolve against the
eval snapshot's "as of" date. The embedding model loads before the question starts, so its load time
doesn't count against the question's time cap. Steps go to stderr, the answer to stdout. With
`LANGFUSE_TRACING_ENABLED=true` the question is traced to Langfuse (task 6a.16). `--agent` runs agent
mode (task 6b.7): the research loop (task 6b.8), each tool call printed as a step, within agent mode's
own caps ($0.08, 150 s).
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from backend import tracing
from backend.agent.graph import Deps, Result, answer_question
from backend.memory.checkpointer import open_checkpointer

REPO = Path(__file__).resolve().parents[2]


def real_deps(db: Any) -> Deps:
    """The app's dependencies: hybrid search with BGE-M3 on a connection borrowed from `db` per search
    (a pool, so parallel branches each get their own; ADR 0061), Voyage reranking (cached on disk), the
    model roles, the research loop."""
    from backend.agent.research import research
    from backend.agent.resolve import Coverage
    from backend.ingest.corpus import EVAL_SNAPSHOT
    from backend.llm.call import providers_from_env, require_keys
    from backend.llm.settings import ROLES
    from backend.search import hybrid, vector
    from backend.search.rerank import CachedReranker, VoyageReranker

    require_keys([ROLES[r] for r in ("understand", "research", "best_effort", "generate", "verify")])
    embedder = vector.default_embedder()
    embedder.embed(["warm-up"])  # load the model now, outside the question's time cap

    def search(query, filters, k):
        with db.connection() as conn:
            return hybrid.search_hybrid(conn, query, filters, k, embedder=embedder)

    return Deps(
        coverage=Coverage.from_snapshot(EVAL_SNAPSHOT),
        providers=providers_from_env(),
        search=search,
        reranker=CachedReranker(VoyageReranker.from_env()),  # data/cache/rerank (ADR 0061 decision 8)
        db=db,
        research=research,  # agent mode's research loop (task 6b.8)
    )


def render(result: Result) -> str:
    cost = result.spend.get("spent_usd", 0.0)
    return f"{result.text}\n\n— {result.outcome} · {result.seconds:.1f} s · ${cost:.4f}"


def main(
    argv: Sequence[str] | None = None,
    *,
    deps: Callable[[Any], Deps] = real_deps,
    open_memory: Callable[[], AbstractContextManager[Any]] = open_checkpointer,
) -> int:
    parser = argparse.ArgumentParser(prog="python -m backend.agent", description="Ask one question.")
    parser.add_argument("question")
    parser.add_argument("--agent", action="store_true", help="agent mode: the research loop (task 6b.7)")
    parser.add_argument("--thread", help="a conversation's id: a later question with it is a follow-up")
    args = parser.parse_args(argv)
    load_dotenv(REPO / ".env")
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr, format="%(levelname)s %(name)s %(message)s")

    def step(node: str, summary: str) -> None:
        print(f"· {summary}", file=sys.stderr, flush=True)

    from backend.ingest import store

    with open_memory() if args.thread else nullcontext() as memory, store.open_pool() as pool:
        mode = "agent" if args.agent else "pipeline"
        built = deps(pool)
        if args.agent and built.research is None:
            print("agent mode needs the research loop (task 6b.8); nothing was asked", file=sys.stderr)
            return 2
        built.memory = memory
        result = answer_question(args.question, deps=built, on_step=step, mode=mode, thread_id=args.thread)
    tracing.flush()  # with LANGFUSE_TRACING_ENABLED=true: send the trace before the process exits
    print(render(result))
    return 1 if result.outcome == "error" else 0


if __name__ == "__main__":
    sys.exit(main())
