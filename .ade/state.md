# State

Current status only. Replace these lines when a step ends; don't append. History lives in git and `tasks/todo.md`.

- **Phase:** Build
- **Step:** Phase 0 setup done: scaffold (0.1), `CONSTRAINTS.md` + checks (0.2), CI on every push (0.3).
- **Next:** `/build` task 2.1 (select and fetch every corpus filing) on branch `step2/ingestion`.

## Open questions

- Before step 3: a monthly API spending limit (drives model choice and how often full evals run).
- Before task 3.4: the owner's time block for hand-checking ~100 test answers.

## Environment

- DART key in `.env` (git-ignored). Cached filings: `data/raw/` (Samsung FY2025 사업보고서 + Q3 2026 분기보고서).
- GitHub: private repo `j00h0le/ask-dart` (`origin`); CI runs `scripts/check.sh full` on every push. Make it public later (e.g. step 7 demo) only on the owner's say-so.
- semgrep, gitleaks and osv-scanner installed via Homebrew; CI pins the same versions.
- Docker is installed but not running; local Supabase (task 2.5) needs it.
