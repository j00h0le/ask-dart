# ADR 0030: The eval snapshot stays queryable: ingest never prunes it, eval searches are limited to it

Date: 2026-11-25 · Status: accepted (owner, task 3.3) · Amended 2026-11-25 (period-filtered row, below) · Builds on ADR 0015 (frozen snapshot), ADR 0013 and 0019 (rolling rule), ADR 0024 (quote containment)

## Context
Evals run on a frozen corpus snapshot (`evals/corpus_snapshot.json`: 486 filings, as of 2026-11-25). Since checkpoint 2 an ingest deletes a company's filings that left the corpus; the first such deletion comes after the FY2026 사업보고서 (March 2027). The local database would then lose snapshot filings, and recall against the locked test set would drop for reasons that have nothing to do with search.

## Decision
- **Ingest never prunes a snapshot filing.** `python -m backend.ingest` reads the snapshot's receipt numbers and keeps them along with the current corpus.
- **Every eval search is limited to the snapshot's filings** (a new optional `rcept_nos` search filter), plus the question's expected companies, so newer filings never enter a run.
- **A run stops** if any snapshot filing is missing from the database.
- **Each result records the corpus size**: chunks in the snapshot and chunks counted by the BM25 statistics, which cover everything stored.
- **A quote counts only in the source's own filing.** About 22% of regular chunks repeat word for word across a company's filings; a match in last year's report is a different citation, so it isn't a hit. A quote cut by a chunk boundary counts when both neighbouring chunks are retrieved.

## Alternatives
- **A separate eval database** restored from a dump: fully frozen, statistics included, but adds dump/restore tooling and a second database to keep migrated.
- **An `in_snapshot` flag on `filings`:** clean for the live app, but a schema change (migration + pgTAP test) for what a file already holds.

## Consequences
- Keyword word statistics are counted over the whole store, so a later ingest can shift keyword scores slightly on the same snapshot; the recorded corpus size shows when that happened.
- The step 7 hosted database ingests the live corpus: whether it should keep snapshot filings too is decided then (the protection is on for every ingest today).
- A new snapshot needs the owner's OK and `--replace`; it starts a new results series.

## Amendment (2026-11-25, owner): a period-filtered row
Each search layer is also run with `evals.run --periods`: search limited to the question's expected periods (regular reports, by fiscal year and period) or, for an event question, to its filing dates. That is what step 6's query understanding will supply. It is reported as its own row beside the company-only row, so a layer's gain is not mixed up with the filter's. A question with both a period and a date range (2 development questions) keeps the company filter only, because one search can't ask for "this report or that event". Measured on the keyword layer: recall@10 0.16 → 0.27, paired +0.098 [+0.046, +0.155], 13 better, 0 worse. Reason: about a third of the keyword misses were the right passage's wording in the wrong year's report, and the layer table should show that apart from wording gains.
