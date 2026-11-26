"""Reciprocal Rank Fusion (RRF): merge ranked lists by rank position alone (SPEC §10.2, task 4.5).

Each list adds 1 / (k + rank) to every key it holds (rank 1 = best), so a key found by several
lists rises, and the lists' own score scales (BM25, cosine similarity) never meet. k = 60 is the
value from the original paper (Cormack, Clarke and Büttcher, SIGIR 2009). A list can carry a
weight (its term becomes weight / (k + rank)): hybrid search uses k = 40 with the vector list × 2,
the setting that passed ADR 0038's pre-registered test (task 4.6).

    rrf([[keyword ids...], [vector ids...]], k=40, weights=(1, 2))
        ->  [Fused(key, score, ranks=(kw_rank, vec_rank)), ...]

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


def rrf(
    lists: Sequence[Iterable[Hashable]], k: int = DEFAULT_K, weights: Sequence[float] | None = None
) -> list[Fused]:
    """Every key of every list, best first. A key repeated within one list counts once, at its best
    rank. With `weights`, list i adds weights[i] / (k + rank) (default: 1 each). Equal scores go to
    the key with the stronger single term (with equal weights, the better single rank), then to the
    key whose strongest term comes from the earlier list, so the order never depends on hashing."""
    if k <= 0:
        raise ValueError(f"k must be positive, got {k}")
    weights = tuple(weights) if weights is not None else (1.0,) * len(lists)
    if len(weights) != len(lists):
        raise ValueError(f"one weight per list: {len(weights)} weights for {len(lists)} lists")
    if any(w <= 0 for w in weights):
        raise ValueError(f"weights must be positive, got {weights}")
    ranks: dict[Hashable, list[int | None]] = {}
    for i, keys in enumerate(lists):
        for rank, key in enumerate(keys, start=1):
            slots = ranks.setdefault(key, [None] * len(lists))
            if slots[i] is None:
                slots[i] = rank
    scored = []
    for key, slots in ranks.items():
        terms = [w / (k + r) if r is not None else 0.0 for w, r in zip(weights, slots, strict=True)]
        strongest = max(terms)
        fused = Fused(key, sum(terms), tuple(slots))
        scored.append(((-fused.score, -strongest, terms.index(strongest)), fused))
    return [f for _, f in sorted(scored, key=lambda pair: pair[0])]
