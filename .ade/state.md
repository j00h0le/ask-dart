# State

Current status only (≤ 25 lines). Replace lines when a step ends; don't append. Scores: `evals/results/README.md`; decisions: `docs/DECISIONS.md`; history: git and `tasks/done.md`.

- **Phase:** Build
- **Step:** build step 6a (plain pipeline) on branch `step6a/pipeline`; tasks 6a.0–6a.16 planned in `tasks/todo.md`; tasks 6a.0 (ADR 0044, 0045), 6a.1 (model-call layer `backend/llm/`, ADR 0046) and 6a.2 (resolvers `backend/agent/resolve.py`) done. Step 5 merged to `main` 2026-11-28.
- **Next:** checkpoint 6a-A (owner's approval of 6a.0–6a.2), then 6a.3 (understand); 6a.2a (probe set) alongside. Owner: set spending caps in the consoles (Anthropic $25, OpenAI $3, Voyage $2 a month).
- **Local DB:** 486 filings, 151,413 chunks, all with a BGE-M3 vector; frozen eval snapshot `evals/corpus_snapshot.json` (ADR 0030).

## Open questions
- Before step 7: Supabase Pro ($25/month); the corpus outgrows the free tier (ADR 0018).
- Step 6a: the probe set sets the final cutoff: one value or per language (English scores sit lower, task 5.4). Voyage rate limits: back to back, up to 10% of first tries failed (task 5.3); the request path (2 s, no retry) needs pacing, a higher tier or one retry.
- Step 7: where BGE-M3 runs (CPU server or hosted endpoint); Voyage latency from the deployed region; a privacy note for questions sent to Voyage. Whether the hosted ingest keeps snapshot filings; a rule for event-filing corrections.

## Environment
- Keys in `.env` (git-ignored); local DB URL `SUPABASE_DB_URL`. Cached filings in `data/raw/` (the 14 `[첨부정정]` finals with no document re-ask DART each run).
- GitHub: private `j00h0le/ask-dart`; CI runs `scripts/check.sh full` on every push; public only on the owner's say-so.
- semgrep, gitleaks, osv-scanner, libpq (`psql`, `pg_dump`) via Homebrew (CI pins the scanners). Last local DB backup: `data/backups/local-20261128.dump` (restore tested). Local Supabase: `supabase start` (Docker running); data kept across stops; CLI v3.2; `supabase test db` local only.
