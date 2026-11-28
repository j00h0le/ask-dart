# ADR 0041: Reranker: BGE-reranker-v2-m3 alone, top 50, judged on the rewrite pool by a rule fixed before any run

Date: 2026-11-28 · Status: accepted (owner, 2026-11-28); decision 1 (the model) superseded by ADR 0043 · Build step 5, task 5.0 · Amends ADR 0034 (step 5's gate: deciding row and the S3 bar) and SPEC §2, §3, §10.2, §12 · Replaces the keep rule the owner set on 2026-11-27 (`.ade/state.md`, `tasks/plan.md` Phase 4) after a doubt review

## Context
- Step 5 adds a reranker over hybrid search (SPEC §10.2). ADR 0034 set its targets on row `ps` (period filters, one search per sub-question): S1 keep a layer only if paired R@10 improves with the interval above 0; S3 reranked R@10 ≥ 0.65 and ≥ 0.80 × the step 4 R@50 (0.72 for row 2ps); S5 reranking 50 candidates p95 ≤ 1.5 s on the deployed setup.
- Step 6a won't search the typed question alone: it searches report-term rewrites plus the question (task 4.9, SPEC §10.2). On that pool (row 2ps-rq, Haiku 5.5 rewrites rw-1 + question) the hybrid top 10 already holds R@10 ≈ 0.76–0.80, and R@50 is 0.97. Downstream reads the **top 5** (default k) and the **score cutoff** (the evidence check, SPEC §10.3), not R@10.
- On 2026-11-27 the owner fixed a rule before any reranker ran: pass S1 and S3 on 3ps, and don't lose on 3ps-rq (paired R@10 mean ≥ 0, interval not wholly below 0); if they disagree, the owner decides; the cutoff tuned on both rows.
- SPEC §3 and §10.2 planned to test two multilingual rerankers (BGE-reranker-v2-m3 and Cohere's). On 2026-11-28 the owner chose BGE-reranker-v2-m3 alone: local, no key or spend, already servable through the `embed` group's sentence-transformers, and multilingual (the concern in §10.2 was English-only rerankers).

## Doubt review of the 2026-11-27 rule (fresh-context reviewer, 2026-11-28)
Twelve findings, classified against the rule's text:
1. **The strict test sat on 3ps, the search 6a won't run; 3ps-rq only had to "not lose", and its two conditions were nearly one** (a bootstrap interval almost always holds its mean). Valid, acted on: 3ps-rq decides.
2. **Judged on R@10, while downstream reads the top 5 and the cutoff; R@10 on the rewrite pool is near its ceiling.** Valid, acted on: R@5 decides, R@10 must not fall.
3. **Chosen and judged on the same 81 questions (two models × two depths × a cutoff).** Valid, acted on: one model (the owner's choice) and depth 50 fixed in advance leave nothing to choose on the judging questions. The input length is picked on the 27 step 4 spike questions (task 5.1) and is a latency choice, not a quality one.
4. **"The owner decides" when rows disagree lets the call follow the results.** Valid, acted on: 3ps-rq decides; an override is recorded here with its reason.
5. **The cutoff can't be tuned as written.** Valid, acted on. Questions with no sources are never searched and have no rewrites; the development set has 6 (3 ask for years not yet filed, so they return nothing). Recall is scored before the cutoff; step 5 sets a provisional cutoff from the answerable side; step 6a's probe set sets the final value.
6. **No rule for choosing between two rerankers.** Moot: one model.
7. **S3's bar didn't follow the depth or the row.** Valid, acted on: 0.80 × R@50 of the row being reranked.
8. **The rewrite-pool setup was ambiguous (which 50, which query text).** Valid, acted on: the top 50 of the RRF merge of the rewrite searches, reranked against the original question text (earlier user turns + question), per sub-question. 6b's own sub-question wording is a later measurement.
9. **The sample and the rewrite draw weren't set.** Valid, acted on: 81 Korean questions; the single Haiku draw is a named limit.
10. **No fallback if the reranker is dropped, while the evidence check needs a reranker score.** Valid, acted on: see decision 6.
11. **S5 can't be read on a deployed setup at step 5.** Valid, acted on: a step 5 proxy, rechecked at step 7.
12. **The rule lived only in the plan and state, and the held-out set has no cached rewrites.** Valid, acted on: this ADR; held-out rewrites are written at step 7 with the frozen rw-1 prompt before any held-out score is seen.

Two consistency reviews (ADRs against SPEC; docs against code) found that the planned task 5.1 assumed cached candidate lists that don't exist (results keep only ranks), that the eval can't score R@100, and that the rewrite merge returns each chunk's ranks from one sub-search. These shape tasks 5.1–5.2, not the rule. Cross-model review was offered and not taken.

## Decision
1. **Model:** BGE-reranker-v2-m3 alone (owner, 2026-11-28). Its input length is set at task 5.1: the longest that keeps the S5 proxy.
2. **Depth:** the top **50** of hybrid search, fixed now (ADR 0034's default). Depth 100 is reported as description, with R@100.
3. **Recall is scored before the cutoff.** The cutoff never changes the numbers that judge the reranker.
4. **The keep rule, run once at task 5.3:**
   - **Deciding row 3ps-rq**: the 2ps-rq pool (Haiku 5.5 rw-1 rewrites + question, RRF merge) reranked against the original question, 81 Korean questions, paired against 2ps-rq with `evals.compare`: **R@5 mean > 0, and the 95% interval's lower bound ≥ −0.03 for both R@5 and R@10.** With 81 questions the R@5 interval is about ±0.06 wide, so this asks for a mean gain of roughly +0.03 or more.
   - **Row 3ps** (row 2ps reranked, question as typed): S1 and S3 read and reported, not gating. S3's bar = 0.80 × R@50 of the row being reranked (0.72 on 2ps; about 0.78 on 2ps-rq).
   - **Rows disagree:** 3ps-rq decides. An owner override is written here with its reason.
5. **Cutoff (task 5.4), provisional:** the highest cutoff that keeps an expected source above it for ≥ 95% of answerable sub-questions, set on 3ps and 3ps-rq, with how far it moves between them. The 6 no-source development questions are description only. Step 6a's probe set (30–40 questions) sets the final cutoff and its refusal side.
6. **If the order fails the rule:** generation gets the hybrid order, and the reranker may still supply the score the evidence check reads; step 6a decides that rule (or a hybrid-rank rule) on its own measurements.
7. **S5 at step 5:** reranking 50 candidates p95 ≤ 1.5 s on the M5 CPU (MPS reported). Rechecked on the deployed setup at step 7.

## Alternatives considered
- **Keep the 2026-11-27 rule.** Rejected: findings 1, 2 and 5.
- **Test two rerankers (BGE and Cohere).** Not taken (owner): a key, spend and a dependency for a comparison the plan doesn't need. Cohere stays the fallback if BGE can't meet S5 (task 5.1 takes that to the owner).
- **Pick the depth on the 27 spike questions, judge on the other 54 (ADR 0038's pattern).** Rejected once only one model remained: it would halve the judging sample to choose one setting that ADR 0034 already defaults, and the eval can't score subsets. Judging on all 81 includes the 27 that tuned hybrid search, which, if anything, favours the hybrid baseline.
- **Gate on R@10 with S1's "interval above 0".** Rejected: near the ceiling on the rewrite pool, and not what step 6a reads.

## Consequences
- ADR 0034's S1/S3 rows stay as written for steps 3–4; for step 5, this ADR decides. SPEC §2 and §12.4 say so.
- `evals/README.md` reading rule 3: R@10 stays the headline k, except step 5's keep rule, which reads R@5.
- Task 5.2 adds `evals.run --rerank`, R@100 and rerank latency; task 5.3 runs the rule once and writes the verdict here before anything else is tuned.
- Limits: one Haiku rewrite draw; 81 questions; the cutoff rests on the answerable side only until step 6a.

## Outcome
**Keep rule (task 5.3, 2026-11-28): passed; the reranker stays** (Voyage rerank-3 with ADR 0043's instruction, depth 50). Row 3ps-rq against 2ps-rq, 81 Korean questions: R@5 **+0.100 [+0.002, +0.205]** (20 better, 9 worse), R@10 **+0.151 [+0.081, +0.224]** (16 / 0). Every condition holds: R@5 mean > 0, both lower bounds ≥ −0.03. On the 54 questions outside the spike (ADR 0043 decision 6): R@5 +0.074 [−0.043, +0.188] (12 / 6), R@10 +0.120 [+0.046, +0.207], so no owner reason was needed. Runs and the rest of the step 5 rows: [`evals/results/README.md`](../../evals/results/README.md).
- **The run was made twice.** In the first run (`2026-11-28T172251_*`), 16 of 150 Voyage calls failed fast and fell back to the hybrid order, leaving 6 Korean questions unreranked. It passed too (R@5 +0.100 [+0.007, +0.195], R@10 +0.127 [+0.062, +0.190]), but the rule hadn't planned for fallbacks. The owner chose a rerun with the same settings and an eval-only retry (up to 3, 5 s doubling wait; the request path keeps 2 s and no retry). The rerun (`2026-11-28T172732_*`) is the verdict: 3 first-try failures (HTTP errors), 0 after retries. Recall is identical between the runs on every Korean question that reranked both times; a few ranks moved within the same k, so Voyage's order varies slightly from run to run.
- **Rows agree:** row 3ps meets S1 (R@10 interval above 0) and S3 (R@10 above both bars); depth 100 adds nothing over 50; the S5 proxy holds (rerank p95 under 1 s from this laptop). Numbers in the results README linked above.
- **Cutoff (task 5.4, decision 5): 0.6679 on row 3ps-rq, 0.6675 on 3ps (Korean); moves 0.0004.** Provisional and tied to ADR 0043's instruction; step 6a's probe set sets the final value. Read over the sub-questions with an expected source in the top 5 (what the cutoff splits); recall misses and sources below 5 are counted apart, since read over every answerable sub-question no cutoff reaches 95% on 3ps. English sits lower (0.5735). Details: [`evals/results/README.md`](../../evals/results/README.md).
- **Cutoff at checkpoint 5's rerun: 0.6678 on 3ps-rq, 0.6676 on 3ps** (same recall on every question). Voyage's scores move about 0.0002 from run to run, as much as between the rows, so `rerank.PROVISIONAL_CUTOFF` is 0.6678, the lower 3ps-rq value.
