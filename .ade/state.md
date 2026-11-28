# State

Current status only (≤ 25 lines). Replace lines when a step ends; don't append. Scores: `evals/results/README.md`; decisions: `docs/DECISIONS.md`; history: git and `tasks/done.md`.

- **Phase:** Build
- **Step:** build step 5 (reranker) on branch `step5/reranker`; tasks 5.1, 5.2 and checkpoint 5a done: Voyage rerank-3 with a fixed instruction (ADR 0043) in `backend/search/rerank.py`, `evals.run --rerank`. Step 4 merged to `main` 2026-11-27.
- **Next:** task 5.3: ADR 0041's keep rule run once (3ps-rq vs 2ps-rq, 81 Korean questions), then the full rows.
- **Step 5 in one line:** keep the reranker only if ADR 0041's rule passes on row 3ps-rq; cutoff provisional until 6a's probe set.
- **Local DB:** 486 filings, 151,413 chunks, all with a BGE-M3 vector; frozen eval snapshot `evals/corpus_snapshot.json` (ADR 0030).

## Open questions
- Before step 7: Supabase Pro ($25/month); the corpus outgrows the free tier (ADR 0018).
- Step 6a: a monthly API spending limit.
- Step 7: where BGE-M3 runs (CPU server or hosted endpoint); Voyage latency from the deployed region; a privacy note for questions sent to Voyage. Whether the hosted ingest keeps snapshot filings; a rule for event-filing corrections.

## Environment
- Keys in `.env` (git-ignored); local DB URL `SUPABASE_DB_URL`. Cached filings in `data/raw/` (the 14 `[첨부정정]` finals with no document re-ask DART each run).
- GitHub: private `j00h0le/ask-dart`; CI runs `scripts/check.sh full` on every push; public only on the owner's say-so.
- semgrep, gitleaks, osv-scanner, libpq (`psql`, `pg_dump`) via Homebrew (CI pins the scanners). Last local DB backup: `data/backups/local-20261128.dump` (restore tested). Local Supabase: `supabase start` (Docker running); data kept across stops; CLI v3.2; `supabase test db` local only.
