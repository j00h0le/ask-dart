# State

Current status only (≤ 25 lines). Replace lines when a step ends; don't append. Scores: `evals/results/README.md`; decisions: `docs/DECISIONS.md`; history: git and `tasks/done.md`.

- **Phase:** Build
- **Step:** build step 6a (plain pipeline) on branch `step6a/pipeline`; tasks 6a.0–6a.22 in `tasks/todo.md`, all done, checkpoints 6a-A (2026-11-29), 6a-B and 6a-C (2026-11-30), 6a-D and 6a-E (2026-12-01) approved; probe set (6a.2a) and notes set (6a.2b) locked 2026-11-30 (ADR 0047). Step 5 merged to `main` 2026-11-28.
- **Next:** checkpoint 6a: decisions made 2026-12-02 (ADR 0056 accepted; ADR 0057 targets: A5 on asked figures, A8 gated from step 7, A9 set; XBRL stage B not taken; table re-chunk first in 6b). Latest runs (task 6a.22, `evals/results/README.md`): outcome 0.73, A4 0.128 and A5 0.66 still missed. `/review` done 2026-12-02: its 8 required fixes and the Consider items made (uncommitted; `tasks/todo.md`), `/code-simplify` skipped. Next: re-run the answer evals on the fixes, then the owner approves and merges. Owner: read the gold labelling calls tasks 6a.3–6a.4 found (`evals/results/README.md`). Owner: set spending caps in the consoles (Anthropic $25, OpenAI $3, Voyage $2 a month).
- **Local DB:** 486 filings, 151,413 chunks, all with a BGE-M3 vector; frozen eval snapshot `evals/corpus_snapshot.json` (ADR 0030).

## Open questions
- Before step 7: Supabase Pro ($25/month); the corpus outgrows the free tier (ADR 0018).
- Step 6a: gold basis conventions differ between the development and probe sets (task 6a.3); fixing either needs the owner's OK through the change log.
- Step 6b, first task (decided 2026-12-02, `tasks/plan.md`): tables kept with their captions and `※` notes in one chunk (cmp-007, num-010); the draft note and tests sit uncommitted in worktree `keen-goldwasser-050128`.
- Step 7: where BGE-M3 runs (CPU server or hosted endpoint); Voyage latency from the deployed region; a privacy note for questions sent to Voyage. Whether the hosted ingest keeps snapshot filings; a rule for event-filing corrections. Reranker pacing or a higher Voyage tier under real traffic (ADR 0048).

## Environment
- Keys in `.env` (git-ignored); local DB URL `SUPABASE_DB_URL`. Cached filings in `data/raw/` (the 14 `[첨부정정]` finals with no document re-ask DART each run).
- GitHub: private `j00h0le/ask-dart`; CI runs `scripts/check.sh full` on every push; public only on the owner's say-so.
- semgrep, gitleaks, osv-scanner, libpq (`psql`, `pg_dump`) via Homebrew (CI pins the scanners). Last local DB backup: `data/backups/local-20261128.dump` (restore tested). Local Supabase: `supabase start` (Docker running); data kept across stops; CLI v3.2; `supabase test db` local only.
