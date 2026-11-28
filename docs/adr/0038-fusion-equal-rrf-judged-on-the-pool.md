# ADR 0038: Hybrid fusion is RRF k = 40 with vector × 2 (adopted by a pre-registered test over equal RRF k = 60), judged on the reranker's pool

Date: 2026-11-26 · Status: accepted (owner, 2026-11-26); decision 3 run at task 4.6: **B adopted** (see Outcome) · Follows task 4.5 · Amends SPEC §10.2's RRF line · Evidence: `research/findings/fusion-spike.md`, `evals/results/README.md` (layer 2)

## Context
- SPEC §10.2 said RRF "needs no tuning". Task 4.5 built it as specified (keyword top 100 + vector top 100, k = 60, equal weights). On the 10-question slice its top 10 was worse than vector alone (R@10 −0.27 [−0.54, −0.02]) while its top 50 was the best of the three layers (R@50 0.90).
- A fusion spike scored merges on the 27 Korean questions that already have vectors (47 searches), with leave-one-question-out for every tuned family:
  - Equal RRF k = 60: R@10 0.52, R@20 0.61, R@50 0.87. Vector alone: 0.56, 0.66, 0.81. Keyword: 0.34, 0.41, 0.67.
  - Against vector, R@10 −0.04 [−0.20, +0.12]: the slice's drop was mostly its sample.
  - No tuned merge (RRF over k, vector weight over a k × weight grid, a shorter keyword list, convex combination of normalised scores) beats equal RRF's R@50 under leave-one-out, and none beats vector alone at R@10.
  - A vector weight may lift R@20: the whole-grid pick for R@20 + R@50 (k = 40, vector × 2) holds 0.76 under leave-one-out. Equal RRF's 0.61 is below S2's R@20 ≥ 0.65 on this sample.
- What step 4's output is for: step 5's reranker reorders hybrid's top 50 (ADR 0034). Order inside the top 50 is discarded; which chunks are in it carries forward.

