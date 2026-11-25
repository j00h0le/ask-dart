# ADR 0033: Numeric targets: search targets set now, answer targets drafted for step 6

Date: 2026-11-25 · Status: accepted (owner, checkpoint 3); **search targets restated by ADR 0034** (per-sub-question rows, reranker over the top 50; S4 and A7 made descriptive) · Resolves half of SPEC §15 item 1

## Context
SPEC §2 deferred numeric targets until there were real scores: search targets after the step 3 baseline, answer targets after the step 6 first full run. The step 3 baseline is now in (`evals/results/README.md`, 81 Korean development questions with sources):

| Keyword search | R@10 | R@20 | R@50 | R@100 |
|---|---|---|---|---|
| Company filter only (row 1) | 0.16 | 0.23 | 0.36 | 0.44 |
| Company + period filters (row 1p) | 0.28 | 0.41 | 0.57 | 0.66 |

R@50 and R@100 were measured once for this decision (same code and snapshot as rows 1 and 1p, not saved as a result file). Other facts the targets lean on:
- With period filters, two thirds of the expected passages are already in keyword search's top 100, just ranked too low. That is the reranker's room, and what vector search adds on top is new candidates.
- Most misses are wording (everyday words vs. report terms); English duplicates score 0.03 at R@10.
- With 81 questions, a single run's 95% interval is about ±0.09. Per-type groups have 3–17 questions, so per-type numbers are description, not proof (ADR 0024).
- Scoring counts only the one quoted location per fact, so absolute recall reads low (failures section of the results notes).

## Decision
**Search targets (set now; checked at the step 4 and step 5 checkpoints).** Measured on the period-filtered rows, which is what step 6's agent will search with; company-only rows are still reported.
- **S1. Keep a layer only if it helps:** recall@10 on the period-filtered row improves in the paired comparison against the previous layer, with the 95% interval's lower bound above 0.
- **S2. Step 4 (vector + RRF):** R@20 ≥ 0.60 and R@50 ≥ 0.75.
- **S3. Step 5 (reranker):** R@10 ≥ 0.60.
- **S4. English:** from step 4, R@10 on the 15 English duplicates within 0.15 of the same questions in Korean.
- **S5. Search speed:** hybrid search in the database median ≤ 150 ms, p95 ≤ 400 ms; the reranker step p95 ≤ 1.5 s.

No per-type targets. Recent-quarter and event recall (both 0 at R@10 for row 1) go on a watch list in the results notes.

**Answer targets (drafts; confirmed or moved after the step 6 first full run).** Development set:
- A1. Citations point to stored passages: 100% (SPEC §2 item 1).
- A2. Claims supported by the passage they cite (AI judge): ≥ 95%.
- A3. Refusal rate on unanswerable questions: ≥ 90%.
- A4. False-refusal rate on answerable questions: ≤ 10%.
- A5. Number answers matching DART figures after unit normalisation: ≥ 80%.
- A6. Query understanding, resolved correctly: company ≥ 95%, period ≥ 90%, basis ≥ 90%.
- A7. Held-out set within 0.10 of the development set on A2–A5.
- A8. Simple route: first streamed step ≤ 2 s; full answer p50 ≤ 8 s, p95 ≤ 15 s. Complex route reported, no target yet.
- A9. Cost per question: set once the monthly API spending limit is decided (open question in `.ade/state.md`).

## Alternatives
- **Set every target after step 6.** Rejected: steps 4 and 5 would have no bar, and "the layer helped a little" would be enough to keep any layer.
- **Targets on the company-only rows.** Rejected: the agent searches with periods resolved, so those rows understate what it will see, and a layer could look good there for gains the period filter gives anyway.
- **Per-type floors (e.g. recent quarter ≥ 0.3).** Rejected: 7–8 questions per type give intervals too wide to pass or fail on.
- **Higher recall targets (R@10 ≥ 0.8).** Rejected for now: one quote per fact undercounts, so 0.8 would partly measure the scoring method. Revisit if step 5 clears 0.60 easily.

## Consequences
- The step 4 and step 5 checkpoints check S1–S5 and record pass or miss in `evals/results/README.md`. A miss is reported as a miss, with the reason; a target is lowered only with the owner's OK and an amendment here.
- S1 can drop a layer (or a setting, such as the RRF weights) even when it is planned.
- The A targets become the step 6 checkpoint's bar once confirmed; until then they are drafts in SPEC §2.
- A9 waits on the spending limit, which also drives model choice (SPEC §15 item 2).
