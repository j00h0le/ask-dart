# ADR 0016: Filings and chunks schema, server-only access

Date: 2026-11-23 · Status: accepted (owner, task 2.5) · Embedding storage amended by ADR 0028 (model recorded per vector; may be its own table, not a column)

## Context
Ingestion (task 2.6) needs somewhere to store each report and its chunks, and search (steps 3–5) needs to filter by company, year and period before ranking. The chunker already gives every chunk its metadata (corp_code, fiscal year, period, section path, pages, statement basis, unit, contextual header). Two things aren't chosen yet: the embedding model (step 4) and how Korean keyword search works (task 3.1).

On access: the plan said "RLS on with a read-only policy for the public role". But the browser only talks to our FastAPI backend, which reads the database server-side, so no browser code needs to reach Supabase directly. The local stack also grants every new `public` table full access for the `anon` and `authenticated` roles by default, so we have to remove that access explicitly ([Supabase: securing your API](https://supabase.com/docs/guides/api/securing-your-api)).

## Decision
Migration `20261123091714_filings_and_chunks.sql`:
- **`filings`**: one row per report, keyed by DART's `rcept_no`. Report type and period are limited to the known values, and `(corp_code, fiscal_year, period)` is unique: one report per company and period, since a corrected report replaces the original.
- **`chunks`**: one row per chunk. It references its filing with `on delete cascade`, so re-ingesting a filing means deleting it and inserting it again, with nothing left over. `(rcept_no, chunk_index)` is unique. The filter columns (`corp_code`, `fiscal_year`, `period`) are copied from the filing so search filters without a join; an index on them serves the metadata filter. `header` and `content` are separate columns: search reads both, citations show only `content`. Statement basis, kind and page order have check constraints.
- **Search columns come later**: the embedding column after step 4's model choice, the keyword index after task 3.1. Each gets its own migration.
- **Server only** (owner's choice): RLS is on with no policies, all grants are revoked from `anon` and `authenticated`, and `service_role` gets select/insert/update/delete. Nothing is reachable through the public Data API.

pgTAP tests in `supabase/tests/` check the structure, the access rules and the constraints (`supabase test db`). Making a test grant public read access fails them.

## Alternatives
- **Public read-only policy** (the original plan): harmless, since filings are public data. But it opens an API surface nobody uses, and every new table would need the same policy to stay consistent.
- **Filter columns only on `filings`, joined at search time**: no duplicated columns, but every search pays a join. A filing's chunks never change apart from it, so the copies can't drift.
- **One table with the filing fields on every chunk**: simpler to load, but the report name and filing date would repeat thousands of times, and nothing would enforce one report per period.

## Consequences
- The ingest command (task 2.6) writes with the service role key or a direct database connection; it never needs the public key.
- If a future feature reads Supabase from the browser (e.g. realtime updates), it needs its own policy and grant, added in a migration with a test.
- The advisors report two info-level notes, both expected: RLS with no policy (by design), and the filter index is unused (the tables are empty).
- The pgTAP tests need the local stack, so CI doesn't run them yet; they run locally before any migration is committed.
