# State

Current status only. Replace these lines when a step ends; don't append. History lives in git and `tasks/todo.md`.

- **Phase:** Build
- **Step:** Spec approved; plan written (`tasks/plan.md`, `tasks/todo.md`); scope extended to current-year quarterly/half-year reports (ADR 0013).
- **Next:** `/build` task 0.1 (pytest + ruff scaffold) on branch `step2/ingestion`. Then the owner runs `/constraints` (0.2), then CI (0.3, needs a GitHub remote), then step 2 tasks.

## Open questions

- None.

## Environment

- DART key in `.env` (git-ignored). Cached filings: `data/raw/` (Samsung FY2025 사업보고서 + Q3 2026 분기보고서).
- No GitHub remote yet; needed by task 0.3.
- Docker is installed but not running; local Supabase (task 2.5) needs it.
