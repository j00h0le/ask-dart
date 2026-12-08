# State

Current status only (≤ 25 lines). Replace lines when a step ends; don't append. Scores: `evals/results/README.md`; decisions: `docs/DECISIONS.md`; history: git and `tasks/done.md`.

- **Phase:** Build
- **v1:** build step 6a (plain pipeline) done, merged to `main` 2026-12-02 (owner approved, with ADR 0058). Scores in `evals/results/README.md` (checkpoint 6b: A2 and A5 missed).
- **Step:** build step 6b (v2, serving, v1 and v2 compared with no winner; ADR 0078) and step 7's first part (v2's UI, checkpoint 7a) are done: checkpoint 6b approved by the owner and merged to `main` 2026-12-08. Both pipelines answer at `POST /ask` with live steps, a rate limit and a daily cost cap, and run in Docker. The review's fixes came after the checkpoint's scores; the evals were not run again. Tasks: `tasks/done.md`.
- **Next:** `tasks/todo.md`, on branch `step7/v2-labels-check` (from `main`; L.17, v2's labels and number check, and L.19, both pipelines on the research set, are done; results in `evals/results/README.md`; so are U.9 to U.11, v1's space in the UI, its searches in the debug panel and the pipelines page): checkpoint 7b (browser tests and `/review` done; the owner's approval is next). Deployment is planned after that. v1 and v2 are separate in the UI, never switched mid-conversation. Owner: read the gold labelling calls tasks 6a.3–6a.4 found (`evals/results/README.md`).
- **Local DB:** 486 filings, 150,844 chunks (re-chunked 6b.3), all with a BGE-M3 vector; frozen eval snapshot `evals/corpus_snapshot.json` (ADR 0030).

## Open questions
- Before step 7: Supabase Pro ($25/month); the corpus outgrows the free tier (ADR 0018).
- Step 6a: gold basis conventions differ between the development and probe sets (task 6a.3); fixing either needs the owner's OK through the change log.
- A8's "first streamed step ≤ 2 s": the first event, or the first tool step (L.12's numbers: `tasks/done.md`)?
- Step 7: where BGE-M3 runs (CPU server or hosted endpoint); Voyage latency from the deployed region; a privacy note for questions sent to Voyage; how long saved conversations are kept (ADR 0078); the deployed database URL must be direct or session mode (L.11); behind a proxy, uvicorn must trust it or all visitors share one rate limit (L.13). Whether the hosted ingest keeps snapshot filings; a rule for event-filing corrections. A higher Voyage tier under real traffic, if pacing (ADR 0061, built 6b.5) waits too long.

## Environment
- Keys in `.env` (git-ignored); local DB URL `SUPABASE_DB_URL`. Cached filings in `data/raw/` (the 14 `[첨부정정]` finals with no document re-ask DART each run).
- GitHub: private `j00h0le/ask-dart`; CI runs `scripts/check.sh full` on every push; public only on the owner's say-so.
- semgrep, gitleaks, osv-scanner, libpq (`psql`, `pg_dump`) via Homebrew (CI pins the scanners). Last local DB backup: `data/backups/local-20261204.dump` (before the report_facts migration; 20261128 restore tested). Local Supabase: `supabase start` (Docker running); data kept across stops; CLI v3.2; `supabase test db` local only.
