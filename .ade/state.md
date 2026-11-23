# State

Current status only. Replace these lines when a step ends; don't append. History lives in git and `tasks/todo.md`.

- **Phase:** Build
- **Step:** `SPEC.md` restructured and approved (ADR 0011); corpus scope decided (ADR 0012).
- **Next:** `/plan` writes `tasks/plan.md` + `tasks/todo.md` from build step 2 onward; the owner approves the plan. Then the owner runs `/constraints`, then CI, then step 2.

## Open questions

- None.

## Environment

- DART key in `.env` (git-ignored). Cached filings: `data/raw/` (Samsung FY2025 사업보고서 + Q3 2026 분기보고서).
- No GitHub remote yet; needed by the CI task.
