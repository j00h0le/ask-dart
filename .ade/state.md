# State

Current status only. Replace these lines when a step ends; don't append. History lives in git and `tasks/todo.md`.

- **Phase:** Build
- **Step:** Build step 2 (ingestion) on `step2/ingestion`. Tasks 2.1–2.7 done; 2.7 = `financials` table (ADR 0023), loaded by the ingest command with each filing. Local DB: 60 filings, 70,449 chunks, 15,293 financial lines.
- **Next:** `/build` task 2.8 (20 mid-caps): propose the list against ADR 0018's criteria; the owner approves it before anything is fetched.
- **Corpus is growing (ADR 0018–0021):** task 2.8 adds 20 mid-caps (owner approves the list), task 2.9 adds 주요사항보고서 (owner approves its migration). Both land before the corpus snapshot (task 3.3). The ingest command takes any company list and loads chunks + financials; 2.9 extends it to event filings.

## From tasks 2.6–2.7 (`research/findings/corpus-stats.md`)

- **Oversized chunks:** 754 table chunks (1.1%) over 3,000 chars, up to 22,680 (one row = prose in a cell). Needs a split rule before embeddings (step 4); not yet a task.
- **For `get_financials` (step 6):** match accounts by `account_id` (names drift between years), look in `CIS` when there's no `IS`, banks need their own accounts; Q4 alone = FY `ytd_amount` − Q3's.
- **Pages:** `PGBRK` breaks are per page only in Samsung's filings, so other filings' "page" numbers are coarse. Owner's call on the citation format (ADR 0007).

## Open questions

- `step2/ingestion` pushed through task 2.7.
- Before step 7: budget Supabase Pro ($25/month) for the hosted database; the corpus outgrows the free tier (ADR 0018).
- Before step 3: a monthly API spending limit (drives model choice and how often full evals run).
- Before task 3.4: the owner's time block for hand-checking ~110 test answers.

## Environment

- DART key in `.env` (git-ignored). Cached filings: `data/raw/` (all 60 regular filings of the first 10 companies + 1 event filing). Local DB URL in `.env` as `SUPABASE_DB_URL`.
- GitHub: private repo `j00h0le/ask-dart` (`origin`); CI runs `scripts/check.sh full` on every push. Make it public later (e.g. step 7 demo) only on the owner's say-so.
- semgrep, gitleaks and osv-scanner installed via Homebrew; CI pins the same versions.
- Local Supabase: running (data kept across `supabase stop`); `supabase start` (Docker must be running); CLI v3.2 (Homebrew; commands target the local stack by default; hosted ones need `--remote`). DB tests: `supabase test db` (local only, not in CI).
