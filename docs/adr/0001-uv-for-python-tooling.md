# ADR 0001: uv manages Python, the virtual environment and dependencies

Date: 2026-11-23 · Status: accepted (setup)

## Context
The backend is Python. We need a pinned Python version, an isolated environment and reproducible installs on this Mac, in CI and later in Docker.

## Decision
Use uv: `pyproject.toml` for dependencies, `uv.lock` for exact versions, `uv run` to run anything.

## Alternatives
- pip + venv + requirements.txt: three tools, no real lockfile.
- Poetry: works, but slower and heavier than uv for the same job.

## Consequences
- `uv sync` recreates the exact environment anywhere; CI uses the same lockfile.
- Adding a dependency is `uv add <pkg>`, and still needs the owner's OK (CLAUDE.md).
