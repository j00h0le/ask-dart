# Decisions log

Record each meaningful technology or design choice: what was chosen, alternatives considered, and why.

---

## 2026-11-23 — Python tooling: uv
- **Chosen:** uv for the Python version, virtual environment and dependencies (`pyproject.toml` + `uv.lock`).
- **Alternatives:** pip + venv + requirements.txt; Poetry.
- **Why:** one fast tool does all three jobs, and the lockfile makes installs reproducible on any machine, including CI and Docker.

## 2026-11-23 — Python version: 3.13
- **Chosen:** Python 3.13 (pinned in `.python-version`).
- **Alternatives:** 3.14/3.15 (newer), 3.12 (older).
- **Why:** recent, but old enough that the ML libraries we'll need later (embedding and reranker models, LangGraph, Ragas) ship ready-made builds for it. The newest versions sometimes lag on those.

## 2026-11-23 — Repo layout: one Python project at the root, `backend/` as the package
- **Chosen:** `pyproject.toml` at the repo root; code in `backend/` (ingest, search, agent, memory, api); `evals/` beside it; `frontend/` kept separate for Next.js.
- **Alternatives:** a separate `pyproject.toml` inside `backend/`.
- **Why:** the eval scripts and tests import backend code directly with no extra setup. Run modules with `uv run python -m backend.<module>`.
