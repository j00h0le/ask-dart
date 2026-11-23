# State

Current status only. Replace these lines when a step ends; don't append. History lives in git and `tasks/todo.md`.

- **Phase:** Build
- **Step:** Build step 1 done; workflow restructure (ADR 0010) done. Both merged to `main`.
- **Next:** In a fresh session: `/spec` to bring `SPEC.md` up to the agent-skills format (objective, commands, boundaries, success criteria) without changing the architecture, then `/plan` to write `tasks/plan.md` + `tasks/todo.md` from build step 2 onward (step 1 ticked). After that the owner runs `/constraints`, then CI, then step 2.

## Open questions

- None.

## Environment

- DART key in `.env` (git-ignored). Cached filings: `data/raw/` (Samsung FY2025 사업보고서 + Q3 2026 분기보고서).
- No GitHub remote yet; needed by the CI task.
