"""Spike (task 5.1): BGE-reranker-v2-m3's input length, against quality and latency. Not part of the app.

ADR 0041 fixes the model (BGE-reranker-v2-m3 alone) and the depth (the top 50 of hybrid search,
100 reported). This spike picks only the input length: the longest that keeps reranking 50
candidates at p95 <= 1.5 s on the M5 CPU (S5's step 5 proxy). Its 27 questions are the fusion
spike's Korean questions (`research.spikes.fusion.questions`); they never decide whether the
reranker is kept (task 5.3 does, on all 81).

    uv run --group embed python -m research.spikes.reranker lists               # retrieve once, cache
    uv run --group embed python -m research.spikes.reranker tokens              # passage lengths
    uv run --group embed python -m research.spikes.reranker quality --device mps
    uv run --group embed python -m research.spikes.reranker latency --device cpu

`lists` builds every search's candidates with the production code, since saved eval results keep
only ranks: row 2ps (`search_hybrid`, the question as typed) and row 2ps-rq (`multi_query_search`
over the Haiku 5.5 rw-1 rewrites + the question, hybrid search under each), top 100 per
sub-question (`split_filters`, periods on), each chunk's header + content. Cached in git-ignored
`data/processed/spike_cache/reranker_lists.json`; the other commands read only that file.

`quality` reranks the top 50 (and 100) of each pool against the question text (earlier user turns
+ question, as the eval searches it) at each input length, and scores R@5, R@10, R@20 with the
eval's own `score_questions`, against the pool's hybrid order. `latency` times one `predict` call
on each search's top 50 (2ps pool), after a warm-up, at each input length. Results are merged into
`research/spikes/reranker_results.json`.

Model API (sentence-transformers 6.3.0, checked 2026-11-28): `CrossEncoder(model, revision=,
max_length=, device=)`; `predict(pairs, batch_size=)` applies the model's activation, sigmoid for a
one-label model, so scores lie in (0, 1). https://sbert.net/docs/package_reference/cross_encoder/
cross_encoder.html · Model card (Apache-2.0, base bge-m3, 0.6B parameters, 8,192 positions; the
card's own examples truncate at 512): https://huggingface.co/BAAI/bge-reranker-v2-m3
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from statistics import fmean

from backend.search.embed import embed_text

MODEL_ID = "BAAI/bge-reranker-v2-m3"
REVISION = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
LENGTHS = (8192, 1024, 512, 256)  # tokens per (question, passage) pair; 8192 = the model's maximum
DEPTHS = (50, 100)  # ADR 0041: 50 decides, 100 reported
POOLS = ("2ps", "2ps-rq")
KS = (5, 10, 20)
BATCH = 16
REWRITES = Path("evals/rewrites/claude-haiku-5-5.rw-1.jsonl")
RESULTS = Path(__file__).with_name("reranker_results.json")


def _cache() -> Path:
    from research.spikes.embedding_model import CACHE

    return CACHE / "reranker_lists.json"


def passage(c: dict) -> str:
    """What the reranker reads for a chunk: header + newline + content, the text both indexes hold."""
    return embed_text(c["header"], c["content"], "full")


def reorder(pool: Sequence[dict], scores: Sequence[float], depth: int) -> list[dict]:
    """The pool's top `depth` sorted by reranker score (ties keep pool order), then the rest of the
    pool in its own order."""
    head = list(pool[:depth])
    if len(scores) != len(head):
        raise ValueError(f"{len(scores)} scores for {len(head)} candidates")
    order = sorted(range(len(head)), key=lambda i: (-scores[i], i))
    return [head[i] for i in order] + list(pool[depth:])


def timing_summary(ms: Sequence[float]) -> dict:
    """Median, p95 (inclusive quantiles, as `evals.run.latency`) and max of milliseconds."""
    ms = sorted(ms)
    p95 = statistics.quantiles(ms, n=20, method="inclusive")[-1] if len(ms) > 1 else ms[0]
    return {
        "n": len(ms),
        "median_ms": round(statistics.median(ms), 1),
        "p95_ms": round(p95, 1),
        "max_ms": ms[-1],
    }


def _questions():
    from research.spikes.fusion import questions

    snapshot, qs = questions()
    return snapshot, [q for q in qs if q.language == "ko"]


def _key(text: str, filters) -> str:
    return f"{text}\x00{filters!r}"


def lists() -> None:
    from backend.ingest import store
    from backend.search import vector
    from backend.search.hybrid import DEPTH, search_hybrid
    from evals.rewrite import load_rewrites, multi_query_search
    from evals.run import CachedEmbedder, search_text, split_filters

    snapshot, qs = _questions()
    rewrites = load_rewrites(REWRITES, qs)
    by_text = {search_text(q): rewrites.queries[q.id] for q in qs}
    embedder = CachedEmbedder(vector.default_embedder)
    out: dict = {"questions": [q.id for q in qs], "rewrites_sha256": rewrites.sha256, "searches": {}}

    def row(hits) -> list[dict]:
        return [
            {"rcept_no": h.rcept_no, "chunk_index": h.chunk_index, "header": h.header, "content": h.content}
            for h in hits
        ]

    with store.connect() as conn:

        def hybrid(query, filters, k):
            return search_hybrid(conn, query, filters, k, embedder=embedder)

        pooled = multi_query_search(hybrid, by_text, with_question=True)
        for q in qs:
            text = search_text(q)
            for filters, _ in split_filters(q, snapshot, periods=True):
                out["searches"][_key(text, filters)] = {
                    "question": q.id,
                    "text": text,
                    "2ps": row(hybrid(text, filters, DEPTH)),
                    "2ps-rq": row(pooled(text, filters, DEPTH)),
                }
    _cache().parent.mkdir(parents=True, exist_ok=True)
    _cache().write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"{len(qs)} questions, {len(out['searches'])} searches -> {_cache()}")


def _load_lists() -> dict:
    return json.loads(_cache().read_text(encoding="utf-8"))


def _merge(section: str, value) -> None:
    results = json.loads(RESULTS.read_text(encoding="utf-8")) if RESULTS.exists() else {}
    results |= {"model": MODEL_ID, "revision": REVISION, section: value}
    RESULTS.write_text(json.dumps(results, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def _model(length: int, device: str):
    from sentence_transformers import CrossEncoder

    return CrossEncoder(MODEL_ID, revision=REVISION, max_length=length, device=device)


def tokens() -> None:
    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(MODEL_ID, revision=REVISION)
    data = _load_lists()
    lengths = []
    for s in data["searches"].values():
        seen = {(c["rcept_no"], c["chunk_index"]): c for pool in POOLS for c in s[pool][:50]}
        for c in seen.values():
            lengths.append(len(tok(s["text"], passage(c))["input_ids"]))
    lengths.sort()
    out = {
        "pairs": len(lengths),
        "median": statistics.median(lengths),
        "p90": lengths[int(0.9 * (len(lengths) - 1))],
        "max": lengths[-1],
        "over": {str(n): round(sum(x > n for x in lengths) / len(lengths), 3) for n in LENGTHS},
    }
    _merge("tokens", out)
    print(json.dumps(out, indent=1))


def _score_pools(model, data: dict) -> dict:
    """Reranker scores for each search's top 100 of each pool, chunks scored once per search."""
    scores = {}
    for key, s in data["searches"].items():
        unique = {(c["rcept_no"], c["chunk_index"]): c for pool in POOLS for c in s[pool][: max(DEPTHS)]}
        ids = list(unique)
        values = model.predict([(s["text"], passage(unique[i])) for i in ids], batch_size=BATCH)
        scores[key] = dict(zip(ids, (float(v) for v in values), strict=True))
    return scores


