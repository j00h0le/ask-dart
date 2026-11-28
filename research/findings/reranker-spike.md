# Reranker spike: BGE-reranker-v2-m3's input length against quality and latency

Date: 2026-11-28 · Task 5.1 · Script: `research/spikes/reranker.py` (candidate lists cached in git-ignored `data/processed/spike_cache/reranker_lists.json`) · Raw results: `research/spikes/reranker_results.json` · Decision: ADR 0041 (the input length is picked at checkpoint 5a).

## Question
ADR 0041 fixes the model (BGE-reranker-v2-m3) and the depth (the top 50 of hybrid search). It leaves one setting open: the input length, which should be the longest that keeps reranking 50 candidates at p95 ≤ 1.5 s on the M5 CPU (S5's step 5 proxy). How long are our (question, passage) pairs, and what does cutting them cost in quality and buy in speed?

## The model (checked against current docs, 2026-11-28)
- **What it is:** a cross-encoder. It reads the question and one passage together and returns one relevance score. It is built on BGE-M3, our embedding model, and has 0.6B parameters, an XLM-RoBERTa large body (24 layers) and 2.27 GB of weights. Licence Apache-2.0. Revision pinned: `953dc6f6…` (`REVISION` in the script, saved with every result, as ADR 0028 asks for BGE-M3).
- **Max input:** 8,192 tokens. The card's own examples cut at 512.
- **Scores:** sentence-transformers 6.3.0's `CrossEncoder.predict` applies a sigmoid to a one-label model, so scores lie in (0, 1). The raw output is an unbounded logit; the card maps it with a sigmoid too.
- **Korean:** the card says "multilingual" but never names Korean.
- **No new dependency:** sentence-transformers is already in the `embed` group.
- **Query-time hosting (step 7):** the deployed backend has to run a 0.6B model per search, or call a hosted endpoint (see Options).
- Sources: https://huggingface.co/BAAI/bge-reranker-v2-m3 · https://sbert.net/docs/package_reference/cross_encoder/cross_encoder.html

## Method
- **Questions:** the fusion spike's 27 Korean questions (39 searches, row `ps` form: one search per company × period of the expected sources). They pick only the input length. Task 5.3 decides whether the reranker is kept, on all 81 Korean questions.
- **Candidates built once with the production code:** row 2ps is `search_hybrid` on the question as typed. Row 2ps-rq is `multi_query_search` over the Haiku 5.5 rw-1 rewrites plus the question, with hybrid search under each. Each search keeps its top 100 chunks, header + content.
- **Reranking:** the top 50 (and 100, reported) are reordered against the question text (earlier user turns + question, as the eval searches it). The rest keep their pool order. Scoring uses the eval's own `score_questions`, paired against the pool's hybrid order.
- **Input lengths tried:** 8,192 (nothing is cut), 1,024, 512 and 256 tokens per pair. When a pair is too long, the tokenizer cuts the passage's tail, so the header and the start of the chunk stay.
- **Latency:** one `predict` call on a search's top 50 (2ps pool), batch size 16, after a warm-up call. MPS was timed on all 39 searches; the CPU on the first 10, with torch's default 4 threads and with 10.

## Results

**Pair lengths** (2,842 distinct question + passage pairs in the top 50s): median 386 tokens, 90th percentile 1,320, longest 2,373. A 1,024 cut shortens 15% of pairs, 512 shortens 37%, and 256 shortens 69%.

**Latency, 50 candidates per search (ms):**

| Input length | CPU, 4 threads: median / p95 | CPU, 10 threads: p95 | MPS: median / p95 |
|---|---|---|---|
| 8,192 (no cut) | 29,984 / 37,391 | — | 11,186 / 17,727 |
| 1,024 | 13,796 / 17,417 | 16,148 | 7,336 / 10,512 |
| 512 | 8,702 / 9,976 | — | 4,725 / 5,883 |
| 256 | 5,013 / 5,058 | 5,003 | 2,708 / 2,875 |

**No length meets the 1.5 s bar.** At 256 tokens the CPU p95 is 3.4 × over it, and MPS is 1.9 × over. More threads barely help, since the M5's 6 efficiency cores add little to its 4 performance cores.

**Quality, top 50 reranked, 27 questions** (paired against the pool's own order, mean [95% interval], questions better / worse):

| Row | R@5 | R@10 | R@20 | Paired R@5 |
|---|---|---|---|---|
| 2ps (hybrid) | 0.457 | 0.522 | 0.756 | |
| + rerank, 8,192 | 0.505 | 0.648 | 0.787 | +0.048 [−0.09, +0.20], 5 / 4 |
| + rerank, 1,024 | 0.517 | 0.630 | 0.787 | +0.060 [−0.08, +0.21], 5 / 3 |
| + rerank, 512 | 0.385 | 0.568 | 0.815 | −0.072 [−0.23, +0.07], 2 / 5 |
| + rerank, 256 | 0.343 | 0.593 | 0.815 | −0.114 [−0.31, +0.09], 4 / 8 |
| 2ps-rq (hybrid, rewrites + question) | 0.664 | 0.731 | 0.889 | |
| + rerank, 8,192 | 0.554 | 0.759 | 0.944 | −0.109 [−0.32, +0.09], 5 / 9 |
| + rerank, 1,024 | 0.573 | 0.759 | 0.944 | −0.091 [−0.31, +0.11], 5 / 8 |
| + rerank, 512 | 0.375 | 0.744 | 0.889 | **−0.288 [−0.50, −0.08]**, 3 / 12 |
| + rerank, 256 | 0.353 | 0.667 | 0.898 | **−0.310 [−0.54, −0.08]**, 3 / 14 |

Depth 100 was no better than 50 at any length (results file).

## What this shows
- **Shorter inputs cost quality.** At 512 tokens or less, R@5 on the rewrite pool falls by about 0.3, an interval wholly below 0. Speed and quality pull opposite ways, and 1,024 is the shortest cut that still matches the full input.
- **Even uncut, the reranker helps the typed question's pool and hurts the rewrite pool's top 5 on this sample.** On 2ps, R@10 rises +0.13 (7 questions better, 3 worse), with rescues like rq-001 (rank 42 → 2) and cmp-016 (29 → 5). On 2ps-rq, R@5 falls −0.11 (5 better, 9 worse). The rewrites had already put many expected chunks at rank 1, and the reranker moves them to ranks 3–8. These 27 questions don't decide the verdict, but if this holds on the 81, ADR 0041's rule fails.
- **Why it loses, seen on two questions:** it prefers broad overview prose over the specific table the answer is in. For my-008 (LG에너지솔루션's main products, 2023 vs 2025), the hybrid pool's rank 1 is a "주요 제품 및 서비스" table chunk. The reranker scores it 0.51 to 0.58 and ranks it 18th, under "사업의 개요" and "기타 참고사항" prose (0.92 to 0.93). For text-003 (who audited 한섬's books in 2024), it puts "감사제도" prose above the external auditor's section. This is the risk SPEC §10.2 named: tables are 82% of our chunks.
- **Scores bunch near the top:** many unrelated chunks score 0.80 to 0.93 under the sigmoid. Task 5.4's cutoff will have a narrow band to work in.

## Options for the owner (checkpoint 5a)
ADR 0041 asks for the longest input length that keeps the CPU p95 ≤ 1.5 s. None does, so these go to the owner:
1. **Run task 5.3's verdict uncut, offline on MPS, and set S5 aside until it passes (recommended).** Latency matters only if the reranker is kept, and this sample hints that it may not be. On MPS that is about 11 s per search, roughly 30 minutes per development-set row (about 160 searches), so rows 3ps and 3ps-rq take about an hour. If the reranker passes, step 7's hosting decision chooses between options 2 and 3. If it fails, ADR 0041 decision 6 applies: generation gets the hybrid order, with no hosting cost.
2. **A hosted GPU for the model.** It needs measuring, and an always-on GPU has a monthly cost. Not measured here.
3. **An API reranker (Cohere, ADR 0041's named fallback, or another multilingual one).** It brings a key, spend per search, a new dependency, a second model to compare, and so a new ADR. Price and Korean quality need checking against current docs if chosen.
4. **Cut the input to 256 tokens and speed it up (int8 or ONNX).** Not recommended: it would need a further 3.4 × speed-up, and at 256 tokens quality already falls (R@5 −0.31 on the rewrite pool).
5. **A smaller multilingual cross-encoder.** It would need its own spike and a new ADR (ADR 0041 chose one model), and a smaller model is unlikely to read Korean tables better than this one.

## Limits
- 27 questions (39 searches); 20 of them also chose the embedding model, and all 27 tuned the fusion.
- CPU timing covers 10 searches. MPS covers all 39.
- One rewrite draw (Haiku 5.5, rw-1).
- The M5 is a laptop. Step 7's deployed CPU or GPU is unmeasured.
