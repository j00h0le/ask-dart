# ADR 0039: Filtered vector search: HNSW query by default, the planner picks the scan, exact fallback when short

Date: 2026-11-26 · Status: accepted (owner, 2026-11-27, checkpoint 4b) · Task 4.7 · Settles ADR 0035's filtered-scan option and SPEC §15's "vector search with filters" risk · Evidence: `research/spikes/filtered_scan.py` and `filtered_scan_results.json`, `evals/results/README.md` (layer 2)

## Context
- An approximate (HNSW) index finds nearest neighbours first and applies filters after, so a strict filter can leave fewer than k rows. Our searches are mostly strict: the eval's row `ps` (and step 6's planned sub-questions) filter by company + period, a slice of 5–5,000 chunks out of 151,413.
- Task 4.4 built two scans: `exact` (compares every chunk in the slice; can't use the index) and `hnsw` (written so the model's partial HNSW index can serve it, with pgvector 0.8's iterative scan, `relaxed_order`). S5: hybrid search median ≤ 150 ms, p95 ≤ 400 ms.
- Measured on the full corpus, k = 100 (hybrid's depth per layer), each development question searched in four shapes, median of 3 runs after a warm-up, database time only:

| Shape | Searches | Slice (median chunks) | Exact median / p95 ms | HNSW median / p95 ms | HNSW top 50 vs exact (mean, worst) | Plan for the HNSW query |
|---|---|---|---|---|---|---|
| Company + period (row `ps`) | 150 | 833 (min 5) | 5.0 / 7.4 | 5.0 / 7.1 | 1.00, 1.00 | slice by its own indexes, every chunk compared |
| One company | 97 | 4,775 | 18.4 / 22.8 | 19.8 / 23.9 | 1.00, 1.00 | sequential scan, every chunk compared |
| One fiscal year | 97 | 30,061 | 79.6 / 108.4 | 8.0 / 9.5 | 0.988, 0.88 | HNSW index, iterative |
| Whole corpus | 97 | 151,413 | 142.9 / 147.2 (max 1.9 s in a first run) | 7.9 / 9.0 | 0.995, 0.90 | HNSW index, iterative |

- No search in any shape returned fewer than k rows (or fewer than the slice, when smaller). The spike runs the HNSW scan without the fallback below (checkpoint 4b review), so this is measured, not masked. Table: rerun 2026-11-27 with the settings in one statement; p95 inclusive, as in `evals.run`.
- `ef_search` (candidates per HNSW pass) matters on wide slices. On the whole corpus: 100 kept 0.93 of the exact top 50 (worst search 0.18: real misses, not distance ties); 200 kept 0.96 (worst 0.50); 400 kept 0.99 (0.60); 1000, pgvector's maximum, kept 0.995 (0.90) for about 3 ms more.

## Decision
1. **`hnsw` is the default scan** for vector and hybrid search, with `ef_search` = 1000, `iterative_scan` = `relaxed_order`, `max_scan_tuples` = 20,000 (pgvector's default, kept explicit).
2. **The threshold is the planner's.** Postgres's cost model already switches between the two plans: on a company or company-period slice it ignores the index and compares the whole slice (exact results); on a year or the whole corpus it reads the index. In the measurements it switched between ~5,000 chunks (one company) and ~30,000 (one year). No slice count is run per search.
3. **Exact fallback:** if the HNSW scan returns fewer than k rows, the search is redone with the exact scan. A misestimated plan can then cost time but never rows, so "a slice with k chunks returns k" holds by construction (unit-tested; the small-slice integration test runs both scans). On a slice with fewer than k chunks it also fires, rerunning a cheap exact scan that returns the same rows (~1–3 ms locally); kept, since telling a full compare from a short index scan isn't cheap. The three HNSW settings go in one statement (four round trips per search instead of six; checkpoint 4b review), which matters on the hosted database.
4. `exact` stays as the reference scan (`evals.run --scan exact`, saved as `*_exact_*`).

## Consequences
- Row 2ps and 2ps-v reran on the new default with every question's ranks unchanged (the eval's searches are all narrow, so the planner compares whole slices either way). S5 on row 2ps, per search, database only: hybrid median 24 ms, p95 42 ms (the slowest, 661 ms, is the run's first search on cold caches; the next is 61 ms); vector alone median 7 ms, p95 12 ms. Question embedding (BGE-M3, M5 CPU): median 20 ms, outside S5.
- Wide searches (step 6's `search_filings` without a company, or across all years) get ~8 ms instead of 80–143 ms (up to 2 s), at ~1% of the exact top 50 swapped for near neighbours. Step 5's reranker reorders that pool anyway.
- The setting must be rechecked if the corpus grows a lot or the hosted database (step 7) plans differently: rerun `research/spikes/filtered_scan.py` there.

## Alternatives considered
- **Exact everywhere:** simplest and always exact, but the whole-corpus search nearly uses up S5's median by itself (143 ms for the vector half alone, with a 1.9 s worst case).
- **An explicit slice-size threshold** (count the slice, then pick a scan): one more query per search and a number to maintain, to make the same choice the planner already makes.
- **Lower `ef_search`** (100–400): 1–4 ms faster, measurably worse on wide slices.
