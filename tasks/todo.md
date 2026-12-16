# Tasks

The only place work gets ticked. Each task ends with one commit (change + tests + ticked boxes + a 1–3 line done note). Phases and the outline for later steps: `tasks/plan.md`. Finished steps (setup, 1–6b, and step 7's first two parts) move to `tasks/done.md` at their checkpoint.

Each task's `Skills:` line lists what to load before starting it, on top of the `/build` pair (`agent-skills:incremental-implementation` + `agent-skills:test-driven-development`), which every task uses even when started without `/build`.

Commands used below: `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .` (exist after task 0.1).

---

## Build step 9: final scoring, the comparison write-up and the portfolio (branch `step9/final-scoring`)

Planned 2026-12-09 (`/agent-skills:plan`); decisions in ADR 0080, order in `tasks/plan.md`, Phase 8. Still deferred: 6b.3b, kept in `tasks/done.md` with the staged agent's record.

**The answer code is frozen at `196e2aa`** (owner, 2026-12-09): until checkpoint 9, nothing changes in `backend/`, `supabase/migrations/`, `uv.lock` or the local corpus. Check: `git diff --stat 196e2aa -- backend supabase/migrations uv.lock` prints nothing. Scoring code in `evals/` may change, but only before task 9.3's first run.

### Task 9.1: The held-out set in both answer evals
- [x] `evals.answer` and `evals.lean` run `--set held_out` only with `--held-out-run step9`, the flag `evals.run` already has, and only as a set on its own; without the flag it is refused as today. The result file records the flag
- [x] No other path opens the set: the defaults, `--ids` and the other evals still never read it
- Verify: `uv run pytest tests/test_answer_eval.py tests/test_lean_eval.py tests/test_evals.py` (fakes only: no held-out question is sent to a model in this task)
- Files: `evals/answer.py`, `evals/lean.py`, their tests, `docs/COMMANDS.md`
- Skills: `agent-skills:api-and-interface-design`
- Depends on: nothing · Size: S
- Done 2026-12-09: both evals open the 20 held-out questions only with `--set held_out --held-out-run step9`, alone; naming a held-out id doesn't open the set. Tested on fakes; no held-out question was sent to a model.

### Task 9.2: Outcomes rescored, and the comparison table made by code
- [x] `evals.answer rescore` also re-reads saved outcomes under L.17's rule (an expected refusal may be a partial); today it re-reads figures only. Every other outcome stays as saved
- [x] v1's checkpoint 6b run is rescored from its `_rescored.json` (no new file kept: nothing changed). Rescoring the original would overwrite the Ragas scores added to `_rescored.json` later, so the command refuses to overwrite a file
- [x] One command prints checkpoint 6b's by-type table from two saved runs (same groups; outcome, asked figures, paired intervals, seconds and cost p50). Tested by reproducing checkpoint 6b's published table from its saved files
- Verify: `uv run pytest tests/test_answer_eval.py tests/test_compare_table.py`; v1 keeps 110 of 143 outcomes and 19 of 19 refusals
- Files: `evals/answer.py`, `evals/compare.py`, their tests, `tests/test_compare_table.py` (new), `docs/COMMANDS.md`, `evals/results/README.md`
- Depends on: nothing · Size: M
- Done 2026-12-09: `rescore` takes a partial for an expected refusal and never overwrites; `evals.compare --by-type` reproduces checkpoint 6b's table cell for cell, held by a test.
- Surprise: v1's run is the same on all 143 questions after rescoring (110 right, 19 of 19 refusals), so 9.3 pairs v2 with its existing `_rescored.json`.

### Task 9.3: The final runs (about $6; the owner OKs each one)
All three on one clean commit, back to back, one task commit at the end. Priced from checkpoint 6b's cost per question.

| Run | Command (`uv run --group embed python -m …`) | Expected | `--max-spend` |
|---|---|---|---|
| 1. v2, development + probe (143) | `evals.lean --set development probe --no-ragas` | $4.60 | 6 |
| 2. v1, held-out (20) | `evals.answer --set held_out --held-out-run step9 --ragas` | $0.20 | 0.50 |
| 3. v2, held-out (20) | `evals.lean --set held_out --held-out-run step9` | $0.90 | 1.50 |

- [x] Before run 1: the freeze check is clean, the local stack is up, the corpus matches the snapshot
- [x] Each question counts once. If a run stops early, only the questions it never reached are run, by `--ids`; a question that errored stays an error
- [x] Results in `evals/results/README.md`: the targets, v2's new run against v1's rescored one by type (9.2), and held-out beside development, never merged (ADR 0020), with ADR 0080's limits
- [x] Nothing in the answer code changes because of these results (ADR 0080 decision 4)
- Verify: three result files with `complete: true`, the same commit and `dirty: false`; the freeze check
- Files: `evals/results/*` (new), `evals/results/README.md`
- Skills: `agent-skills:debugging-and-error-recovery` (if a run fails)
- Depends on: 9.1, 9.2 · Size: S, plus about 45 minutes of runs
- Done 2026-12-09: three complete runs on `dfba2d5`, 0 errors, $5.66. v1 → v2: outcome 110 → 134 of 143 and 14 → 20 of 20 held-out; asked figures 73 → 86 of 94 and 11 → 16 of 18.
- Surprise: on the 15 held-out questions both answered, Ragas answer accuracy favours v1 (0.80 against 0.70), where checkpoint 6b had them level.

### Task 9.4: The judge check, scored by the owner
The judge checked is Ragas answer accuracy, the AI score the comparison reports. (Our own judge was checked against another model in 6a.12, and never scored v2.)
- [x] A sheet of 20 saved checkpoint 6b answers, 10 per pipeline, drawn with a fixed seed across low, middle and high scores: question, gold answer and reply, without the judge's score or the pipeline's name
- [x] The owner marks each right, partly right or wrong (about 45 minutes), before seeing any judge score
- [x] Agreement reported with its count, and every disagreement listed, in `evals/results/README.md`. How the judge's 0–1 score maps to the three marks is fixed before the owner scores. Stated limit: the sample is spread over the scores on purpose, so it isn't the agreement rate over all answers
- Verify: `uv run pytest tests/test_hand_check.py` (the draw, the hidden fields, the agreement count)
- Files: `evals/hand_check.py` (new), `evals/hand_check/` (new), `tests/test_hand_check.py` (new), `evals/results/README.md`, `docs/COMMANDS.md`
- Depends on: nothing; can be scored while 9.3 runs · Size: S
- Done 2026-12-09: the owner marked 20 answers blind; 9 of 20 agree with Ragas answer accuracy (v1 5, v2 4).
- Surprise: all 11 disagreements have the judge lower than the owner; the owner marked none wrong.

### Checkpoint 9-A: the scores are in
- [x] `scripts/check.sh task` passes; the freeze check is clean
- [x] The owner reads the results and approves them before anything is written from them
- Approved by the owner 2026-12-09.

### Task 9.5: The misses, read by hand
- [x] Every outcome and figure miss in 9.3's three runs is read against the filing and sorted as at checkpoint 6b (real, right answer with the wrong label, turns on a rule, mixed). No score changes
- [x] The worst two or three failures of each pipeline picked for the write-up: the question, what it said, what the filing says, why, and the fix if there is one
- Verify: the counts add up to the misses in the result files
- Files: `evals/results/README.md`
- Depends on: 9-A · Size: M
- Done 2026-12-09: 22 questions, 32 misses read: 17 real, 10 right answers marked wrong, 4 on a rule, 1 mixed; three worst failures picked for each pipeline.
- Surprise: v2's number check reads an id followed by "(" as a markdown link, so it cut fu-003's right answer.

### Task 9.6: The comparison write-up
- [x] `docs/COMPARISON.md`: v1 against v2 by question type with cost and time; held-out beside development; the research set and v2's reports from their existing runs, labelled with what they describe; the staged agent as one row; 9.5's failures; the judge check; ADR 0080's limits. No winner declared
- [x] The owner's reflections, in the owner's words: Claude asks the questions, the owner answers
- [x] The page holds copies of scores, so it joins `README.md` as a checkpoint-only copy in `CLAUDE.md`'s "One home per fact" table, and its links are checked by `scripts/docs_lint.py`
- Verify: every number traced to `evals/results/README.md`; `uv run python scripts/docs_lint.py`
- Files: `docs/COMPARISON.md` (new), `CLAUDE.md`, `scripts/docs_lint.py`, `docs/portfolio-notes.md`
- Skills: `agent-skills:documentation-and-adrs`
- Depends on: 9.4, 9.5 · Size: M
- Done 2026-12-09: `docs/COMPARISON.md` with the final scores, failures, judge check, limits and the owner's reflections; a checkpoint-only copy, links checked by docs lint.
- Surprise: none; added 9.11 (v2's three fixes after checkpoint 9) with the owner.

### Task 9.7: The README and the pipelines page
- [x] `README.md` for a first-time reader: what it does, both pipelines as diagrams (Mermaid, which GitHub draws), the final results, a link to the write-up, and how to run all of it, API and UI included (today it stops at ingestion and evals)
- [x] The pipelines page shows the same final scores and links to the final results
- Verify: `npm test` (holds the page's scores to the README), `npm run build`, `npm run astryx -- doctor`; the page in the browser; the run steps followed as written, except the hours-long ingest
- Files: `README.md`, `frontend/src/lib/scores.ts`, `frontend/src/lib/labels.ts` (if the wording changes), `frontend/src/app/pipelines/page.test.tsx`
- Skills: `astryx`, `agent-skills:documentation-and-adrs`
- Depends on: 9.6 · Size: M
- Done: README rewritten (three Mermaid diagrams, final results on the 143 with held-out and research lines, run steps for API and UI); the page shows v2 at 94% / 91% / $0.028 and links to task 9.3's scores. API, a v2 question ($0.011) and the UI run as written; the diagrams are not yet seen rendered (GitHub draws them on push).

### Task 9.8: The demo video and screenshots
- [x] A shot list for 60 seconds (SPEC §14): one comparison question in v1 and v2 with live steps, a partial answer, one failure and its fix. Each question tried live first
- [x] Screenshots of both spaces, the source viewer, a v2 report and the pipelines page, with no personal details in frame
- [x] The owner records the video and picks where it is hosted; the README links it
- Verify: the owner watches it; the links open
- Files: `docs/demo.md` (new, the shot list), `docs/images/` (new), `README.md`
- Skills: `agent-skills:browser-testing-with-devtools`
- Depends on: 9.7 · Size: S
- Done 2026-12-16, in the portfolio repo: the owner recorded one v2 research question (Kakao's 2023 loss and 2025 return to profit) in place of the shot list; one product still, copied to `docs/images/` and shown in the README. The README links the video once the portfolio is hosted.

### Task 9.9: The case-study page's contents
- [x] The owner settles the open points in `docs/portfolio-notes.md`'s bookmark: the sections, the role and dates shown, the main user
- [x] The page's text, with final scores, ready to paste. Each **[validate]** claim is checked, reworded as an opinion, or cut
- [x] The page itself is built in the portfolio site's own repo, in its own session
- Verify: the owner approves the text; no {score} or [validate] left
- Files: `docs/portfolio-notes.md`
- Depends on: 9.6; images from 9.8 · Size: M
- Done 2026-12-15, in the portfolio repo (`project-alpha.md`): sections, user and text settled with the owner; no {score} or [validate] left on the page. The draft in `docs/portfolio-notes.md` is kept as history.

### Checkpoint 9: the portfolio on the local stack
- [x] `scripts/check.sh full` passes; the freeze check is clean (2026-12-16, after accepting four orjson advisories as CONSTRAINTS E2)
- [ ] `/test` (the pipelines page in a real browser)
- [ ] `/review`; `/code-simplify` on flagged files if needed
- [ ] The owner approves; merge to `main`; tasks to `tasks/done.md`
- Skills: `agent-skills:browser-testing-with-devtools`, `/review` (`agent-skills:code-review-and-quality`)

### Task 9.10: Ready to go public (the owner's say-so)
- [ ] Secrets: gitleaks over the files and the whole history
- [ ] Personal details, files and history. Already known: every commit carries the owner's personal email address, and two result files hold a local home-folder path. The owner chooses: keep the history as it is, rewrite the author address (changes every commit id, the ones the results cite included), or publish a fresh copy
- [ ] The owner switches the repo to public; then the README's, pipelines page's and case study's links are opened signed out
- Verify: the scan output; the links
- Skills: `agent-skills:security-and-hardening`
- Depends on: checkpoint 9 · Size: S

### Task 9.11: v2's fixes from the final scoring (after checkpoint 9, when the freeze ends)
Agreed with the owner 2026-12-09: the freeze holds until checkpoint 9; these three are fixed after it, each with a failing test first, and not scored again (the held-out set has had its run). The write-up already lists them as found in the final scoring (`evals/results/README.md`, "The final runs' misses").
- [ ] The number check reads `[id](` as an id when the parenthesis holds no URL, so a cited figure followed by "(…)" is no longer cut (fu-003)
- [ ] The agent is told which annual report is the latest, so "작년" isn't answered from the year before (held-out ho-002)
- [ ] A tool hint that a report's statements also carry the earlier years (pr-b3-t, missed at checkpoint 6b too)
- [ ] `docs/COMPARISON.md` and the README note them as fixed after scoring
- Verify: `uv run pytest tests/test_lean_check.py tests/test_lean_tools.py tests/test_lean_agent.py`; each fix tried live on its question, as a check, not a score
- Files: `backend/lean/check.py`, `backend/lean/prompt.md` or `backend/lean/tools.py`, their tests, `docs/COMPARISON.md`
- Skills: `langchain-build-agent`
- Depends on: checkpoint 9 · Size: S

---

Later build steps (the hosted version: the rest of 7, and 8; then 10): tasks are added here from `tasks/plan.md` when each step starts.
