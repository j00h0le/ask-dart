# Fusion spike: how to merge keyword and vector results

Date: 2026-11-26 · Follow-up to task 4.5 · Script: `research/spikes/fusion.py` (lists cached in git-ignored `data/processed/spike_cache/fusion_lists.json`) · Raw results: `research/spikes/fusion_results.json` · Decision: ADR 0038.

## Question
Task 4.5's slice row (10 questions) showed hybrid search, built as SPEC specified (keyword top 100 + vector top 100, RRF k = 60, equal weights), with a worse top 10 than vector search alone: paired R@10 −0.27 [−0.54, −0.02]. Should the merge change before the full corpus is embedded?

## Method
- **Questions:** every development question whose searches can be answered with vectors we already have: the model spike's 20 (task 4.2, vectors cached) and the slice's 10 (task 4.3, vectors in the database), 27 Korean questions after overlap (47 searches), plus 6 English duplicates. All 47 searches were fully covered by vectors.
- **Scored exactly like `evals.run --periods --split`** (the eval's own `split_filters` and `score_questions`). Each search's keyword top 100 and vector top 100 (exact cosine scan) were retrieved once and cached, so every merge is scored on the same lists.
- **Cached vectors checked:** the 4,372 chunks that have both a cached spike vector and a stored vector match (cosine ≥ 0.9999999); the filings were ingested before the cache was written.
- **Merges scored:** keyword alone, vector alone; RRF over k (1–100); RRF with a vector weight over a k × weight grid (k 5–100, weight 1–10); RRF with a shorter keyword list; convex combination of min-max-normalised scores (Bruch, Gai and Ingber, ACM TOIS 2023, https://arxiv.org/abs/2210.11934).
- **Leave-one-question-out** for every tuned family: the setting is picked on 26 questions and scored on the one left out, under two objectives: *balanced* (mean of R@10, R@20, R@50) and *pool* (mean of R@20, R@50: what the step 5 reranker's top-50 input needs, ADR 0034).

## Results (27 Korean questions)

| Merge | R@10 | R@20 | R@50 |
|---|---|---|---|
| Keyword | 0.34 | 0.41 | 0.67 |
| Vector | **0.56** | 0.66 | 0.81 |
| RRF k = 60, equal weights (SPEC, task 4.5) | 0.52 | 0.61 | **0.87** |
| Best-looking cells: RRF k = 10, vector × 3 / k = 60, vector × 3 / convex α = 0.8 | 0.60 / 0.52 / 0.60 | 0.70 / 0.75 / 0.68 | 0.85 / 0.87 / 0.85 |

Paired, RRF k = 60 equal against vector: R@10 −0.04 [−0.20, +0.12], 5 better, 5 worse; R@50 +0.07 [−0.06, +0.19], 4 better, 1 worse. Against keyword: R@10 +0.19 [+0.06, +0.33], 6 better, 0 worse (S1's rule); R@50 +0.20 [+0.03, +0.38].

Leave-one-out, what tuning on this sample would give on a new question:

| Family | Balanced: R@10 / R@20 / R@50 | Pool: R@10 / R@20 / R@50 |
|---|---|---|
| RRF k (equal weights) | 0.47 / 0.59 / 0.85 | 0.49 / 0.59 / 0.85 |
| RRF k × vector weight (whole grid) | 0.47 / 0.68 / 0.85 | 0.52 / **0.76** / 0.87 (picks k = 40, × 2, 27 of 27) |
| RRF k = 60 × vector weight | 0.48 / 0.75 / 0.87 | 0.52 / 0.71 / 0.87 |
| Convex combination | 0.52 / 0.65 / 0.85 | 0.53 / 0.63 / 0.85 |

The full grid is in the results file. Neighbouring cells differ by 0.06–0.08 at R@10, about two questions.

## What this shows
- **The slice's −0.27 was mostly its sample.** On 27 questions the equal merge is −0.04 against vector at R@10, not significant. The slice's 10 questions included the very questions that showed the problem (num-001, num-007, rq-001).
- **No tuned merge beats the equal merge where the pipeline needs it.** Under leave-one-out, no family reaches a higher R@50 than RRF k = 60 equal (0.87); none beats vector alone at R@10. The best-looking cells in the grid owe their lead to picking the peak of a noisy surface.
- **A vector weight may help R@20.** The whole-grid pool pick (k = 40, × 2) holds R@20 0.76 under leave-one-out, against 0.61 for the equal merge. That matters because S2 asks R@20 ≥ 0.65, and the equal merge is below it on this sample (vector alone: 0.66).
- **Weighting has a structural cost.** At k = 60 and vector × 3, every chunk in the vector top 100 outscores every keyword-only chunk, so a keyword-only find (num-009, keyword rank 16, vector none) can't enter the top 100; at k = 10, × 3, keyword rank 1 alone ties vector rank 23. Chunks with no vector for the active model (new filings before the embed job, a model swap) would be found by keyword only, and buried.
- **English:** every merge drops vector's English hits (R@10 0.17 → 0.00, n = 6); step 6a writes queries in the filings' Korean terms (ADR 0035).

## Limits
- 27 questions; 20 of them also chose the embedding model (task 4.2), which flatters vector search.
- Queries are the questions as written. Step 6a's query understanding writes report-term queries, which favour keyword search, so a weight fitted now is fitted to queries the system won't send.
- 54 Korean development questions with sources were used in neither spike: text-002, text-005, text-006, text-007, text-008, num-002, num-003, num-005, num-006, num-008, num-010, rq-003, rq-004, rq-005, cmp-001, cmp-002, cmp-003, cmp-006, cmp-007, cmp-008, cmp-009, cmp-010, cmp-011, cmp-012, cmp-013, cmp-014, cmp-015, cmp-017, my-002, my-003, my-004, my-005, my-006, my-007, my-011, my-012, my-013, qu-002, qu-003, qu-004, par-001, par-002, par-004, un-005, un-006, fu-001, fu-002, fu-003, fu-004, ev-001, ev-002, ev-003, ev-004, ev-006. Task 4.6 tests the rule in ADR 0038 on them. **Result (task 4.6):** B (RRF k = 40, vector × 2) passed and was adopted: R@20 +0.12 [+0.04, +0.22] and R@50 +0.05 against equal RRF on the 54 (`research/spikes/fusion_test.py`, ADR 0038 Outcome).

## Doubt review
A fresh-context reviewer tried to disprove a first proposal (switch to RRF k = 10 with vector × 3) and found it overfitted: its leave-one-out ran only in a family drawn around the winner, the gain rested on the questions that prompted the change, it lowered R@50 (the reranker's pool) for R@10 (which the reranker discards), and it buried keyword-only chunks. The proposal was dropped; the grid-wide leave-one-out, the pool objective and the pre-registered rule in ADR 0038 come from that review. The reviewer's concern that cached vectors could be stale was checked and does not apply (see Method).
