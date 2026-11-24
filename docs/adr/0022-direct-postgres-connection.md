# ADR 0022: Python reaches the database through a direct Postgres connection (psycopg 3)

Date: 2026-11-24 · Status: accepted (owner, task 2.6)

## Context
The ingest command (task 2.6) writes each filing and its ~1,000 chunks to Supabase, and re-ingesting must replace a filing's rows: the filing row is deleted (its chunks cascade) and inserted again. Later, search (steps 3–5) runs hybrid queries and RRF, which are plain SQL. ADR 0016 keeps all database access server-side, through the service role key or a direct connection.

## Decision
Use **psycopg 3** (`psycopg[binary]`) with a direct connection string, `SUPABASE_DB_URL` in `.env` (locally, `DB_URL` from `supabase status`). `backend/ingest/store.py` replaces one filing per transaction: delete the old rows (same receipt, or the same company and period for a newer correction), insert the filing, then `COPY` the chunks. If anything fails, the transaction rolls back and the previous version stays.

Sources: [psycopg transactions](https://www.psycopg.org/psycopg3/docs/basic/transactions.html#transaction-contexts), [COPY row by row](https://www.psycopg.org/psycopg3/docs/basic/copy.html#writing-data-row-by-row).

## Alternatives
- **Supabase Python client (REST API, service role key):** no transactions across calls, so a failure between the delete and the inserts leaves a filing missing or half-loaded; bulk inserts are batched HTTP requests; search would need every query wrapped as a database function called through RPC.

## Consequences
- The hosted project (step 7) needs its connection string in the deployment's secrets; the pooler's session mode suits a long ingest run. The service role key is still not needed for ingestion.
- Search code (step 3 onwards) can use the same connection and write its SQL directly, which fits the rule that we write the retrieval layer ourselves.
- One new dependency (`psycopg`, with its bundled `libpq` binary).
