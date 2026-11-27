# ADR 0040: Table chunks keep their full text for embedding; `labels` rejected, `no-notes` held back

Date: 2026-11-27 · Status: proposed (owner's call at checkpoint 4, especially decision 2) · Task 4.8 · Settles SPEC §10.2's "what gets embedded for tables" and ADR 0036's open table-text variant · Evidence: `evals/results/README.md` (layer 2, task 4.8); hybrid runs `2026-11-27T113722_*` (full), `113752_*` (no-notes), `171032_*` (labels); vector-only runs `171529_*`, `171543_*`, `171557_*`

## Context
- 82% of chunks are tables (124,330 of 151,413), and number-heavy tables were expected to embed poorly. Since task 4.6 every chunk is embedded as `full`: header, newline, content, the same text keyword search holds (ADR 0017).
- Two alternatives were planned (SPEC §10.2, ADR 0035), each measured on row 2ps (hybrid, period filters, one search per sub-question) and on the vector layer alone, paired against `full`:
  - **`labels`**: each markdown table cut to its non-figure cells. Header row whole, separator row dropped, every other row keeps the cells that aren't only digits, separators, signs, brackets, % or dashes (row labels, and also names, ratings and addresses); captions, units and prose outside the table stay. Not a clean "no numbers" text: a cell like `△1,234` (Korean filings' minus sign) or `999,999원` counts as a word and stays. Stored side by side as variant `labels`. 124,302 table chunks embedded locally in 4.1 h, $0; 27,111 chunks got their `full` vector copied because their `labels` text is the same (the 27,083 text chunks and 28 tables with no figure cells): the embed job now copies a same-model vector of another variant when the text hash matches. Table text is 70% of its `full` length.
  - **`no-notes`**: every table chunk under a notes section (`…재무제표 주석`) gets no vector to find (76,586 tables: 62% of tables, 51% of all chunks); keyword search still finds them. Measured at search time (`EmbeddingSpec.skip_notes_tables`), so nothing was deleted. This is wider than "XBRL notes tables": it also covers filings without XBRL notes (159 of 180 regular filings have them, ADR 0037) and notes prose stored as one-column tables (11% of a 3,847-table sample; 22% mostly words, review count).
- All runs used the exact vector scan on one working tree (the result files say `dirty: true` at 36ba58c; this ADR's commit adds the code). `full` with the exact scan gives the shipped rows 2ps and 2ps-v's ranks on every question (ADR 0039). The merge (RRF k = 40, vector × 2, ADR 0038) was tuned on `full`, which is why the vector-only rows are reported too.
- Paired, `evals.compare --language ko|en`:

| Against `full` | R@5 | R@10 | R@20 | R@50 |
|---|---|---|---|---|
| `labels`, hybrid, Korean (n = 81) | | −0.080 [−0.152, −0.010], 4 better, 13 worse | −0.146 [−0.224, −0.074], 0 / 14 | −0.051 [−0.105, 0.000], 1 / 8 |
| `labels`, vector only, Korean | | −0.163 [−0.245, −0.086], 1 / 16 | −0.094 [−0.173, −0.019] | −0.066 [−0.121, −0.016] |
| `no-notes`, hybrid, all 97 | | **+0.059 [+0.014, +0.111]**, 11 / 3 | +0.027 [−0.012, +0.067] | +0.031 [−0.007, +0.072] |
| `no-notes`, hybrid, Korean (n = 81) | −0.025 [−0.062, 0.000], 0 / 3 | +0.028 [−0.009, +0.069], 7 / 3 | +0.002 [−0.039, +0.039] | +0.008 [−0.029, +0.045] |
| `no-notes`, hybrid, English (n = 16) | | 0.19 → 0.41 | 0.34 → 0.50 | 0.63 → 0.77 |
| `no-notes`, vector only, Korean | | +0.025 [−0.021, +0.076], 5 / 2 | +0.023 [−0.025, +0.074] | +0.019 [−0.023, +0.056] |
| `no-notes`, vector only, English | | +0.188 [+0.031, +0.375], 4 / 0 | | |

- Row 2ps with `full`: R@10 0.61, R@20 0.78, R@50 0.90 (Korean). With `labels`: 0.53, 0.63, 0.85. With `no-notes`: 0.63, 0.78, 0.91.
- What `no-notes` breaks: the two Korean questions whose answer is in a notes table lose it. num-007 goes from rank 18 to outside the top 50, cmp-005 from rank 1 to 48 (also my-012 and rq-001 worse at R@10). Only 10 of the test set's 200 gold sources sit in notes sections, while notes tables are half the corpus, so the test set barely samples the questions this variant costs, and S1 has no guard for a small group that gets worse. Korean source ranks move 45 up and 19 down, mostly without crossing a cutoff: notes tables do crowd the `full` vector list, but that is description, not a test.
- Why `labels` loses is not settled. Chunks sharing their exact text with another table of the same filing rise from 1,908 to 3,684, so look-alike tables are only part of it; the figures, column layout and units evidently help the model tell tables apart.

## Decision
1. **`full` stays the active embedding text** (`embed.ACTIVE` unchanged). **`labels` is rejected**: it fails S1 and is worse at every cutoff, in hybrid and in the vector layer alone, on any reading.
2. **`no-notes` is held back, not adopted**, pending the owner. On the eval README's written reading (paired, whole development set, n = 97) it passes S1's R@10 rule. Read on the 81 Korean questions, as the step 4 tables have been, it does not (+0.03, interval crossing 0), and neither moves the pool (R@20, R@50 ≈ 0; ADR 0038 judges pool changes there first). It is held back because its gain is mostly the English questions (which task 4.9 and step 6a's Korean rewrites target), and because it drops the notes-table answers the test set has (num-007, cmp-005), which goes against ADR 0037's plan to keep notes tables findable until facts replace them. The owner can adopt it instead; the narrower variant (number-heavy notes tables only) was not tested.
3. The code stays: `labels` as a text variant, the same-text vector copy, `skip_notes_tables`, `--variant` on the embed job and the eval, and `evals.compare --language`, so either can be measured again (after the reranker, after 4.9's rewrites, or on the held-out set) without new code.

## Consequences
- Open for the owner: which pool S1 is read on. The eval README (ADR 0024) says the whole development set; step 4's tables used the Korean questions because the English ones are paraphrases of Korean ones (counting both double-weights those pairs). Writing that rule down settles decision 2's tension; this ADR does not change the README.
- The English gap stays: notes tables crowd English questions' answers out of vector search. If English still lags after 4.9's rewrites, `no-notes` (or a notes-table weight in fusion) is the next thing to measure.
- 151,413 `labels` vectors stay stored locally (296 MB of vectors, the same as `full`; no HNSW index; the table is 1,446 MB with both variants, the `full` index 390 MB) until the owner decides, which should come before checkpoint 4's hosted-plan size check. With the table doubled, row 2ps on the default HNSW scan has unchanged ranks and still meets S5 (per search median 22 ms, p95 35 ms). Deleting them is one statement (`delete from public.chunk_embeddings where model_id = 1 and variant = 'labels'`); re-embedding takes ~4 h.
- XBRL notes facts (ADR 0037) remain the plan for notes figures.

## Alternatives considered
- **Adopt `no-notes` now** on the 97-question reading: a clear English gain and a small Korean one, at the cost of the notes answers the test set has and an untested cost on notes questions it lacks.
- **More table variants** (labels with totals rows, figures with units): not tried. `labels` lost on what it dropped, which argues against trimming further, and step 5's reranker reorders the same pool.
