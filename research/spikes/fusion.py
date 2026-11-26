"""Spike (task 4.5 follow-up): how should keyword and vector results be merged?

Not part of the app. Task 4.5's slice row showed RRF (k = 60, equal weights) losing vector-only hits
near the top. This scores fusion variants on every development question whose searches can be
answered with vectors we already have:

- the task 4.2 spike sample (20 Korean questions + English duplicates; vectors cached in
  data/processed/spike_cache/vectors_bge-m3.npz, same model, same header + content text), and
- the task 4.3 slice (questions whose sources sit in 삼성전자, 클래시스, KB금융; vectors in
  `chunk_embeddings`).

    uv run --group embed python -m research.spikes.fusion lists   # retrieve once, cache the lists
    uv run python -m research.spikes.fusion score                 # score every variant from the cache

Row `ps` form (the eval's own `split_filters` and `score_questions`). A search counts only if every
chunk its filters can see has a vector; a question with any uncovered search is left out. Vector
search is an exact cosine scan in numpy over the filtered chunks (as `search_vector`'s exact scan).

Variants: keyword, vector, RRF over k, weighted RRF (vector weight), RRF with a shallower keyword
list, and a convex combination of min-max-normalised scores (Bruch, Gai and Ingber, "An Analysis of
Fusion Functions for Hybrid Retrieval", ACM TOIS 2023, https://arxiv.org/abs/2210.11934). Tuned
families are also scored by leave-one-question-out: the parameter is picked on the other questions
and scored on the one left out, so the number estimates what tuning on this sample would give on a
new question.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from statistics import fmean

import numpy as np

from backend.ingest import store
from backend.search import embed, keyword
from backend.search.keyword import SearchFilters
from evals.run import TESTSET_PATH, in_companies, score_questions, search_text, split_filters
from evals.scoring import Retrieved, paired
from evals.snapshot import load_snapshot
from evals.testset import load_testset
from research.spikes.embedding_model import CACHE, _filter_ids
from research.spikes.embedding_model import sample as spike_sample

SLICE = ("005930", "214150", "105560")
DEPTH = 100
LISTS = CACHE / "fusion_lists.json"
RESULTS = Path(__file__).with_name("fusion_results.json")
KS = ("10", "20", "50")


def questions():
    snapshot = load_snapshot()
    korean, english = spike_sample()
    dev = [q for q in load_testset(TESTSET_PATH) if q.set == "development" and q.sources]
    by_id = {q.id: q for q in korean + english}
    for q in in_companies(dev, snapshot, SLICE):
        by_id.setdefault(q.id, q)
    return snapshot, sorted(by_id.values(), key=lambda q: q.id)


def _vectors(conn) -> dict[int, np.ndarray]:
    saved = np.load(CACHE / "vectors_bge-m3.npz")
    out = dict(zip(saved["ids"].tolist(), saved["vecs"].astype(np.float32), strict=True))
    rows = conn.execute(
        "select chunk_id, embedding::real[] from public.chunk_embeddings"
        " where model_id = %s and variant = %s",
        (embed.ACTIVE.model_id, embed.ACTIVE.variant),
    )
    for chunk_id, vec in rows:
        v = np.asarray(vec, dtype=np.float32)
        out[chunk_id] = v / np.linalg.norm(v)
    return out


def lists() -> None:
    """Keyword top 100 (BM25 scores) and vector top 100 (cosine) for every search, cached as JSON."""
    snapshot, qs = questions()
    model = embed.load_embedder(embed.ACTIVE)
    out: dict = {"searches": {}, "chunks": {}, "questions": [], "uncovered": []}
    with store.connect() as conn:
        vectors = _vectors(conn)
        for q in qs:
            groups = split_filters(q, snapshot, periods=True)
            if not all(all(i in vectors for i in _filter_ids(conn, f)) for f, _ in groups):
                out["uncovered"].append(q.id)
                continue
            out["questions"].append(q.id)
            text = search_text(q)
            qv = np.asarray(model.embed([text])[0], dtype=np.float32)
            for f, _ in groups:
                key = _key(text, f)
                candidates = _filter_ids(conn, f)
                sims = np.stack([vectors[i] for i in candidates]) @ qv
                order = np.argsort(-sims, kind="stable")[:DEPTH]
                kw = keyword.search_keyword(conn, text, f, DEPTH)
                out["searches"][key] = {
                    "keyword": [[h.chunk_id, h.score] for h in kw],
                    "vector": [[candidates[j], float(sims[j])] for j in order],
                }
        ids = {i for s in out["searches"].values() for lst in s.values() for i, _ in lst}
        for i, rcept_no, index, content in conn.execute(
            "select id, rcept_no, chunk_index, content from public.chunks where id = any(%s)", (list(ids),)
        ):
            out["chunks"][i] = [rcept_no, index, content]
    LISTS.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"{len(out['questions'])} questions, {len(out['searches'])} searches")
    print(f"uncovered: {out['uncovered']}")


def _key(text: str, f: SearchFilters) -> str:
    return json.dumps([text, asdict(f)], ensure_ascii=False, default=str, sort_keys=True)


# --- fusion functions: (keyword [(id, score)], vector [(id, score)]) -> ranked ids ------------

Fusion = Callable[[list, list], list[int]]


def rrf(k: float = 60, w_vec: float = 1.0, kw_depth: int = DEPTH, vec_depth: int = DEPTH) -> Fusion:
    def fuse(kw, vec):
        score: dict[int, float] = {}
        for weight, lst in ((1.0, kw[:kw_depth]), (w_vec, vec[:vec_depth])):
            for rank, (i, _) in enumerate(lst, start=1):
                score[i] = score.get(i, 0.0) + weight / (k + rank)
        return sorted(score, key=lambda i: -score[i])

    return fuse


def convex(alpha: float) -> Fusion:
    """alpha × vector + (1 − alpha) × keyword, each min-max normalised over its own top 100; a chunk
    missing from a list gets 0 there."""

    def norm(lst):
        if not lst:
            return {}
        lo, hi = min(s for _, s in lst), max(s for _, s in lst)
        return {i: (s - lo) / (hi - lo) if hi > lo else 1.0 for i, s in lst}

    def fuse(kw, vec):
        nk, nv = norm(kw), norm(vec)
        ids = set(nk) | set(nv)
        return sorted(ids, key=lambda i: -(alpha * nv.get(i, 0.0) + (1 - alpha) * nk.get(i, 0.0)))

    return fuse


FIXED: dict[str, Fusion] = {
    "keyword": lambda kw, vec: [i for i, _ in kw],
    "vector": lambda kw, vec: [i for i, _ in vec],
    "rrf k60 (task 4.5)": rrf(),
}
FAMILIES: dict[str, dict[str, Fusion]] = {
    "rrf k": {f"rrf k{k}": rrf(k=k) for k in (1, 5, 10, 20, 40, 60, 100)},
    "rrf k60 vector weight": {f"rrf k60 w{w}": rrf(w_vec=w) for w in (1, 1.5, 2, 3, 4)},
    # The whole k × vector-weight grid, so a pick from it is scored by leave-one-out over both
    # parameters (the doubt review found a k = 10 family drawn around the winner overstated it).
    "rrf k × vector weight": {
        f"rrf k{k} w{w}": rrf(k=k, w_vec=w)
        for k in (5, 10, 20, 40, 60, 100)
        for w in (1, 1.5, 2, 3, 4, 6, 10)
    },
    "rrf k60 keyword depth": {f"rrf k60 kw{d}": rrf(kw_depth=d) for d in (10, 20, 50, 100)},
    "convex alpha": {f"convex a{a}": convex(a) for a in (0.3, 0.5, 0.6, 0.7, 0.8, 0.9)},
}


def score() -> None:
    snapshot, qs = questions()
    data = json.loads(LISTS.read_text(encoding="utf-8"))
    kept = [q for q in qs if q.id in set(data["questions"])]
    chunks = {int(i): Retrieved(*v) for i, v in data["chunks"].items()}

    def records(fusion: Fusion) -> dict[str, dict]:
        def search(text, f, k):
            s = data["searches"][_key(text, f)]
            return [chunks[i] for i in fusion(s["keyword"], s["vector"])[:k]]

        recs = score_questions(kept, snapshot, search, periods=True, split=True)
        return {r["id"]: r for r in recs}

    variants = dict(FIXED)
    for family in FAMILIES.values():
        variants |= family
    recs = {name: records(f) for name, f in variants.items()}
    langs = {q.id: q.language for q in kept}

    def recall(name, k, lang="ko"):
        return {qid: r["recall"][k] for qid, r in recs[name].items() if langs[qid] == lang}

    table = {}
    for name in variants:
        row = {k: round(fmean(v for v in recall(name, k).values() if v is not None), 3) for k in KS}
        row["en R@10"] = round(fmean(v for v in recall(name, "10", "en").values() if v is not None), 3)
        for base in ("keyword", "vector", "rrf k60 (task 4.5)"):
            for k in ("10", "50"):
                p = paired(recall(base, k), recall(name, k))
                row[f"vs {base} R@{k}"] = [
                    round(p.mean_difference, 3),
                    [round(p.ci_low, 3), round(p.ci_high, 3)],
                    len(p.better),
                    len(p.worse),
                ]
        table[name] = row

    # Leave one question out: pick the family's best setting on the others, score it on the one left
    # out. Two objectives (ties to the first listed): "balanced", the mean of R@10, R@20 and R@50;
    # "pool", the mean of R@20 and R@50, what the step 5 reranker's top-50 input needs (ADR 0034).
    ko_ids = [q.id for q in kept if q.language == "ko"]
    loo = {
        objective: _leave_one_out(ko_ids, recs, recall, ks)
        for objective, ks in (("balanced", KS), ("pool", ("20", "50")))
    }

    per_question = {
        qid: {name: recs[name][qid]["ranks"] for name in ("keyword", "vector", "rrf k60 (task 4.5)")}
        for qid in ko_ids
    }
    out = {
        "questions_ko": len(ko_ids),
        "questions_en": len(kept) - len(ko_ids),
        "uncovered": data["uncovered"],
        "searches": len(data["searches"]),
        "table": table,
        "leave_one_out": loo,
        "ranks": per_question,
    }
    RESULTS.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"Korean {len(ko_ids)}, English {len(kept) - len(ko_ids)}, searches {len(data['searches'])}")
    print(f"{'variant':<22}" + "".join(f"{'R@' + k:>7}" for k in KS) + f"{'en10':>6}  vs vector R@10 / R@50")
    for name, row in table.items():
        v10, v50 = row["vs vector R@10"], row["vs vector R@50"]
        print(
            f"{name:<22}"
            + "".join(f"{row[k]:>7.2f}" for k in KS)
            + f"{row['en R@10']:>6.2f}  {v10[0]:+.2f} {v10[1]} {v10[2]}/{v10[3]}  {v50[0]:+.2f} {v50[1]}"
        )
    for objective, families in loo.items():
        print(f"\nleave one out, {objective}")
        for family, row in families.items():
            print(f"{family:<24}" + "".join(f"{row[k]:>7.2f}" for k in KS) + f"  picked {row['picked']}")


def _leave_one_out(ko_ids, recs, recall, ks) -> dict:
    loo = {}
    for family, members in FAMILIES.items():
        held: dict[str, dict[str, float]] = {k: {} for k in KS}
        picks = []
        for out_id in ko_ids:

            def objective(name, out_id=out_id):
                return fmean(
                    fmean(v for qid, v in recall(name, k).items() if qid != out_id and v is not None)
                    for k in ks
                )

            best = max(members, key=objective)
            picks.append(best)
            for k in KS:
                held[k][out_id] = recs[best][out_id]["recall"][k]
        loo[family] = {
            "picked": {p: picks.count(p) for p in dict.fromkeys(picks)},
            **{k: round(fmean(v for v in held[k].values() if v is not None), 3) for k in KS},
            **{
                f"vs {base} R@{k}": (
                    lambda p: [round(p.mean_difference, 3), [round(p.ci_low, 3), round(p.ci_high, 3)]]
                )(paired(recall(base, k), held[k]))
                for base in ("vector", "rrf k60 (task 4.5)")
                for k in ("10", "50")
            },
        }
    return loo


if __name__ == "__main__":
    {"lists": lists, "score": score}[sys.argv[1]]()
