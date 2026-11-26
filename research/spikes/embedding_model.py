"""Spike (task 4.2): does an embedding model find the test set's passages better than keyword search?

Not part of the app. Run against the local stack; vectors are cached in data/processed/spike_cache
(git-ignored; override with SPIKE_CACHE), so `embed` resumes after a stop:

    uv run --with sentence-transformers python -m research.spikes.embedding_model embed bge-m3
    uv run --with sentence-transformers python -m research.spikes.embedding_model score bge-m3
    uv run --with sentence-transformers python -m research.spikes.embedding_model latency bge-m3

Models: bge-m3 (BAAI/bge-m3) and kure-v1 (nlpai-lab/KURE-v1, a Korean fine-tune of BGE-M3: same
1,024 dims and 8,192 tokens). The first run downloads the weights (~2.3 GB each) to the Hugging Face
cache. Results go to embedding_model_results_<model>.json beside this file.

- Sample: 20 Korean development questions with sources, stratified by type, seed 20261125, plus
  the English duplicates of any of them (scored apart).
- Row `ps` form: the eval's own `split_filters(..., periods=True)` and `score_questions(...,
  periods=True, split=True)`, so the numbers are scored exactly like `evals.run --periods --split`.
- Embedded text: contextual header + newline + content (what the keyword index holds). Dense output
  (revisions pinned below) via sentence-transformers, normalised; exact cosine scan over
  the filtered chunks (no index), so recall measures the model, not an index setting.
- Layers scored: keyword (BM25), vector, hybrid (keyword top 100 + vector top 100, RRF k = 60).

Docs checked 2026-11-25:
  BGE-M3: https://huggingface.co/BAAI/bge-m3 (1,024 dims, 8,192 tokens, no query instruction, MIT)
  KURE-v1: https://huggingface.co/nlpai-lab/KURE-v1 (BGE-M3 fine-tuned on Korean retrieval data, MIT)
  sentence-transformers: https://sbert.net/docs/package_reference/sentence_transformer/SentenceTransformer.html
    (device "mps", max_seq_length, encode(normalize_embeddings=True))
BGE-M3 run on 2026-11-25 with sentence-transformers 6.3.0, torch 2.15.0, transformers 5.24.1, first
at max_seq_length 2,048; the 91 chunks that cut off were then re-embedded at 8,192 (`embed --long`).
"""

from __future__ import annotations

import json
import os
import random
import statistics
import sys
import time
from functools import cache
from pathlib import Path

import numpy as np
from psycopg import sql

from backend.ingest import store
from backend.search import keyword
from backend.search.keyword import SearchFilters, build_filters
from evals.run import TESTSET_PATH, score_questions, split_filters, summaries
from evals.scoring import Retrieved, paired
from evals.snapshot import load_snapshot
from evals.testset import Question, load_testset

# name -> (Hugging Face id, pinned revision)
MODELS = {
    "bge-m3": ("BAAI/bge-m3", "5617a9f61b028005a4858fdac845db406aefb181"),
    "kure-v1": ("nlpai-lab/KURE-v1", "444abe2a0ef1d6fd226b31de0b94133430b4de8e"),
}
SEED = 20261125
QUOTA = {
    "text": 3,
    "number": 3,
    "recent_quarter": 3,
    "comparison": 3,
    "multi_year": 3,
    "event": 2,
    "follow_up": 1,
    "partial": 1,
    "query_understanding": 1,
}
RRF_K = 60
LIST_DEPTH = 100
CACHE = Path(os.environ.get("SPIKE_CACHE", "data/processed/spike_cache"))


def sample() -> tuple[list[Question], list[Question]]:
    """The 20 Korean questions, and the English duplicates of any of them."""
    questions = load_testset(TESTSET_PATH)
    dev = [q for q in questions if q.set == "development" and q.sources]
    rng = random.Random(SEED)
    korean: list[Question] = []
    for qtype, n in QUOTA.items():
        pool = [q for q in dev if q.language == "ko" and q.type == qtype]
        korean += sorted(rng.sample(pool, n), key=lambda q: q.id)
    ids = {q.id for q in korean}
    english = [q for q in dev if q.language == "en" and q.duplicate_of in ids]
    return korean, english


def load_model(name: str, device: str):
    from sentence_transformers import SentenceTransformer

    model_id, revision = MODELS[name]
    model = SentenceTransformer(model_id, revision=revision, device=device)
    model.max_seq_length = 8192
    return model


def encode(model, texts: list[str]) -> np.ndarray:
    return model.encode(texts, batch_size=8, normalize_embeddings=True, convert_to_numpy=True)


@cache
def _filter_ids(conn, filters: SearchFilters) -> tuple[int, ...]:
    where, params = build_filters(filters)
    query = sql.SQL("select c.id from chunks c join filings f on f.rcept_no = c.rcept_no where {w}")
    return tuple(r[0] for r in conn.execute(query.format(w=where), params))


def _vectors_path(name: str) -> Path:
    return CACHE / f"vectors_{name}.npz"


