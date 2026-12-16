# State

Current status only (≤ 25 lines). Replace lines when a step ends; don't append. Scores: `evals/results/README.md`; decisions: `docs/DECISIONS.md`; history: git and `tasks/done.md`.

- **Phase:** Build
- **v1:** build step 6a (plain pipeline) done, merged to `main` 2026-12-02 (owner approved, with ADR 0058). Scores in `evals/results/README.md` (checkpoint 6b: A2 and A5 missed).
- **Step:** build steps 1–9 are done on the local stack. Step 9 (final scoring, the v1–v2 write-up in `docs/COMPARISON.md`, README, pipelines page; ADR 0080) merged to `main` 2026-12-16 after checkpoint 9; its scores are task 9.3's (`evals/results/README.md`). The video and case-study page live in the portfolio repo. Both pipelines answer at `POST /ask` with live steps, a rate limit and a daily cost cap, and run in Docker. Tasks: `tasks/done.md`.
- **Hosted (2026-12-16, ADR 0081):** public at `askdart.jooholee.dev` (Vercel project `ask-dart`, team KORAL; Neon database `ask-dart-db`; settings and commands in `docs/COMMANDS.md`). Built lean in one session without a written plan, merged to `main` the same day (owner). Deploy: `vercel deploy --prod --scope koral5` (about 12 minutes). Lock it: `vercel project protection enable ask-dart --vercel-authentication --deployment-type all --scope koral5`.
- **Next:** the owner's edits to the portfolio (its own repo, live at `jooholee.dev`). Later: the targets on the deployed setup (S5, A8; only single runs so far), scheduled ingest, step 8, 9.11 (`tasks/todo.md`). The held-out set has had its one run.
- **Local DB:** 486 filings, 150,844 chunks (re-chunked 6b.3), all with a BGE-M3 vector; frozen eval snapshot `evals/corpus_snapshot.json` (ADR 0030).

## Open questions
- Step 6a: gold basis and period labels differ between the development and probe sets (tasks 6a.3–6a.4, `evals/results/README.md`). They score query understanding only, not step 9's outcomes or figures; fixing any needs the owner's OK through the change log.
- A8's "first streamed step ≤ 2 s": the first event, or the first tool step (L.12's numbers: `tasks/done.md`)?
- Hosted version: Voyage latency from the deployed region; orjson advisories accepted until 2027-03-15 (CONSTRAINTS E2). Whether the hosted ingest keeps snapshot filings; a rule for event-filing corrections. A higher Voyage tier under real traffic, if pacing (ADR 0061, built 6b.5) waits too long.

## Environment
- Keys in `.env` (git-ignored); local DB URL `SUPABASE_DB_URL`. Cached filings in `data/raw/` (the 14 `[첨부정정]` finals with no document re-ask DART each run).
- GitHub: public `j00h0le/ask-dart` (owner, 2026-12-16; history rewritten to hide the owner's address, the original kept private as `ask-dart-original`; never push the old local `step*`, `lean/agent` or `claude/*` branches). CI runs `scripts/check.sh full` on every push.
- semgrep, gitleaks, osv-scanner, libpq (`psql`, `pg_dump`) via Homebrew (CI pins the scanners). Last local DB backup: `data/backups/local-20261204.dump` (before the report_facts migration; 20261128 restore tested). Local Supabase: `supabase start` (Docker running); data kept across stops; CLI v3.2; `supabase test db` local only.
