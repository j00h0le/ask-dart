# State

Current status only (≤ 25 lines). Replace lines when a step ends; don't append. Scores: `evals/results/README.md`; decisions: `docs/DECISIONS.md`; history: git and `tasks/done.md`.

- **Phase:** Build
- **Step:** build step 6a (plain pipeline) done, merged to `main` 2026-12-02 (owner approved, with ADR 0058). Scores in `evals/results/README.md`: outcome 0.71, A4 0.111 and A5 0.66 still missed, for 6b to beat (A10).
- **Next:** build step 6b (the agent) on branch `step6b/agent` (tasks 6b.0–6b.18 in `tasks/todo.md`, plan approved 2026-12-02). 6b.0 done (chunker rules, ADR 0059). 6b.1 done (ADR 0060, accepted: A10 and keep rules). 6b.2 done (ADR 0061, accepted; plan in `research/findings/6b-spending-plan.md`). 6b.3 done (re-chunked, 6a measured again: inside noise; cutoff move recorded as noise by the owner). Checkpoint 6b-A passed 2026-12-03 (owner approved). 6b.3a done (generate comparison rules, named drop lines ADR 0064; ADR 0063 accepted, its build 6b.3b deferred; guards pass, scores inside noise). 6b.4 done (tool calling, reserving budget, cancel flag; real gpt-5-mini replies recorded at 6b.5). 6b.5 done (rerank disk cache, Voyage pacing and tokens in the budget, keyword-only fallback, encode lock, connection pool on `psycopg-pool`). 6b.6 done (research tools, ADR 0065 accepted). 6b.7 done (agent mode beside pipeline, multi-run compare, judge cache). 6b.8 done (research loop, simple route; ADR 0066 accepted; paired with pipeline: inside noise, spending plan re-priced). 6b.9 done (evidence check, ADR 0067 accepted; agent cutoffs set). Checkpoint 6b-B passed 2026-12-03 (review fixes, agent run read in `evals/results/README.md`, owner's go for the complex route; 6b.10 adopted, ADR 0068 option A: build 6b.10d–e after 6b.11, before CP C). Owner added a lead-following set (6b.10a–c, draft `research/findings/leads-set-proposal.md`). Next: 6b.10a's ADR (one doubt cycle on v4's fixes), then 6b.11, then 6b.10d–e. Owner: read the gold labelling calls tasks 6a.3–6a.4 found (`evals/results/README.md`). Owner: set step 6b's console limits (Anthropic $25 Dec / $65 Jan, Voyage $30, OpenAI $3); 6b.3 ran on the code caps.
- **Local DB:** 486 filings, 150,844 chunks (re-chunked 6b.3), all with a BGE-M3 vector; frozen eval snapshot `evals/corpus_snapshot.json` (ADR 0030).

## Open questions
- Before step 7: Supabase Pro ($25/month); the corpus outgrows the free tier (ADR 0018).
- Step 6a: gold basis conventions differ between the development and probe sets (task 6a.3); fixing either needs the owner's OK through the change log.
- Step 7: where BGE-M3 runs (CPU server or hosted endpoint); Voyage latency from the deployed region; a privacy note for questions sent to Voyage. Whether the hosted ingest keeps snapshot filings; a rule for event-filing corrections. A higher Voyage tier under real traffic, if pacing (ADR 0061, built 6b.5) waits too long.

## Environment
- Keys in `.env` (git-ignored); local DB URL `SUPABASE_DB_URL`. Cached filings in `data/raw/` (the 14 `[첨부정정]` finals with no document re-ask DART each run).
- GitHub: private `j00h0le/ask-dart`; CI runs `scripts/check.sh full` on every push; public only on the owner's say-so.
- semgrep, gitleaks, osv-scanner, libpq (`psql`, `pg_dump`) via Homebrew (CI pins the scanners). Last local DB backup: `data/backups/local-20261202.dump` (before the 6b.3 re-chunk; 20261128 restore tested). Local Supabase: `supabase start` (Docker running); data kept across stops; CLI v3.2; `supabase test db` local only.
