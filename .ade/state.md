# State

Current status only (≤ 25 lines). Replace lines when a step ends; don't append. Scores: `evals/results/README.md`; decisions: `docs/DECISIONS.md`; history: git and `tasks/done.md`.

- **Phase:** Build
- **v1:** build step 6a (plain pipeline) done, merged to `main` 2026-12-02 (owner approved, with ADR 0058). Scores in `evals/results/README.md` (checkpoint 6b: A2 and A5 missed).
- **Step:** build step 6b on branch `lean/agent`. Two pipelines on one foundation, compared with no winner (ADR 0078): v1 = the 6a pipeline, v2 = the lean agent. v2 is built and measured on figure questions (L.1–L.6f; L.6d–L.6f checked live only, the 64 not run again). L.7 rewrote the docs for v1 and v2. L.9 added v2's reports (`--report`), scored on their own set in L.10; L.10a fixed the two problems that run found. L.11 keeps v2's conversations in Postgres (`--thread`), L.15 v1's, apart from v2's. L.12 serves v2 at `POST /ask` with live steps, L.16 v1 (`pipeline: "v1"`); L.13 gave it a rate limit, a daily cost cap and JSON logs; L.14 runs it in Docker. The staged agent (6b.0–6b.13) is kept as a record.
- **Next:** the rest of v1 (plan OK'd by the owner 2026-12-08; top of `tasks/todo.md`: L.15, L.16, checkpoint 6b, U.9–U.11, checkpoint 7b). L.8, L.15 and L.16 are done. Checkpoint 6b is open: both full runs are in and written up (`evals/results/README.md`); v2's Ragas rescore is in. Left: `/review`, the owner's approval and the merge. The research set (L.18, ADR 0079) is locked (owner, 2026-12-08); no pipeline has run on it, and it runs after L.17 (L.19). Deployment comes after. v2's UI (step 7, first part: U.1–U.8, `tasks/todo.md`; plan OK'd by the owner) is on `step7/v2-ui`, branched from `lean/agent`; U.1–U.8 are done; checkpoint 7a passed 2026-12-08. Owner, 2026-12-07: a quick v2 check replaced the checkpoint for now (passed: `tasks/todo.md`); checkpoint 6b with the v1–v2 comparison comes next. `lean/agent` and `step7/v2-ui` are not merged. v1 and v2 are separate in the UI, never switched mid-conversation. Owner: read the gold labelling calls tasks 6a.3–6a.4 found (`evals/results/README.md`). Owner: set step 6b's console limits (Anthropic $90 for the step, Voyage $30, OpenAI $3).
- **Local DB:** 486 filings, 150,844 chunks (re-chunked 6b.3), all with a BGE-M3 vector; frozen eval snapshot `evals/corpus_snapshot.json` (ADR 0030).

## Open questions
- Before step 7: Supabase Pro ($25/month); the corpus outgrows the free tier (ADR 0018).
- Step 6a: gold basis conventions differ between the development and probe sets (task 6a.3); fixing either needs the owner's OK through the change log.
- A8's "first streamed step ≤ 2 s": the first event, or the first tool step (L.12's numbers: `tasks/todo.md`)?
- Step 7: where BGE-M3 runs (CPU server or hosted endpoint); Voyage latency from the deployed region; a privacy note for questions sent to Voyage; how long saved conversations are kept (ADR 0078); the deployed database URL must be direct or session mode (L.11); behind a proxy, uvicorn must trust it or all visitors share one rate limit (L.13). Whether the hosted ingest keeps snapshot filings; a rule for event-filing corrections. A higher Voyage tier under real traffic, if pacing (ADR 0061, built 6b.5) waits too long.

## Environment
- Keys in `.env` (git-ignored); local DB URL `SUPABASE_DB_URL`. Cached filings in `data/raw/` (the 14 `[첨부정정]` finals with no document re-ask DART each run).
- GitHub: private `j00h0le/ask-dart`; CI runs `scripts/check.sh full` on every push; public only on the owner's say-so.
- semgrep, gitleaks, osv-scanner, libpq (`psql`, `pg_dump`) via Homebrew (CI pins the scanners). Last local DB backup: `data/backups/local-20261204.dump` (before the report_facts migration; 20261128 restore tested). Local Supabase: `supabase start` (Docker running); data kept across stops; CLI v3.2; `supabase test db` local only.