def _recall(qs, snapshot, order) -> dict:
    """Each question's eval record, its searches answered by `order(key)` instead of the database."""
    from evals.run import score_questions
    from evals.scoring import Retrieved

    def search(text, filters, k):
        return [
            Retrieved(c["rcept_no"], c["chunk_index"], c["content"]) for c in order(_key(text, filters))[:k]
        ]

    recs = score_questions(qs, snapshot, search, k_values=(*KS, 50), periods=True, split=True)
    return {r["id"]: r for r in recs}


def quality(device: str) -> None:
    from evals.scoring import paired

    snapshot, qs = _questions()
    data = _load_lists()
    assert data["questions"] == [q.id for q in qs], "the cache was built for other questions"
    searches = data["searches"]
    rows: dict[str, dict] = {}
    for pool in POOLS:
        rows[pool] = _recall(qs, snapshot, lambda key, pool=pool: searches[key][pool])
    for length in LENGTHS:
        model = _model(length, device)
        start = time.perf_counter()
        scores = _score_pools(model, data)
        print(f"length {length}: scored in {time.perf_counter() - start:.0f} s")
        for pool in POOLS:
            for depth in DEPTHS:

                def order(key, pool=pool, depth=depth, scores=scores):
                    cands = searches[key][pool]
                    s = scores[key]
                    return reorder(
                        cands, [s[(c["rcept_no"], c["chunk_index"])] for c in cands[:depth]], depth
                    )

                rows[f"{pool}+rerank{depth}@{length}"] = _recall(qs, snapshot, order)
        del model

    def mean(recs, k):
        return round(fmean(r["recall"][str(k)] for r in recs.values()), 3)

    table = {name: {f"R@{k}": mean(recs, k) for k in (*KS, 50)} for name, recs in rows.items()}
    vs = {}
    for name, recs in rows.items():
        if "+rerank" not in name:
            continue
        base = rows[name.split("+")[0]]
        vs[name] = {}
        for k in KS:
            p = paired(
                {i: r["recall"][str(k)] for i, r in base.items()},
                {i: r["recall"][str(k)] for i, r in recs.items()},
            )
            vs[name][f"R@{k}"] = {
                "mean": round(p.mean_difference, 3),
                "ci": [round(p.ci_low, 3), round(p.ci_high, 3)],
                "better": len(p.better),
                "worse": len(p.worse),
            }
    _merge(
        "quality",
        {
            "device": device,
            "questions": len(qs),
            "searches": len(searches),
            "recall": table,
            "paired_vs_pool": vs,
            "ranks": {name: {i: r["ranks"] for i, r in recs.items()} for name, recs in rows.items()},
        },
    )
    for name, row in table.items():
        print(f"{name:24}", "  ".join(f"{k} {v:.3f}" for k, v in row.items()))


