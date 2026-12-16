# State

Current status only (≤ 25 lines). Replace lines when a step ends; don't append. Scores: `evals/results/README.md`; decisions: `docs/DECISIONS.md`; history: git and `tasks/done.md`.

- **Phase:** Build
- **v1:** build step 6a (plain pipeline) done, merged to `main` 2026-12-02 (owner approved, with ADR 0058). Scores in `evals/results/README.md` (checkpoint 6b: A2 and A5 missed).
- **Step:** build step 6b (v2, serving, v1 and v2 compared with no winner; ADR 0078) and step 7's first two parts (the UI for v2, then v1, and the pipelines page) are done: checkpoints 6b, 7a and 7b approved by the owner and merged to `main` 2026-12-08. Both pipelines answer at `POST /ask` with live steps, a rate limit and a daily cost cap, and run in Docker. v2 changed after checkpoint 6b's scores (the review's fixes, L.17); its current scores are task 9.3's. Tasks: `tasks/done.md`.
- **Next:** step 9 (final scoring, write-up, portfolio; ADR 0080) on branch `step9/final-scoring`, plan approved 2026-12-09, 9.1 to 9.4 done (the three final runs and the judge check; `evals/results/README.md`); checkpoint 9-A approved by the owner 2026-12-09; 9.5 to 9.9 done (misses read; write-up in `docs/COMPARISON.md`; README and pipelines page; video and case-study page built in the portfolio repo); next is checkpoint 9 (`tasks/todo.md`), then hosting. The answer code is frozen at `196e2aa`: no change to `backend/`, migrations, `uv.lock` or the corpus until checkpoint 9. The held-out set has had its one run. The hosted version (the rest of step 7, and step 8) comes later.
- **Local DB:** 486 filings, 150,844 chunks (re-chunked 6b.3), all with a BGE-M3 vector; frozen eval snapshot `evals/corpus_snapshot.json` (ADR 0030).

## Open questions
- Hosted version: Supabase Pro ($25/month); the corpus outgrows the free tier (ADR 0018).
- Step 6a: gold basis and period labels differ between the development and probe sets (tasks 6a.3–6a.4, `evals/results/README.md`). They score query understanding only, not step 9's outcomes or figures; fixing any needs the owner's OK through the change log.
- A8's "first streamed step ≤ 2 s": the first event, or the first tool step (L.12's numbers: `tasks/done.md`)?
- Hosted version: where BGE-M3 runs (CPU server or hosted endpoint); Voyage latency from the deployed region; a privacy note for questions sent to Voyage; how long saved conversations are kept (ADR 0078); the deployed database URL must be direct or session mode (L.11); behind a proxy, uvicorn must trust it or all visitors share one rate limit (L.13). orjson advisories accepted until 2027-01-15 (CONSTRAINTS E2), to look at again before deploying. Whether the hosted ingest keeps snapshot filings; a rule for event-filing corrections. A higher Voyage tier under real traffic, if pacing (ADR 0061, built 6b.5) waits too long.

## Environment
- Keys in `.env` (git-ignored); local DB URL `SUPABASE_DB_URL`. Cached filings in `data/raw/` (the 14 `[첨부정정]` finals with no document re-ask DART each run).
- GitHub: private `j00h0le/ask-dart`; CI runs `scripts/check.sh full` on every push; public only on the owner's say-so.
- semgrep, gitleaks, osv-scanner, libpq (`psql`, `pg_dump`) via Homebrew (CI pins the scanners). Last local DB backup: `data/backups/local-20261204.dump` (before the report_facts migration; 20261128 restore tested). Local Supabase: `supabase start` (Docker running); data kept across stops; CLI v3.2; `supabase test db` local only.
