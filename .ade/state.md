# State

Current status only (≤ 25 lines). Replace lines when a step ends; don't append. Scores: `evals/results/README.md`; decisions: `docs/DECISIONS.md`; history: git and `tasks/done.md`.

- **Phase:** Build
- **v1:** build step 6a (plain pipeline) done, merged to `main` 2026-12-02 (owner approved, with ADR 0058). Scores in `evals/results/README.md`: outcome 0.71, A4 0.111 and A5 0.66 still missed.
- **Step:** build step 6b on branch `lean/agent`. The staged agent's tasks 6b.0–6b.13 are done (ADR 0059–0077; checkpoints 6b-A and 6b-B passed). The lean agent L.1–L.6f is done; L.6 compared it with the staged agent (`evals/results/README.md`) and L.6c measured it again after the fixes: no clear difference on figures or outcome. L.6d then fixed most cut sentences, L.6e the Korean replies to English questions and L.6f average pay (live checks only; the 64 not run again). **Plan rewritten 2026-12-07 (owner):** two pipelines on one foundation, v1 = 6a pipeline, v2 = the lean agent, compared on our evals and Ragas with no winner; reports v2 only (`tasks/plan.md`); old 6b.10a–c and 6b.14–6b.18 superseded.
- **Next:** L.7 with the owner (ADR, SPEC and CLAUDE.md for v1/v2; until then they still describe the old story), L.8–L.14 and checkpoint 6b (`tasks/todo.md`). Owner: read the gold labelling calls tasks 6a.3–6a.4 found (`evals/results/README.md`). Owner: set step 6b's console limits (Anthropic $90 for the step, Voyage $30, OpenAI $3).
- **Local DB:** 486 filings, 150,844 chunks (re-chunked 6b.3), all with a BGE-M3 vector; frozen eval snapshot `evals/corpus_snapshot.json` (ADR 0030).

## Open questions
- Before step 7: Supabase Pro ($25/month); the corpus outgrows the free tier (ADR 0018).
- Step 6a: gold basis conventions differ between the development and probe sets (task 6a.3); fixing either needs the owner's OK through the change log.
- Step 7: where BGE-M3 runs (CPU server or hosted endpoint); Voyage latency from the deployed region; a privacy note for questions sent to Voyage. Whether the hosted ingest keeps snapshot filings; a rule for event-filing corrections. A higher Voyage tier under real traffic, if pacing (ADR 0061, built 6b.5) waits too long.

## Environment
- Keys in `.env` (git-ignored); local DB URL `SUPABASE_DB_URL`. Cached filings in `data/raw/` (the 14 `[첨부정정]` finals with no document re-ask DART each run).
- GitHub: private `j00h0le/ask-dart`; CI runs `scripts/check.sh full` on every push; public only on the owner's say-so.
- semgrep, gitleaks, osv-scanner, libpq (`psql`, `pg_dump`) via Homebrew (CI pins the scanners). Last local DB backup: `data/backups/local-20261204.dump` (before the report_facts migration; 20261128 restore tested). Local Supabase: `supabase start` (Docker running); data kept across stops; CLI v3.2; `supabase test db` local only.
