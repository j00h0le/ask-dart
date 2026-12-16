# ADR 0018: Widen the corpus to 30 companies (10 large + 20 mid-caps)

Date: 2026-11-23 · Status: accepted (owner); hosted database amended by 0081 · Amends ADR 0012 (company list)

## Context
ADR 0012 chose 10 large KOSPI companies. A project review found that with so few companies the metadata filter does most of the work: most questions become "find the section in one report", which a simple pipeline answers as well as the agent. That risks a weak ablation story for an agentic project (SPEC §2, criterion 5). The demo would also refuse every company outside the 10, and 10 large companies show little variety in report layouts.

Cost, estimated 2026-11-23 from Samsung's FY2025 사업보고서 (1,216 chunks, ~1.0M characters) and 2026 3분기보고서 (741 chunks), assuming a mid-cap report is about half Samsung's size:

| | 10 companies | 30 companies |
|---|---|---|
| Regular-report filings | ~60 | ~180 |
| Chunks | ~50k | ~110k |
| DART calls (one-off, cached) | ~150 | ~550 (limit: 20,000/day) |
| Stored size with search indexes | ~0.4–0.6 GB | ~0.9–1.3 GB |

Embedding is free with a local model, or a few dollars by API. Cost per question doesn't change, because search filters to the company and period first.

## Decision
- **Add 20 mid-cap companies** to `backend/ingest/corpus.py`, for 30 in total, with the same per-company scope (3 latest 사업보고서 + later 분기·반기보고서, ADR 0013).
- **Selection criteria:** listed on KOSPI or KOSDAQ; a December fiscal year-end (ADR 0013's period check rejects others); at least three final 사업보고서 (FY2023–FY2025) on DART; a mix of industries, including some peers of the existing 10 (so in-industry comparisons span sizes) and some industries the 10 don't cover. Prefer companies with recent event filings (ADR 0019), so cross-document questions exist.
- **The list itself** is proposed with these criteria checked against DART, approved by the owner, and recorded in `corpus.py` and the task's done note (task 2.8).
- **Before the corpus snapshot** (task 3.3): the expansion has to land first, because the snapshot fixes the eval corpus.

## Alternatives
- **Keep 10:** cheapest, but leaves the problems above.
- **All listed companies:** the most realistic, but ~2,500 companies' reports is far more storage and ingestion than a portfolio project needs, and the eval wouldn't test anything new.
- **10 more large caps:** easier layouts, but doesn't add size variety or the mid-cap use cases (deal screening, credit).

## Consequences
- The hosted database won't fit Supabase's free tier (500 MB database size; free projects also pause after a week of inactivity, per supabase.com/pricing on 2026-11-23). Plan on Supabase Pro ($25/month, 8 GB included) for the step 7 deployment, and keep vectors small in step 4 (half-precision `halfvec`, an embedding no wider than needed).
- More report layouts means more parser edge cases; task 2.6's per-filing stats and the checkpoint 2 spot-check cover the new companies too.
- The test set spreads its questions over 30 companies instead of 10.
