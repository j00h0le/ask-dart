"""ADR 0038's pre-registered fusion test (task 4.6). Not part of the app.

On the 54 Korean development questions with sources that neither the embedding-model spike nor the
fusion spike used (listed in research/findings/fusion-spike.md), row `ps` form, exact vector scan:

- A: equal RRF, k = 60 (production `backend.search.hybrid.fuse` at the time; built here with
  `rrf()` and no weights, since task 4.6 made B the production merge)
- B: RRF k = 40 with vector weight 2 (the only alternative, fixed in ADR 0038)
- C: vector alone

Rule (fixed before this ran; if B and C had both passed, ADR 0038 names no order, and this script
would have reported C): B replaces A only if B's paired R@20 against A has its 95% interval
above 0 and B's paired mean R@50 against A is >= 0. C replaces A only if C's paired R@50 against A
has its interval above 0. Anything else keeps A; no other setting is tried on these questions.

Each search's keyword top 100 and vector top 100 are retrieved once with the production search
functions, and all three merges are scored on the same lists.

    uv run --group embed python -m research.spikes.fusion_test
"""

from __future__ import annotations

import json
from pathlib import Path
from statistics import fmean

from backend.ingest import store
from backend.search import embed
from backend.search.hybrid import DEPTH
from backend.search.keyword import Hit, search_keyword
from backend.search.rrf import rrf
from backend.search.vector import search_vector
from evals.run import TESTSET_PATH, CachedEmbedder, in_companies, score_questions
from evals.scoring import paired
from evals.snapshot import load_snapshot
from evals.testset import load_testset
from research.spikes.embedding_model import sample as spike_sample
from research.spikes.fusion import SLICE

UNSEEN = [
    "text-002",
    "text-005",
    "text-006",
    "text-007",
    "text-008",
    "num-002",
    "num-003",
    "num-005",
    "num-006",
    "num-008",
    "num-010",
    "rq-003",
    "rq-004",
    "rq-005",
    "cmp-001",
    "cmp-002",
    "cmp-003",
    "cmp-006",
    "cmp-007",
    "cmp-008",
    "cmp-009",
    "cmp-010",
    "cmp-011",
    "cmp-012",
    "cmp-013",
    "cmp-014",
    "cmp-015",
    "cmp-017",
    "my-002",
    "my-003",
    "my-004",
    "my-005",
    "my-006",
    "my-007",
    "my-011",
    "my-012",
    "my-013",
    "qu-002",
    "qu-003",
    "qu-004",
    "par-001",
    "par-002",
    "par-004",
    "un-005",
    "un-006",
    "fu-001",
    "fu-002",
    "fu-003",
    "fu-004",
    "ev-001",
    "ev-002",
    "ev-003",
    "ev-004",
    "ev-006",
]
RESULTS = Path(__file__).with_name("fusion_test_results.json")
KS = ("10", "20", "50")


def weighted_rrf(keyword_hits: list[Hit], vector_hits: list[Hit], k: int, w_vec: float) -> list[Hit]:
    """B: 1/(k + keyword rank) + w_vec/(k + vector rank). Ties as production RRF: the better single
    rank, then the keyword list."""
    ranks: dict[int, list[int | None]] = {}
    by_id = {}
    for i, hits in enumerate((keyword_hits, vector_hits)):
        for rank, h in enumerate(hits, start=1):
            slots = ranks.setdefault(h.chunk_id, [None, None])
            if slots[i] is None:  # a repeated chunk keeps its first rank, as production rrf
                slots[i] = rank
            by_id.setdefault(h.chunk_id, h)
    weights = (1.0, w_vec)

    def order(cid):
        slots = ranks[cid]
        score = sum(w / (k + r) for w, r in zip(weights, slots, strict=True) if r is not None)
        best = min(r for r in slots if r is not None)
        return (-score, best, slots.index(best))

    return [by_id[cid] for cid in sorted(ranks, key=order)]


