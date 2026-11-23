# State

Current status only. Replace these lines when a step ends; don't append. History lives in git and `tasks/todo.md`.

- **Phase:** Build
- **Step:** Phase 0 setup. Tasks 0.1 (scaffold) and 0.2 (`CONSTRAINTS.md`, checks in `scripts/check.sh`, post-edit hook) done.
- **Next:** Task 0.3, CI running `scripts/check.sh full` (needs the owner to create the GitHub repo, and the personal-details decision below). Then step 2 tasks on branch `step2/ingestion`.

## Open questions

- Before the first push (task 0.3): personal details in the public repo: the commit author email (personal; rewrite to GitHub noreply while nothing is pushed?) and the description of the owner in `CLAUDE.md` (name kept? founder/location line removed?).
- Before step 3: a monthly API spending limit (drives model choice and how often full evals run).
- Before task 3.4: the owner's time block for hand-checking ~100 test answers.

## Environment

- DART key in `.env` (git-ignored). Cached filings: `data/raw/` (Samsung FY2025 사업보고서 + Q3 2026 분기보고서).
- No GitHub remote yet; needed by task 0.3.
- semgrep, gitleaks and osv-scanner installed via Homebrew (CI must install them too). The post-edit hook loads in new Claude Code sessions.
- Docker is installed but not running; local Supabase (task 2.5) needs it.
