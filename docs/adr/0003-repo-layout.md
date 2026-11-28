# ADR 0003: One Python project at the repo root, `backend/` as the package

Date: 2026-11-23 · Status: accepted (setup)

## Context
The repo holds a Python backend, a Next.js frontend and an eval harness that imports backend code.

## Decision
`pyproject.toml` at the root; code in `backend/` (`ingest`, `search`, `agent`, `memory`, `api`); `evals/` beside it; `frontend/` is a separate Node project. Run modules with `uv run python -m backend.<module>`.

## Alternatives
- A separate `pyproject.toml` inside `backend/`: evals would need extra path setup to import it.

## Consequences
- Tests and evals import `backend.*` directly.
- The Docker image (step 6b; renumbered when step 6 split, ADR 0035) copies the root project, not a subfolder.
