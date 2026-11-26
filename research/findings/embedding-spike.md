# Embedding model test: does a vector model help on our filings, and at what cost

Date: 2026-11-25 to 26 · Task 4.2 (spike) · Script: `research/spikes/embedding_model.py` (kept in the repo after the doubt review, so the numbers can be rerun; vectors cached in git-ignored `data/processed/spike_cache/`) · Raw results: `research/spikes/embedding_model_results_<model>.json`. It reuses `evals.run.score_questions` and `split_filters`, so it scores exactly like the eval. Decision: ADR 0036.

## Question
Step 4 adds vector search beside keyword search (SPEC §10.2). Before any table, migration or spend: does a multilingual embedding model find the test set's passages better than keyword search on Korean filings, which are 82% tables, and what would embedding the whole corpus cost?

## Candidates (checked against current docs, 2026-11-25)

| | BGE-M3 (`BAAI/bge-m3`) | KURE-v1 (`nlpai-lab/KURE-v1`) | Upstage Solar Embedding 2 (API) |
|---|---|---|---|
| What it is | multilingual model | BGE-M3 fine-tuned on Korean retrieval data | Upstage's API model |
| Vector size | 1,024 | 1,024 | 1,024 |
| Max input | 8,192 tokens | 8,192 tokens | 8k tokens |
| Our chunks | ≤ 3,000 chars; 1.66 chars per token (measured, BGE-M3 tokenizer); median 277 tokens, max 2,342 | same tokenizer | fits (8k) |
| Price | free; 2.27 GB of weights | free; same size | $0.02 per 1M tokens: about $1.30 for the corpus (~67M tokens by the BGE-M3 count; Solar's tokenizer may differ) |
| Query vs. passage | the same input, no instruction | the same | two model ids (`solar-embedding-2-query` / `-passage`) |
| Licence | MIT | MIT | commercial API |
| Query-time hosting (step 7) | the deployed backend has to run the model (or a hosted endpoint does) | the same | one HTTPS call per question |
| Published Korean evidence (KURE-v1 card: NDCG@10 on 8 Korean retrieval sets) | 0.687 | 0.695 | none |

For comparison, the same card gives multilingual-e5-large 0.664 and OpenAI 3-large 0.617.

Sources: https://huggingface.co/BAAI/bge-m3 · https://huggingface.co/nlpai-lab/KURE-v1 · https://console.upstage.ai/docs/capabilities/embed · https://console.upstage.ai/docs/resources/changelog (Solar Embedding 1 retires 2026-12-31) · https://www.upstage.ai/pricing

**Run: BGE-M3 and KURE-v1.** Solar Embedding 2 was checked against its docs, and then the owner decided not to use it (2026-11-25), so it was not tested. Two more were looked at and not tested:
- **Qwen3-Embedding:** Apache-2.0. Only community evidence for Korean, so it didn't meet the task's bar.
- **OpenAI 3-large and Gemini embedding 2:** $0.13 and $0.20 per 1M tokens. No Korean edge in the evidence found.

## Method
- **20 development questions** (Korean, with sources), picked with a fixed seed (20261125) and stratified by type:
  - text, number, recent quarter, comparison and multi-year: 3 each;
  - event: 2;
  - follow-up, partial and query understanding: 1 each.

  The ids are in the results files.
- **Row `ps` form:** one search per company × period, or per event, of the expected sources (`--periods --split`). That gives 31 searches. The 24,202 chunks those searches can see (16% of the corpus, 18.1M characters) were embedded by each model.
- **Embedded text:** contextual header + newline + chunk content, the same text the keyword index holds. The table-text variant (labels without the number cells, ADR 0035) is not tested here; it is a step 4 option.
- **Dense output** via sentence-transformers (each model's own pooling config; vectors normalised), on the M5's GPU (Metal), batches of 8.
  - Revisions pinned: BGE-M3 `5617a9f6…`, KURE-v1 `444abe2a…` (Hugging Face).
  - Library versions: sentence-transformers 6.3.0, torch 2.15.0, transformers 5.24.1.
  - BGE-M3's first run capped input at 2,048 tokens, which cut the tail off **91 chunks (0.4%)**. Those chunks were re-embedded at the full 8,192 (`embed bge-m3 --long`), and the scores didn't move. KURE-v1 ran at 8,192 from the start.
- **Exact cosine scan** over the filtered chunks, with no index, so the numbers measure the model, not an index setting.
- **Hybrid:** keyword top 100 and vector top 100 under the same filters, merged by RRF (k = 60).

## Results (20 Korean questions, recall per sub-question)

| Layer | R@10 | R@20 | R@50 |
|---|---|---|---|
| Keyword (BM25), same questions | 0.39 | 0.49 | 0.76 |
| BGE-M3 vector only | 0.58 | 0.70 | 0.85 |
| KURE-v1 vector only | 0.49 | 0.63 | 0.83 |
| **Hybrid, BGE-M3** | **0.59** | **0.67** | **0.88** |
| Hybrid, KURE-v1 | 0.57 | 0.62 | 0.81 |

Paired, on the same questions (95% bootstrap intervals):
- **Hybrid (BGE-M3) vs. keyword**, R@10: **+0.20 [+0.05, +0.38]. 5 better, 0 worse.** R@20 +0.18 [−0.03, +0.38]; R@50 +0.12 [−0.08, +0.33].
- **Hybrid (KURE-v1) vs. keyword**, R@10: +0.18 [+0.03, +0.35]. 4 better, 0 worse.
- **KURE-v1 vs. BGE-M3:**
  - In hybrid, KURE-v1 is never better at R@10 or R@20, and worse on one question at each: R@10 −0.03 [−0.08, 0.00]; R@20 −0.05 [−0.15, 0.00]. R@50 −0.07 [−0.25, +0.10], 1 better, 3 worse.
  - Vector alone, R@10: −0.09 [−0.30, +0.12]. KURE-v1 wins on `text-003`, `cmp-004` and `cmp-005`, the questions where the exact words matter. It loses on five number, recent-quarter, event and comparison questions, the table-row questions where BGE-M3 had helped most.
  - So the Korean fine-tune, trained on Korean prose and QA data, doesn't carry over to these filings' tables. And the questions it gains, keyword search already finds in hybrid.
- **BGE-M3 vector vs. keyword**, R@10: +0.19 [−0.04, +0.43]. 7 better, 3 worse. The vector finds table rows that keyword missed; keyword wins where the question's exact words were the signal. That is why the merge keeps most of both.

**English (5 duplicates of the sampled questions; description only):**

| | Keyword | BGE-M3 vector | KURE-v1 vector | Hybrid (either) |
|---|---|---|---|---|
| R@10 | 0.00 | 0.20 | 0.30 | 0.00 |
| R@50 | 0.00 | 0.50 | 0.80 | 0.30 |

- Keyword search can't match English words against Korean filings, and in the merge its noise pushes out the vector's hits.
- KURE-v1 does better on English alone, but on 5 questions that is anecdote.
- Step 6a's query understanding writes the search queries in the report's Korean terms (ADR 0035), which should close this gap for either model.

**How far to trust this.** 20 questions give wide intervals, and this sample is easier than the full set: keyword R@50 is 0.76 here against 0.65 on row 1ps. Treat the result as two findings: the model clearly helps and keyword still adds something; KURE-v1 gives no reason to pick it over BGE-M3. It is not an estimate of S1 or S2; those are read on the full set in task 4.6.

## Cost and time (measured on the M5 MacBook, 16 GB; both models the same size)
- **Embedding:** 24,202 chunks in 51 min with either model, i.e. 7.9 chunks/s or 5,900 characters/s. The longest chunks are slowest, about 2/s at 3,000 characters. The GPU did the work; CPU sat at about 6%.
- **Full corpus (151,413 chunks, ~112M characters): about 4.5–6.5 hours locally, $0.** The sample's chunks average 747 characters, close to the corpus's 739, but long tables dominate the time. The job must resume after a stop; task 4.3 plans that.
- **Query embedding** (25 sample questions, after warm-up):

  | | M5 GPU | M5 CPU only |
  |---|---|---|
  | BGE-M3 (median / p95) | 20 / 23 ms | 43 / 46 ms |
  | KURE-v1 (median / p95) | 21 / 22 ms | 40 / 41 ms |

  - A small cloud server's CPU will be slower than the M5's cores, and that is not measured. Embedding the question comes on top of S5's database-search budget (median ≤ 150 ms). Step 7 measures it on the deployed setup.
- **Storage:** `halfvec(1024)` is about 2 KB per vector, about 0.31 GB for the corpus plus the HNSW index. That is inside ADR 0028's estimate.

## Doubt review (fresh-context reviewer, 2026-11-25)
- Acted on:
  - only one model had been measured, so KURE-v1 was run;
  - CPU latency measured;
  - English reported;
  - the script and results moved into the repo;
  - model revisions pinned;
  - the 91 cut-off chunks re-embedded;
  - the full-corpus time given as a range.
- In ADR 0036's wording:
  - it chooses the model only, and leaves the table-text variant open (ADR 0035);
  - S2 is not claimed from this sample (hybrid R@20 0.67 is close to the 0.65 bar, on an easier sample); task 4.6 decides it on the full set, and the ADR says what happens if it misses;
  - BGE-M3's sparse output, a possible stand-in for BM25, is listed as an alternative.
- Noise: "the intervals are too narrow because searches are nested in questions". Scoring makes one record per question, so the bootstrap resamples questions.

## Open for later steps
- **Step 7:** where questions get embedded. Options are a server with the model loaded (about 2.3 GB of RAM in fp32, about 1.1 GB in fp16) or a hosted BGE-M3 endpoint. Measure latency against S5 there. ADR 0028 keeps a later model switch side by side if hosting forces one.
