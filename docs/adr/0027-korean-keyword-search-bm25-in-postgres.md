# ADR 0027: Korean keyword search: Kiwi morphemes in Postgres, BM25 scored in SQL

Date: 2026-11-25 · Status: accepted (owner, task 3.1)

## Context
Keyword search is the first search layer (SPEC §10.2) and the baseline for every later layer. Korean attaches particles and endings to words, so text has to be split into morphemes before matching. The ranking also has to cope with DART's wide tables, which repeat a header dozens of times. The spike (`research/findings/korean-keyword-search.md`) compared five options on 10 Korean questions against the full corpus (175,503 chunks), searching within the question's company.

## Decision
- **Splitting:** Kiwi (`kiwipiepy`, approved as a dependency; added in task 3.2) cuts each chunk's header + content into morphemes at ingest, and cuts the question the same way at query time. It keeps nouns, proper nouns, numbers, foreign words, hanja, roots and verb/adjective stems.
- **Storage:** the morphemes live in Postgres as a `tsvector` with a GIN index (finds the candidates), plus a term-statistics table (how many chunks contain each word) refreshed after each ingest. Schema in task 3.2's migration.
- **Ranking:** BM25 (Lucene variant, k1 = 1.5, b = 0.75), computed in SQL over the candidates, in the same query as the metadata filters (company, period, basis, section).

## Alternatives
- **Postgres `ts_rank_cd` on the same morphemes (A):** no new moving parts, but it only counts repeats (no rare-vs-common weighting). A useful passage was in the top 5 for 2 of 10 questions, against 8 of 10 for BM25.
- **PGroonga (B1 bigrams, B2 with Kiwi):** available on Supabase and fast. But its score is term frequency only (1–2/10), its index is ~240 MB against 38 MB, and its score silently dropped to 0 after a bulk update.
- **BM25 in Python with `bm25s` (C):** the same quality and ~1 ms queries. But the index lives in the API server's memory (~1.2 GB with the documents in the spike), every worker holds a copy, it has to be rebuilt after each ingest, and filters move into Python.
- **ParadeDB `pg_search` (native BM25 in Postgres):** not available on Supabase, so not tried.

## Consequences
- The retrieval layer stays ours and in one SQL query (CLAUDE.md rule; SPEC §10.2).
- Ingest gains a Kiwi pass (~50 s for the whole corpus on all cores) and a statistics refresh. The API server loads Kiwi to cut questions: ~600 MB of memory, so the hosted API needs about 1 GB (step 7 budget).
- The spike's SQL took ~240 ms per query, untuned (it recounts corpus statistics on every query). Task 3.2 caches them and tunes the query.
- Built in task 3.2: `chunks.tokens` (83 MB) + generated `tsv` with a GIN index (49 MB), `token_count`; statistics in materialized views (`keyword_terms`, 69,574 terms; `keyword_corpus`), refreshed at the end of every ingest (1.9 s). Query: median 16 ms, max 44 ms on the spike's 10 questions within their company; ~260 ms with no filter at all. A basis filter keeps basis-neutral (`none`) chunks (owner, task 3.2).
- Known keyword-search misses that later layers are measured on: different words with the same meaning (운용 vs 운영대수, step 4) and a table outranked by its own footnotes (step 5).