def equal_rrf(keyword_hits: list[Hit], vector_hits: list[Hit]) -> list[Hit]:
    """A: equal-weight RRF, k = 60, through the production `rrf` (no weights given)."""
    by_id = {h.chunk_id: h for h in (*vector_hits, *keyword_hits)}
    fused = rrf([[h.chunk_id for h in keyword_hits], [h.chunk_id for h in vector_hits]], k=60)
    return [by_id[f.key] for f in fused]


def main() -> None:
    snapshot = load_snapshot()
    by_id = {q.id: q for q in load_testset(TESTSET_PATH)}
    qs = [by_id[i] for i in UNSEEN]
    assert all(q.set == "development" and q.language == "ko" and q.sources for q in qs)
    # The list is the Korean development questions with sources minus both spikes' questions.
    korean = [q for q in by_id.values() if q.set == "development" and q.language == "ko" and q.sources]
    spiked = {q.id for q in spike_sample()[0]} | {q.id for q in in_companies(korean, snapshot, SLICE)}
    assert set(UNSEEN) == {q.id for q in korean} - spiked, "UNSEEN is not the questions no spike used"
    embedder = CachedEmbedder(lambda: embed.load_embedder(embed.ACTIVE))
    lists: dict[tuple, tuple[list[Hit], list[Hit]]] = {}

    with store.connect() as conn:

        def layers(text, filters):
            key = (text, repr(filters))
            if key not in lists:
                lists[key] = (
                    search_keyword(conn, text, filters, DEPTH),
                    search_vector(conn, text, filters, DEPTH, embedder=embedder, scan="exact"),
                )
            return lists[key]

        merges = {
            "A": equal_rrf,
            "B": lambda kw, vec: weighted_rrf(kw, vec, k=40, w_vec=2.0),
            "C": lambda kw, vec: vec,
        }
        recs = {}
        for name, merge in merges.items():

            def search(text, filters, k, merge=merge):
                return merge(*layers(text, filters))[:k]

            recs[name] = {r["id"]: r for r in score_questions(qs, snapshot, search, periods=True, split=True)}

    def recall(name, k):
        return {qid: r["recall"][k] for qid, r in recs[name].items()}

    def pair(base, name, k):
        p = paired(recall(base, k), recall(name, k))
        return {
            "mean": round(p.mean_difference, 3),
            "ci": [round(p.ci_low, 3), round(p.ci_high, 3)],
            "better": p.better,
            "worse": p.worse,
            "sign_test_p": round(p.sign_test_p, 3),
        }

    table = {
        name: {k: round(fmean(v for v in recall(name, k).values() if v is not None), 3) for k in KS}
        for name in merges
    }
    b20, b50, c50 = pair("A", "B", "20"), pair("A", "B", "50"), pair("A", "C", "50")
    b_wins = b20["ci"][0] > 0 and b50["mean"] >= 0
    c_wins = c50["ci"][0] > 0
    verdict = "C" if c_wins else "B" if b_wins else "A"
    out = {
        "questions": len(qs),
        "searches": len(lists),
        "recall": table,
        "B vs A": {f"R@{k}": pair("A", "B", k) for k in KS},
        "C vs A": {f"R@{k}": pair("A", "C", k) for k in KS},
        "rule": {"B replaces A": b_wins, "C replaces A": c_wins, "kept": verdict},
        "ranks": {qid: {name: recs[name][qid]["ranks"] for name in merges} for qid in UNSEEN},
    }
    RESULTS.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(qs)} questions, {len(lists)} searches")
    for name, row in table.items():
        print(name, "  ".join(f"R@{k} {row[k]:.3f}" for k in KS))
    for label in ("B vs A", "C vs A"):
        for k, p in out[label].items():
            n_better, n_worse = len(p["better"]), len(p["worse"])
            print(f"{label} {k}: {p['mean']:+.3f} {p['ci']} better {n_better} worse {n_worse}")
    print("rule:", out["rule"])


if __name__ == "__main__":
    main()
