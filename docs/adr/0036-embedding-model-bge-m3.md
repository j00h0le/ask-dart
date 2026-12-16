# ADR 0036: BGE-M3 is the embedding model

Date: 2026-11-26 · Status: accepted (owner, 2026-11-26) · Settles SPEC §3's "Solar or BGE-M3"; schema and setting follow ADR 0028 · Table text settled by ADR 0040 (full text stays) · Question embedding in the hosted app: ADR 0081

## Context
Step 4 adds vector search beside keyword search. The model has to embed Korean prose and, mostly, Korean tables: 82% of chunks are tables. Embedding the full corpus takes hours, and a later switch means re-embedding everything side by side (ADR 0028). So task 4.2 tested candidates on a sample first. Numbers and method are in `research/findings/embedding-spike.md`. The test used:
- 20 stratified development questions, scored per sub-question (row `ps` form, 31 searches);
- the 24,202 chunks those searches can see;
- an exact cosine scan, so the numbers measure the model, not an index.

| Korean, 20 questions | R@10 | R@20 | R@50 |
|---|---|---|---|
| Keyword (today) | 0.39 | 0.49 | 0.76 |
| Hybrid with BGE-M3 | **0.59** | **0.67** | **0.88** |
| Hybrid with KURE-v1 | 0.57 | 0.62 | 0.81 |

- Hybrid with BGE-M3 vs. keyword at R@10: +0.20 [+0.05, +0.38], 5 questions better, 0 worse.
- KURE-v1 in hybrid is never better than BGE-M3 at R@10 or R@20, and worse on one question at each.
- KURE-v1 is a Korean fine-tune of BGE-M3 with a slightly higher published Korean score. On its own it gains on wording-led questions, which keyword already finds in hybrid, and loses on the table-row questions where vectors help most.

## Decision
- **The active embedding model is `BAAI/bge-m3`, dense output, 1,024 dimensions**:
  - Hugging Face revision `5617a9f61b028005a4858fdac845db406aefb181`, run with sentence-transformers;
  - full 8,192-token input;
  - questions and passages embedded the same way, with no instruction.
- **The revision is recorded on every vector and every eval result** (ADR 0028's "name and version"), so a silent upstream update can't mix vectors.
- **This ADR picks the model only.** What text gets embedded for tables (full text vs. labels without number cells, and whether XBRL notes are embedded) stays open for task 4.8 (ADR 0035). The table key keeps a text variant for that reason.
- **Embedding runs locally** on the owner's machine for the corpus (about 4.5–6.5 hours, $0). The job resumes after a stop (task 4.3). Where questions get embedded in the deployed app is decided in step 7.
- **Kept conditional on the full set (task 4.6). Condition met (2026-11-26):** row 2ps against 1ps, R@10 +0.24 [+0.15, +0.34] (S1); R@50 0.90, R@20 0.78 (S2) with ADR 0038's merge; vector alone (row 2ps-v) R@10 0.63. The sample is easier than the full set (keyword R@50 0.76 here vs. 0.65 on row 1ps), so S1 and S2 are not claimed from it. If row 2ps misses:
  - **S1 missed** (hybrid's paired R@10 gain over keyword not above zero): vector search is not kept as a layer, per S1. The model can't be blamed before task 4.8's table-text variant has been measured.
  - **S2 missed** (R@50 < 0.80 or R@20 < 0.65): the step 4 levers come first. These are the table-text variant (4.8), the filtered-scan setting (4.7) and query rewrites (4.9). After them, the reranker's depth of 100 in step 5. A model change is considered only if the misses trace to the model, and then side by side under ADR 0028.

## Alternatives
- **KURE-v1** (`nlpai-lab/KURE-v1`, MIT, same size and cost): tested and lost (above). It is the cheapest swap if Korean prose questions turn out to dominate later. It did better on the 5 English questions (vector R@50 0.80 vs. 0.50), but that is anecdote, and step 6a writes queries in Korean report terms anyway.
- **Upstage Solar Embedding 2** (API, $0.02 per 1M tokens, about $1.30 for the corpus): checked against its docs, then dropped by the owner before testing (2026-11-25). Its advantage is query-time hosting: an API call instead of a model server. It has no published Korean benchmark.
- **Qwen3-Embedding, OpenAI 3-large, Gemini embedding 2:** not tested. There is no official Korean evidence for Qwen3, and the paid APIs show no Korean edge in what we found.
- **BGE-M3's sparse (lexical) output** as a stand-in for, or third list beside, BM25: not tested. Keyword search is BM25 over Kiwi morphemes in Postgres (ADR 0027) and stays. A sparse list would add a second model output to store and index for a gain this test can't show.

## Consequences
- **Vector search can be built with no API spend.** Vectors are stored as half precision, 1,024 dimensions: about 0.31 GB plus the index. (Amended by task 4.3, owner-approved 2026-11-26: the `chunk_embeddings.embedding` column is an untyped `halfvec`, pgvector's documented pattern for models of different sizes in one column (ADR 0028), and the 1,024 lives on the model's partial HNSW index and in `embedding_models.dims`.)
- **The deployed app needs the model at query time.** Options are a server with about 1.1–2.3 GB of RAM for it, or a hosted endpoint. Embedding a question took 43 ms median on the M5's CPU; a cloud CPU is unmeasured. This counts toward the user's wait on top of S5's database budget, and step 7 measures it on the deployed setup. If hosting forces an API model, the switch is side by side (ADR 0028).
- **Raw English questions do poorly in hybrid** (R@10 0.00 on 5 questions), because keyword noise pushes out the vector's hits. This is acceptable until step 6a rewrites queries in Korean report terms; the English rows are reported each layer (S4, descriptive).
- **Reproducible:** `research/spikes/embedding_model.py` reruns the test, with both revisions pinned.

## Doubt review
A fresh-context reviewer tried to disprove the BGE-M3-only draft (2026-11-25). Acted on:
- the task's two-model minimum (KURE-v1 run);
- CPU latency measured;
- English reported;
- reproducible script, revisions pinned;
- the 91 cut-off chunks re-embedded;
- this ADR picks the model only;
- S2 not claimed, with a written plan if it misses;
- the sparse-output alternative listed.

Dismissed: narrow intervals from nested searches (the bootstrap resamples questions). A second opinion from a different AI model was offered and skipped by the owner (2026-11-26).
