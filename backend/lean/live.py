"""v2's tools on the real database and services, for the command line and the API."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from backend.ingest import store
from backend.lean.tools import Toolbox
from backend.search import hybrid, vector
from backend.search.embed import Embedder
from backend.search.keyword import SearchFilters
from backend.search.rerank import CachedReranker, VoyageReranker

REPO = Path(__file__).resolve().parents[2]


def warm_embedder() -> Embedder:
    embedder = vector.default_embedder()
    embedder.embed(["warm-up"])
    return embedder


class BackgroundEmbedder:
    """BGE-M3, loading in a thread of its own from the moment this is made (ADR 0082)."""

    def __init__(self, load: Callable[[], Embedder] = warm_embedder):
        pool = ThreadPoolExecutor(1, thread_name_prefix="load-embedder")
        self._loading = pool.submit(load)
        pool.shutdown(wait=False)  # no more work for it: its thread ends with the load

    def wait(self) -> Embedder:
        """The loaded model; raises what the load raised."""
        return self._loading.result()

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return self.wait().embed(texts)


@contextmanager
def open_toolboxes(
    base: SearchFilters | None = None, embedder: Embedder | None = None
) -> Iterator[Callable[[], Toolbox]]:
    """Makes a toolbox per question, on one pool: hybrid search with BGE-M3 (loaded here unless given,
    outside any question's time limit) and Voyage reranking, cached on disk. `base` narrows every tool
    to its filings (the evals' snapshot). Safe to use from parallel threads."""
    embedder = embedder or warm_embedder()
    with store.open_pool() as pool:

        def search(query, filters, k):
            with pool.connection() as conn:
                return hybrid.search_hybrid(conn, query, filters, k, embedder=embedder)

        reranker = CachedReranker(VoyageReranker.from_env())
        yield lambda: Toolbox(db=pool, search=search, reranker=reranker, base=base)
