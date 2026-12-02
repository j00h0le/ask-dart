# State

Current status only (≤ 25 lines). Replace lines when a step ends; don't append. Scores: `evals/results/README.md`; decisions: `docs/DECISIONS.md`; history: git and `tasks/done.md`.

- **Phase:** Build
- **Step:** build step 6a (plain pipeline) on branch `step6a/pipeline`; tasks 6a.0–6a.17 in `tasks/todo.md`, all done, checkpoints 6a-A (2026-11-29), 6a-B and 6a-C (2026-11-30), 6a-D and 6a-E (2026-12-01) approved; probe set (6a.2a) and notes set (6a.2b) locked 2026-11-30 (ADR 0047). Step 5 merged to `main` 2026-11-28.
- **Next:** checkpoint 6a: full answer run and oracle split done 2026-12-02 (`evals/results/README.md`: A1–A3 met; A4, A5, A8 latency missed; 64 of 78 misses at generation or verification, 14 at search; A5's English scorer bug fixed (task 6a.17: A5 0.54, oracle 0.63); A5 still counts background figures). Owner: decide whether A5 counts background figures, confirm or move A1–A7 and A9, make the stage B call on XBRL facts (ADR 0037 Outcome); then `/review`. Owner: read the gold labelling calls tasks 6a.3–6a.4 found (`evals/results/README.md`). Owner: set spending caps in the consoles (Anthropic $25, OpenAI $3, Voyage $2 a month).
- **Local DB:** 486 filings, 151,413 chunks, all with a BGE-M3 vector; frozen eval snapshot `evals/corpus_snapshot.json` (ADR 0030).

## Open questions
- Before step 7: Supabase Pro ($25/month); the corpus outgrows the free tier (ADR 0018).
- Step 6a: gold basis conventions differ between the development and probe sets (task 6a.3); fixing either needs the owner's OK through the change log.
- After checkpoint 6a: tables split from their captions or `※` notes in chunking (cmp-007's false claim, num-010; `evals/results/README.md`, AI judge check). A paused session has a draft note and tests, uncommitted, in worktree `keen-goldwasser-050128`; decide with checkpoint 6a's full answer run.
- Step 7: where BGE-M3 runs (CPU server or hosted endpoint); Voyage latency from the deployed region; a privacy note for questions sent to Voyage. Whether the hosted ingest keeps snapshot filings; a rule for event-filing corrections. Reranker pacing or a higher Voyage tier under real traffic (ADR 0048).

## Environment
- Keys in `.env` (git-ignored); local DB URL `SUPABASE_DB_URL`. Cached filings in `data/raw/` (the 14 `[첨부정정]` finals with no document re-ask DART each run).
- GitHub: private `j00h0le/ask-dart`; CI runs `scripts/check.sh full` on every push; public only on the owner's say-so.
- semgrep, gitleaks, osv-scanner, libpq (`psql`, `pg_dump`) via Homebrew (CI pins the scanners). Last local DB backup: `data/backups/local-20261128.dump` (restore tested). Local Supabase: `supabase start` (Docker running); data kept across stops; CLI v3.2; `supabase test db` local only.
