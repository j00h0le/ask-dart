# ADR 0034: Retrieval scored per sub-question; reranker reads the top 50; targets restated

Date: 2026-11-25 · Status: accepted (owner, after the outside review of checkpoint 3) · Amends ADR 0033 (targets), SPEC §10.2 (reranker depth), §12 (evaluation) · Amended by ADR 0040 (S1 read on the Korean questions), ADR 0041 (step 5's gate: row 3ps-rq decides on R@5; S3's bar is 0.80 × R@50 of the row reranked) and ADR 0057 (answer targets confirmed at checkpoint 6a)

## Context
After checkpoint 3, an independent reviewer read the project cold. These findings were checked against the repo and hold:
1. **The step 4/5 targets contradicted each other.** SPEC §10.2 had the reranker narrow the top 20 to the top k. A reranker only reorders what it's given, so step 5's R@10 ≥ 0.60 (S3) needed step 4's R@20 well above S2's own 0.60. And the "room" ADR 0033 counted for the reranker was the top 100, which a top-20 reranker never sees.
2. **The layer table scored a search the agent won't run.** `evals.run` ran one search per question. The agent splits a comparison or trend into one search per company × period (SPEC §10.3), and SPEC §12.3 already said recall is "per sub-question". Of 81 scored Korean questions, 17 name 2–3 companies, 15 name 2–3 periods and 26 have 3–6 sources. S1's keep/drop rule would have been decided on the wrong search.
3. **Refusals and ask-backs are barely tested.** The locked development set expects 89 answers, 8 partial, 5 refusals and 1 clarify; the held-out set 17, 2, 1 and 0. A3 (refusal ≥ 90%) meant "5 out of 5", and a system that never refuses would still get about 92% of outcomes right. A7 (held-out within 0.10 of development) can't be detected on 20 questions, whose noise is about ±0.20.
4. **S4 (English) rests on 16 questions**: one question moves it about 6 points.
5. **Table quotes depend on how cells are written out** (` | `), so a parser change can break them. Task 3.8 checked this by hand with a one-off script.

## Decision
- **Per sub-question scoring (task 4.0).** `evals.run --split` runs one search per company (and, with `--periods`, per period or event) of a question's expected sources and ranks each source within its own search. The question text is the same in every search; sub-question wording arrives with the agent in step 6, so the split rows show what the split filters add. Each layer reports four rows: company only, `p` (periods), `s` (split), `ps` (both). **Targets are measured on the `ps` row.** Step 3 baseline, row 1ps: R@10 0.37, R@20 0.47, R@50 0.65 (row 1p was 0.28, 0.41, 0.57).
- **Recall@50 is reported:** it is the reranker's candidate pool.
- **The reranker reads the top 50** of hybrid search (a setting; 100 tested in step 5), not the top 20.
- **Targets restated** (replacing ADR 0033's S1–S5, on row `ps`):
  - S1 unchanged: a layer stays only if paired recall@10 improves with the 95% interval above 0.
  - S2 (step 4, vector + RRF): **R@50 ≥ 0.80** and **R@20 ≥ 0.65** (baseline 0.65, 0.47).
  - S3 (step 5, reranker over the top 50): **R@10 ≥ 0.65, and at least 0.80 × the step 4 R@50 it reranks.** The second half keeps S3 tied to what the reranker is given.
  - S4 becomes **description, not a gate:** English vs. Korean R@10 on the 16 English questions is reported each layer.
  - S5: hybrid search median ≤ 150 ms, p95 ≤ 400 ms; reranking 50 candidates p95 ≤ 1.5 s on the deployed setup (a local CPU number is reported beside it).
- **Answer targets:**
  - A3 and the clarify rate are measured on a **refusal and clarify probe set** written before step 6a's checkpoint: 30–40 questions about companies outside the corpus, periods not covered (FY2022, 2026 Q4), false premises, near-miss metrics and ambiguous names (LG, SK). It is written blind by a fresh agent under ADR 0020's rules, the owner checks every expected outcome, and it is a separate file (`evals/probes.jsonl`), so the locked test set is untouched.
  - Rates are reported with Wilson intervals (a standard confidence interval for proportions).
  - **A7 becomes description.** A new **A10** compares the full agent with the plain pipeline (ADR 0035).
- **Quote guard:** every eval run first checks that each test-set quote (and alternative) is still in its stored filing and stops if not. `tests/test_testset_quotes.py` runs the same check as an integration test after any parser or chunker change.

## Alternatives
- **Keep one search per question and only fix the reranker depth.** Rejected: comparison and multi-year questions are the most weighted types and gain most from splitting (13 better, 0 worse at R@10), so the old rows would misjudge layers for exactly the questions the agent is built for.
- **Score with sub-question wording written by hand.** Rejected for now: those would be new test-set text written after seeing search results (ADR 0020). Step 6 scores the agent's own sub-questions end to end.
- **Add refusal questions to the locked test set.** Rejected: the set is locked. A separate probe set keeps the locked scores comparable and lets refusal behaviour be measured with enough questions.
- **Rerank the top 100 by default.** Deferred to step 5's measurement: 100 doubles reranker cost and latency, and row 1ps gains 0.16 from R@20 to R@50 but more depth may add little after vector search.

## Consequences
- Row 1ps is the baseline for steps 4 and 5; rows 1 and 1p stay in the table for comparison with older results.
- The split rows run about 1.5 times as many searches (150 for 97 questions).
- Step 5 measures reranker cost and latency at 50 candidates, and tests 100.
- The probe set is a new task before step 6a's checkpoint; the owner approves its templates.
