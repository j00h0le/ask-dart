"""v2's tools on the real database and services, for the command line and the API."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from backend.ingest import store
from backend.lean.tools import Toolbox
from backend.search import hybrid, vector
from backend.search.keyword import SearchFilters
from backend.search.rerank import CachedReranker, VoyageReranker

REPO = Path(__file__).resolve().parents[2]


@contextmanager
def open_toolboxes(base: SearchFilters | None = None) -> Iterator[Callable[[], Toolbox]]:
    """Makes a toolbox per question, on one pool: hybrid search with BGE-M3 (loaded here, outside any
    question's time limit) and Voyage reranking, cached on disk. `base` narrows every tool
    to its filings (the evals' snapshot). Safe to use from parallel threads."""
    embedder = vector.default_embedder()
    embedder.embed(["warm-up"])
    with store.open_pool() as pool:

        def search(query, filters, k):
            with pool.connection() as conn:
                return hybrid.search_hybrid(conn, query, filters, k, embedder=embedder)

        reranker = CachedReranker(VoyageReranker.from_env())
        yield lambda: Toolbox(db=pool, search=search, reranker=reranker, base=base)