def latency(device: str, lengths: Sequence[int], limit: int | None, threads: int | None) -> None:
    import torch

    if threads:
        torch.set_num_threads(threads)

    data = _load_lists()
    searches = list(data["searches"].values())[:limit]
    results = json.loads(RESULTS.read_text(encoding="utf-8")).get("latency", {}) if RESULTS.exists() else {}
    for length in lengths:
        model = _model(length, device)
        pairs = [[(s["text"], passage(c)) for c in s["2ps"][:50]] for s in searches]
        model.predict(pairs[0], batch_size=BATCH)  # warm-up: weights paged in, kernels compiled
        ms = []
        for batch in pairs:
            start = time.perf_counter()
            model.predict(batch, batch_size=BATCH)
            if device == "mps":
                torch.mps.synchronize()
            ms.append((time.perf_counter() - start) * 1000)
        name = f"{device}@{length}" + (f"x{torch.get_num_threads()}" if device == "cpu" else "")
        results[name] = timing_summary(ms)
        print(f"{name}: {results[name]}")
        del model
    _merge("latency", results)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m research.spikes.reranker")
    parser.add_argument("command", choices=["lists", "tokens", "quality", "latency"])
    parser.add_argument("--device", default="cpu", choices=["cpu", "mps"])
    parser.add_argument("--lengths", default=",".join(map(str, LENGTHS)))
    parser.add_argument("--limit", type=int, help="latency: time only the first N searches")
    parser.add_argument("--threads", type=int, help="latency on cpu: torch threads (default: torch's)")
    args = parser.parse_args(argv)
    if args.command == "lists":
        lists()
    elif args.command == "tokens":
        tokens()
    elif args.command == "quality":
        quality(args.device)
    else:
        latency(args.device, [int(n) for n in args.lengths.split(",")], args.limit, args.threads)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
