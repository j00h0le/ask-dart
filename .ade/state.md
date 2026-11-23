# State

Current status only. Replace these lines when a step ends; don't append. History lives in git and `tasks/todo.md`.

- **Phase:** Build
- **Step:** Build step 2 (ingestion) on `step2/ingestion`. Tasks 2.1–2.5 done (corpus filings, parser blocks, chunker + titles, contextual headers, local Supabase schema).
- **Next:** `/build` task 2.6 (ingest command into local Supabase).

## For task 2.6

- **Decide first (owner's OK, new dependency):** how Python writes to Supabase. Options: the Supabase Python client over the REST API with the service role key, or a direct Postgres connection (e.g. psycopg; faster bulk inserts). Both fit server-only access (ADR 0016).
- **Local credentials:** `supabase status` prints the local URL, DB URL and service role key; put them in `.env` (git-ignored), never in code or logs.
- **Re-ingest = delete the filing row, insert again** (chunks cascade). `(corp_code, fiscal_year, period)` is unique, so a newer correction must replace the older filing row.
- **Integration tests:** mark them `integration` and deselect by default (pytest `addopts`); never `skip`/`skipif` (floor guard).
- **Downloads:** `data/raw/` has only Samsung's 6 filings; the other ~54 cost ~60 DART calls once.
- **Input to `chunk_report`:** `parse_report(xml)` + the `Filing` from `DartClient.corpus_filings`; chunks map 1:1 to `chunks` columns (`text` → `content`, `index` → `chunk_index`).

## Open questions

- Push: `step2/ingestion` is 6 commits ahead of `origin`; CI hasn't run since task 2.1. Push when the owner says so.
- Before step 3: a monthly API spending limit (drives model choice and how often full evals run).
- Before task 3.4: the owner's time block for hand-checking ~100 test answers.

## Environment

- DART key in `.env` (git-ignored). Cached filings: `data/raw/` (Samsung's 6 corpus filings).
- GitHub: private repo `j00h0le/ask-dart` (`origin`); CI runs `scripts/check.sh full` on every push. Make it public later (e.g. step 7 demo) only on the owner's say-so.
- semgrep, gitleaks and osv-scanner installed via Homebrew; CI pins the same versions.
- Local Supabase: `supabase start` (Docker must be running); CLI v3.2 (Homebrew; commands target the local stack by default; hosted ones need `--remote`). DB tests: `supabase test db` (local only, not in CI).