## Decision
1. **Keep RRF with k = 60 and equal weights.** No code change. *(Superseded at task 4.6 by decision 3's test: B adopted, see Outcome.)*
2. **Fusion is judged on the candidate pool (R@50 first, then R@20), not on its own top 10.** The reranker sets the final order. Hybrid's R@10 can be below vector alone; that is reported, not a reason to change the merge. S1 (paired R@10 against the previous layer, row 1ps) still applies to the layer as a whole.
3. **One pre-registered test at task 4.6**, on the 54 Korean development questions with sources used in neither spike (listed in the findings note), row `ps` form, paired, 95% bootstrap intervals:
   - Candidates, fixed now: **A** equal RRF k = 60 (the default); **B** RRF k = 40 with vector weight 2 (the only alternative); **C** vector alone (row 2ps-v).
   - **B replaces A only if** B's paired R@20 against A has its interval above 0 **and** B's paired mean R@50 against A is ≥ 0.
   - **C replaces A only if** C's paired R@50 against A has its interval above 0 (the keyword half then adds nothing to the pool). Otherwise hybrid stays: it also covers chunks without a vector and exact terms, and step 6a's report-term queries favour keyword search.
   - Anything else keeps A. No other setting is tried on these questions.
   - S1 and S2 are read on all 81 Korean questions as planned, and also reported on the 54.
4. **SPEC §10.2's line changes** from "Standard and needs no tuning" to the rule above.

## Why not switch now
- **Overfitting.** The best cells of the grid sit on a surface where neighbours differ by two questions; picking the peak inflated them. A first proposal (k = 10, vector × 3) looked best in-sample (R@10 0.60) and failed the doubt review: it lowered R@50, and its leave-one-out ran only inside a family drawn around it.
- **Weighting buries keyword-only finds.** At k = 60, vector × 3, every chunk in the vector top 100 outscores every keyword-only chunk; chunks with no vector yet (new filings before the embed job, a model swap) would be found by keyword only and land below the top 100.
- **Wrong queries.** The spike searched the questions as written; step 6a's query understanding writes report-term queries (ADR 0035), which shift the balance toward keyword search.
- **20 of the 27 questions also chose the embedding model** (ADR 0036), which flatters vector search and pushes any fitted weight up.

## Consequences
- Checkpoint 4a can proceed on the current code. Task 4.6 adds the test in decision 3 (one extra comparison row; the spike's cached-lists approach makes the B and A rows cheap).
- If S2's R@20 misses on the full set with A, decision 3's B is the pre-registered answer; nothing else is tuned on the development set.
- The held-out set (step 7) is still the only clean read of whatever is chosen.
- *(As first written; B was adopted, so `rrf()` now takes weights.)* `rrf()` stays unweighted. If B is adopted, `rrf()` gains per-list weights, and a test pins how ties break with weights (a best single rank no longer means the strongest evidence).

## Alternatives considered
- **Convex combination of normalised scores** (Bruch et al., ACM TOIS 2023, https://arxiv.org/abs/2210.11934, which finds it beats RRF when tuned): no better than equal RRF here under leave-one-out (R@50 0.85), and BM25 score scales vary by query, which rank fusion avoids.
- **Vector alone:** best R@10 on this sample, but lower R@50 (0.81 vs 0.87) and blind to chunks without a vector; tested as C.
- **Shorter keyword list:** worse at every k under leave-one-out.
- **Union of both top 50s as the reranker's input:** a step 5 question (the reranker's depth, ADR 0034), not a fusion one.

## Outcome (task 4.6, 2026-11-26)
- **Full set with A** (row 2ps-A, 81 Korean questions): R@10 0.59, R@20 **0.649**, R@50 0.86. S1 met; S2's R@20 missed by a hair, the case decision 3 answers.
- **Pre-registered test** (`research/spikes/fusion_test.py`, 54 unseen questions, 89 searches): A 0.63 / 0.67 / 0.86, B 0.65 / 0.79 / 0.91, C 0.66 / 0.74 / 0.90 (R@10 / R@20 / R@50). B vs A: R@20 +0.123 [+0.037, +0.219], 8 better, 1 worse; R@50 +0.052, 4 better, 0 worse. C vs A: R@50 +0.034 [−0.028, +0.102]. **B replaces A; C does not.** (Had both passed, the ADR named no order; the script would have reported C.)
- **Tested vs. shipped B:** the script's B breaks an exact score tie by the better single rank; the shipped `rrf` breaks it by the stronger single term (task 4.6). At k = 40 with weights (1, 2) such ties are rare, so the two are effectively the same merge. The script builds A itself with `rrf()` and no weights (since task 4.6 the shipped `fuse` is B) and uses the exact scan; rerun at checkpoint 4b, it reproduces these numbers exactly.
- **Doubt review:** a fresh-context reviewer rebuilt B with exact fractions (all 54 questions' ranks matched), checked the question list against both spikes, the direction of the paired differences and the cache; the R@20 lower bound stays above 0 with any one or two of the moving questions dropped. Its main point is a trade-off, kept below.
- **Adopted:** `rrf()` gained per-list weights; hybrid search uses k = 40, weights (keyword 1, vector 2). Ties with weights go to the stronger single term, then the earlier list (with equal weights this is the old rule); a test pins it. It differs from the test script's tie rule (better single rank) in one rank of one question (un-005, 15 vs 16), same recall at every k.
- **Full set with B** (row 2ps): R@10 0.61, R@20 0.78, R@50 0.90; against 1ps R@10 +0.238 [+0.148, +0.341]. Against vector alone: R@10 −0.02 (n.s.), R@20 +0.07 [+0.006, +0.142], R@50 +0.03 [+0.004, +0.067]. The clean read is the 54 (0.65 / 0.79 / 0.91) and, later, the held-out set.
- **Trade-off accepted: B is close to vector search with a keyword boost.** Across the test's searches A's top 50 held 931 keyword-only chunks, B's 12: a chunk only keyword search finds reaches the top 50 from about rank 4 or better. The risk this ADR named, chunks with no vector being buried, is now closed in the ingest: it embeds every new or changed chunk and exits 1 if any is left without a vector (`vectors_checked`); a model swap re-embeds side by side before it goes active (ADR 0028). Still unmeasured: step 6a's report-term queries, which favour keyword search; the merge is read again at checkpoint 6a.