def embed(name: str, long: bool = False) -> None:
    """Embed every chunk the sample's searches can see; resumes from the cache. With `long`, also
    re-embed the chunks over 2,048 tokens (the first BGE-M3 run cut them off there)."""
    snapshot = load_snapshot()
    korean, _ = sample()
    model = load_model(name, "mps")
    CACHE.mkdir(parents=True, exist_ok=True)
    path = _vectors_path(name)
    have: dict[int, np.ndarray] = {}
    if path.exists():
        saved = np.load(path)
        have = dict(zip(saved["ids"].tolist(), saved["vecs"], strict=True))
    with store.connect() as conn:
        groups = [f for q in korean for f, _ in split_filters(q, snapshot, periods=True)]
        wanted = sorted({i for f in groups for i in _filter_ids(conn, f)})
        texts = dict(
            conn.execute(
                "select id, header || E'\\n' || content from chunks where id = any(%s)", (wanted,)
            ).fetchall()
        )
    ids = [i for i in wanted if i not in have]
    if long:
        ids += [i for i in wanted if i in have and len(model.tokenizer(texts[i])["input_ids"]) > 2048]
        print(f"{len(ids)} chunks to (re-)embed", flush=True)
    ids.sort(key=lambda i: len(texts[i]))  # similar lengths per batch: less padding
    start = time.monotonic()
    for n in range(0, len(ids), 800):
        part = ids[n : n + 800]
        have.update(zip(part, encode(model, [texts[i] for i in part]), strict=True))
        np.savez(path, ids=np.array(list(have)), vecs=np.stack(list(have.values())))
        print(f"{n + len(part)}/{len(ids)} chunks, {time.monotonic() - start:.0f}s", flush=True)


def score(name: str) -> None:
    snapshot = load_snapshot()
    korean, english = sample()
    saved = np.load(_vectors_path(name))
    vectors = dict(zip(saved["ids"].tolist(), saved["vecs"], strict=True))
    model = load_model(name, "mps")
    query_vectors: dict[str, np.ndarray] = {}
    retrieved: dict[int, Retrieved] = {}

    with store.connect() as conn:

        def chunks(ids: list[int]) -> list[Retrieved]:
            missing = [i for i in ids if i not in retrieved]
            for i, rcept_no, index, content in conn.execute(
                "select id, rcept_no, chunk_index, content from chunks where id = any(%s)", (missing,)
            ):
                retrieved[i] = Retrieved(rcept_no, index, content)
            return [retrieved[i] for i in ids]

        def vector_ids(query: str, filters: SearchFilters, k: int) -> list[int]:
            if query not in query_vectors:
                query_vectors[query] = encode(model, [query])[0]
            candidates = _filter_ids(conn, filters)
            matrix = np.stack([vectors[i] for i in candidates])
            return [candidates[j] for j in np.argsort(-(matrix @ query_vectors[query]))[:k]]

        def keyword_layer(query, filters, k):
            return keyword.search_keyword(conn, query, filters, k)

        def vector_layer(query, filters, k):
            return chunks(vector_ids(query, filters, k))

        def hybrid_layer(query, filters, k):
            lists = (
                [h.chunk_id for h in keyword.search_keyword(conn, query, filters, LIST_DEPTH)],
                vector_ids(query, filters, LIST_DEPTH),
            )
            fused: dict[int, float] = {}
            for ranked in lists:
                for rank, i in enumerate(ranked, start=1):
                    fused[i] = fused.get(i, 0.0) + 1 / (RRF_K + rank)
            return chunks(sorted(fused, key=lambda i: -fused[i])[:k])

        layers = {"keyword": keyword_layer, "vector": vector_layer, "hybrid": hybrid_layer}
        records = {
            layer: score_questions(korean + english, snapshot, search, periods=True, split=True)
            for layer, search in layers.items()
        }

    model_id, revision = MODELS[name]
    out: dict = {"model": model_id, "revision": revision, "questions": [q.id for q in korean + english]}
    for layer, recs in records.items():
        out[layer] = {"summary": summaries(recs), "questions": recs}
    out["paired_ko"] = {}
    for a, b in (("keyword", "vector"), ("keyword", "hybrid"), ("vector", "hybrid")):
        for k in ("10", "20", "50"):
            ra, rb = ({r["id"]: r["recall"][k] for r in records[x] if r["language"] == "ko"} for x in (a, b))
            p = paired(ra, rb)
            out["paired_ko"][f"{a}->{b} R@{k}"] = {
                "mean_difference": round(p.mean_difference, 3),
                "ci": [round(p.ci_low, 3), round(p.ci_high, 3)],
                "better": p.better,
                "worse": p.worse,
            }
    results = Path(__file__).with_name(f"embedding_model_results_{name}.json")
    results.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for layer in layers:
        for language in ("ko", "en"):
            s = out[layer]["summary"][language]
            cells = "  ".join(f"R@{k} {s[k]['all']['mean']:.2f}" for k in ("10", "20", "50") if "all" in s[k])
            n = s["10"].get("all", {}).get("n", 0)
            print(f"{layer:<8}{language} n={n:<3}{cells}")
    for key, p in out["paired_ko"].items():
        diff, ci = p["mean_difference"], p["ci"]
        print(f"{key:<22}{diff:+.3f} {ci} better {len(p['better'])} worse {len(p['worse'])}")


def latency(name: str) -> None:
    """Query embedding time on the CPU (what a server without a GPU would see) and on MPS."""
    korean, english = sample()
    texts = [q.question for q in korean + english]
    for device in ("cpu", "mps"):
        model = load_model(name, device)
        encode(model, texts[:2])  # warm-up
        times = []
        for text in texts:
            start = time.perf_counter()
            encode(model, [text])
            times.append((time.perf_counter() - start) * 1000)
        times.sort()
        p95 = times[int(0.95 * (len(times) - 1))]
        median = statistics.median(times)
        print(f"{device}: median {median:.0f} ms, p95 {p95:.0f} ms over {len(times)} questions")


if __name__ == "__main__":
    command, name, *flags = sys.argv[1:]
    if command == "embed":
        embed(name, long="--long" in flags)
    else:
        {"score": score, "latency": latency}[command](name)
