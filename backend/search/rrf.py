"""Reciprocal Rank Fusion (RRF): merge ranked lists by rank position alone (SPEC §10.2, task 4.5).

Each list adds 1 / (k + rank) to every key it holds (rank 1 = best), so a key found by several
lists rises, and the lists' own score scales (BM25, cosine similarity) never meet. k = 60 is the
value from the original paper (Cormack, Clarke and Büttcher, SIGIR 2009); a fusion spike found no
tuned setting that beats it on the reranker's pool (ADR 0038, research/findings/fusion-spike.md).

    rrf([[keyword ids...], [vector ids...]])  ->  [Fused(key, score, ranks=(kw_rank, vec_rank)), ...]

Pure function: no database, no model.
"""

from __future__ import annotations

from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass

DEFAULT_K = 60


@dataclass(frozen=True)
class Fused:
    """One key after fusion: its RRF score and its 1-based rank in each input list (None where the
    list didn't hold it), in the order the lists were given."""

    key: Hashable
    score: float
    ranks: tuple[int | None, ...]


def rrf(lists: Sequence[Iterable[Hashable]], k: int = DEFAULT_K) -> list[Fused]:
    """Every key of every list, best first. A key repeated within one list counts once, at its best
    rank. Equal scores go to the better single rank, then to the key whose best rank sits in the
    earlier list, so the order never depends on hashing."""
    if k <= 0:
        raise ValueError(f"k must be positive, got {k}")
    ranks: dict[Hashable, list[int | None]] = {}
    for i, keys in enumerate(lists):
        for rank, key in enumerate(keys, start=1):
            slots = ranks.setdefault(key, [None] * len(lists))
            if slots[i] is None:
                slots[i] = rank
    fused = [
        Fused(key, sum(1 / (k + r) for r in slots if r is not None), tuple(slots))
        for key, slots in ranks.items()
    ]
    return sorted(fused, key=_order)


def _order(f: Fused) -> tuple[float, int, int]:
    best = min(r for r in f.ranks if r is not None)
    return (-f.score, best, f.ranks.index(best))
