# State

Current status only. Replace these lines when a step ends; don't append. History lives in git and `tasks/todo.md`.

- **Phase:** Build
- **Step:** Build step 2 (ingestion) on `step2/ingestion`. Tasks 2.1–2.4 done (corpus filings, parser blocks, chunker, contextual headers).
- **Next:** `/build` task 2.5 (local Supabase and the first migration; needs Docker running).

## Open questions

- Before step 3: a monthly API spending limit (drives model choice and how often full evals run).
- Before task 3.4: the owner's time block for hand-checking ~100 test answers.

## Environment

- DART key in `.env` (git-ignored). Cached filings: `data/raw/` (Samsung's 6 corpus filings).
- GitHub: private repo `j00h0le/ask-dart` (`origin`); CI runs `scripts/check.sh full` on every push. Make it public later (e.g. step 7 demo) only on the owner's say-so.
- semgrep, gitleaks and osv-scanner installed via Homebrew; CI pins the same versions.
- Docker is installed but not running; local Supabase (task 2.5) needs it.
