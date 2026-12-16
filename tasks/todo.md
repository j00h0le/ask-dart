# Tasks

The only place work gets ticked. Each task ends with one commit (change + tests + ticked boxes + a 1–3 line done note). Phases and the outline for later steps: `tasks/plan.md`. Finished steps (setup, 1–6b, step 7's first two parts, and 9) move to `tasks/done.md` at their checkpoint.

Each task's `Skills:` line lists what to load before starting it, on top of the `/build` pair (`agent-skills:incremental-implementation` + `agent-skills:test-driven-development`), which every task uses even when started without `/build`.

Commands used below: `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .` (exist after task 0.1).

---

## Build step 9, after checkpoint 9 (on `main`)

Steps 1–9 are done (`tasks/done.md`). Next: hosting (the rest of step 7, then step 8; `tasks/plan.md`), planned once the owner has decided where it runs.

### Task 9.10: Ready to go public (the owner's say-so)
- [x] Secrets: gitleaks over the files and the whole history
- [x] Personal details, files and history. Already known: every commit carries the owner's personal email address, and two result files hold a local home-folder path. The owner chooses: keep the history as it is, rewrite the author address (changes every commit id, the ones the results cite included), or publish a fresh copy
- [ ] The owner switches the repo to public; then the README's, pipelines page's and case study's links are opened signed out
- Verify: the scan output; the links
- Done 2026-12-16 (owner: hide the address): gitleaks clean; every commit's address replaced by GitHub's no-reply one, so every commit id changed, and the 186 ids cited in 148 files were remapped (contents otherwise unchanged). The original history stays in a private repo and a local bundle.
- Skills: `agent-skills:security-and-hardening`
- Depends on: checkpoint 9 · Size: S

### Task 9.11: v2's fixes from the final scoring (after checkpoint 9, when the freeze ends)
Agreed with the owner 2026-12-09: the freeze holds until checkpoint 9; these three are fixed after it, each with a failing test first, and not scored again (the held-out set has had its run). The write-up already lists them as found in the final scoring (`evals/results/README.md`, "The final runs' misses").
- [ ] The number check reads `[id](` as an id when the parenthesis holds no URL, so a cited figure followed by "(…)" is no longer cut (fu-003)
- [ ] The agent is told which annual report is the latest, so "작년" isn't answered from the year before (held-out ho-002)
- [ ] A tool hint that a report's statements also carry the earlier years (pr-b3-t, missed at checkpoint 6b too)
- [ ] The held-out set refuses a second run: `HELD_OUT_RUNS` in `evals/answer.py` emptied, now that step 9's run is saved (checkpoint 9's review)
- [ ] `docs/COMPARISON.md` and the README note them as fixed after scoring
- Verify: `uv run pytest tests/test_lean_check.py tests/test_lean_tools.py tests/test_lean_agent.py`; each fix tried live on its question, as a check, not a score
- Files: `backend/lean/check.py`, `backend/lean/prompt.md` or `backend/lean/tools.py`, their tests, `docs/COMPARISON.md`
- Skills: `langchain-build-agent`
- Depends on: checkpoint 9 · Size: S

---

Later build steps (the hosted version: the rest of 7, and 8; then 10): tasks are added here from `tasks/plan.md` when each step starts.
