# Tasks

The only place work gets ticked. Each task ends with one commit (change + tests + ticked boxes + a 1–3 line done note). Phases and the outline for later steps: `tasks/plan.md`. Finished steps (setup, 1–6b, and step 7's first part) move to `tasks/done.md` at their checkpoint.

Each task's `Skills:` line lists what to load before starting it, on top of the `/build` pair (`agent-skills:incremental-implementation` + `agent-skills:test-driven-development`), which every task uses even when started without `/build`.

Commands used below: `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .` (exist after task 0.1).

---

## v2's fixes, then v1 in the UI (build step 7, second part)

Planned 2026-12-08 (`/agent-skills:plan`), before deployment (owner). v1's answers stay frozen: these tasks score it, serve it and show it, and change nothing about how it searches, writes or checks. Order and choices: `tasks/plan.md`, Phase 5b and Phase 6. L.8, L.15, L.16, L.18 and checkpoint 6b are done (`tasks/done.md`). Still deferred: 6b.3b, kept there with the staged agent's record.

### Task L.17: v2's labels and number check (owner, 2026-12-08)
Found by reading v2's misses at checkpoint 6b (`evals/results/README.md`). It changes what v2 answers, so checkpoint 6b's v2 scores stop describing it.
- [x] The label: correcting a false premise is an `answer`; something nobody asked for and not found doesn't make an answer `partial`; a reply that gives related figures isn't a `refuse`. The owner decides what "not available, but here are related figures" counts as (decided 2026-12-08: `partial`)
- [x] The number check lets a sentence repeat a number from the question only when it also cites a figure that holds; everything else stays as strict. Find out why it passed pr-d2-t's figure, 1,000 times too high, and close that
- [x] Tuned and checked on new questions, not the development or probe questions read at the checkpoint, nor the research set (ADR 0079); the owner agrees the spend before v2 is run again in full (about $4.60, plus Ragas)
- Verify: `uv run pytest tests/test_lean_agent.py tests/test_lean_check.py`, then the new questions live
- Files: `backend/lean/agent.py`, `backend/lean/check.py`, their tests
- Skills: `langchain-build-agent`
- Depends on: checkpoint 6b · Size: M
- Done 2026-12-08: 26 of 26 new questions labelled right (the old wording: 18); a correction may repeat the question's number beside a cited figure. pr-d2-t passed because the agent typed 1,563 people as `1.563` into the calculator; typed numbers are now whole and at most 12. No full run was made (`evals/results/README.md`).
- Also done (owner): won divides by headcount, on 별도 amounts only, and a 별도 request points to the report's own statements, since DART's stored figures are 연결 only.
- Expected refusals also accept a `partial` (owner): the new label makes about 12 of the 19 partial, with the same replies. The sets are unchanged.

### Task L.19: v1 and v2 on the research set
- [x] The owner agrees the spend, priced from checkpoint 6b's cost per question
- [x] One run each on the same commit, after L.17; read under ADR 0079 decision 7 and written up in `evals/results/README.md`, whichever way it falls
- Depends on: L.17, L.18 · Size: S
- Done 2026-12-08: outcome 5 → 22 of 24, asked figures 12 → 23 of 23 (v1 → v2), $2.18 of the $4 agreed. Surprise: v1's limit of 6 searches cuts 7 of the questions, so `grid` isn't the control ADR 0079 meant; v2 leads on the other 17 too (`evals/results/README.md`).

### Task U.9: v1's space in the UI
- [x] A v1 / v2 switch in the top bar. Each pipeline keeps its own conversation while the other is in front, and a running question goes on; "new chat" clears only the one in front
- [x] v1's four steps show live, then fold above the answer as v2's do. Citations, sources, outcomes, ask-back choices, time and cost work as for v2; the report choice and the report example are v2 only
- Verify: `npm test` (`stage` events; two conversations kept apart), then in the browser: a v1 question, a follow-up, an ask-back, and a switch while a question runs, at desktop and phone width
- Files: `frontend/src/lib/ask.ts`, `frontend/src/lib/conversation.ts` (was `use-conversation.ts`), `frontend/src/lib/labels.ts`, `frontend/src/components/chat.tsx` (new), `frontend/src/app/page.tsx`
- Skills: `astryx`, `agent-skills:frontend-ui-engineering`
- Depends on: checkpoint 6b · Size: M
- Done 2026-12-08: each pipeline's conversation lives outside the page's components, so a question runs on behind the other one and an unsent draft stays. Checked live at desktop and phone width. The debug panel is v2 only until U.10. Surprise: Astryx folds the top bar's `startContent` into the phone menu, so the switch sits beside the title.
- Then (owner): visitors see v1 as Standard (기본) and v2 as Agentic (에이전트), in the UI only (`SPEC.md` §11); on a phone the language button moves into the menu.

### Task U.10: v1's searches in the debug panel
- [x] Each of v1's searches (one per company and period) sends the existing `search` event once it is done: its queries, candidates, reranking and times, and the passages under the score cutoff, greyed out
- [x] The panel shows v1's own stages (several queries merged before reranking) without changing v2's
- Verify: `uv run pytest tests/test_api.py`, `npm test`; then a comparison question on v1 in the browser
- Files: `backend/api/v1.py`, `backend/lean/trace.py`, `backend/api/events.py`, `frontend/src/lib/ask.ts`, `frontend/src/components/retrieval-trace.tsx`
- Skills: `astryx`, `agent-skills:api-and-interface-design`
- Depends on: U.9 · Size: S
- Done 2026-12-08: a report-only hook in v1's search step (`on_search`) feeds the panel; how v1 searches and answers is unchanged. Dense and BM25 show the best rank any query gave a passage, RRF its rank once the queries are merged. Checked live on v1 (a comparison, a passage under the cutoff, refusals) and v2. For both, a refusal or ask-back without a search no longer reads "answered without a filing search".

### Task U.11: The pipelines page
- [x] A page linked from the top bar: the shared foundation, then v1's fixed steps and v2's loop side by side (named Standard and Agentic), in Korean and English, readable on a phone and by a screen reader
- [x] Below them, checkpoint 6b's comparison in one small table, with no winner declared and a link to the full results
- Verify: `npm test`, `npm run build`; the page in the browser at desktop and phone width, and going there and back keeps the conversations
- Files: `frontend/src/app/pipelines/page.tsx` (new), `frontend/src/components/` (the diagram, new), `frontend/src/lib/labels.ts`, `frontend/src/app/layout.tsx`
- Skills: `astryx`, `accessibility-engineering`
- Depends on: checkpoint 6b, U.9 · Size: S
- Done 2026-12-08: `/pipelines` ("작동 방식", "How it works"), its diagrams plain ordered lists of boxes; a test holds its scores to `README.md`'s table. axe: 0 violations in both languages; conversations and an unsent draft survive the trip. Not tried with a real screen reader. The link to the full results opens for visitors only once the repo is public.

### Checkpoint 7b: both pipelines in the UI
- [x] `scripts/check.sh full` passes; `npm run astryx -- doctor` is clean
- [x] `/test` (the changed flows in a real browser)
  - Found and fixed: v1 refused the English NAVER example (reworded; both pipelines now answer it, in part); "New chat" left the last chat's scroll button showing (the chat is now remounted, which also clears an unsent draft; browser-checked only, the tests have no DOM). Not tested: a real screen reader.
- [x] `/review`; `/code-simplify` on flagged files if needed (none was)
  - Nothing blocking; four small findings fixed: the 15/19 refusals explained in `README.md` and on the page, a 별도/연결 pointer that could say "None", a test that v1 starts no stage before the last is read, and what the number check covers.
- [ ] The owner approves; deployment is planned next (hosting, scheduled ingest, security pass, `/ship`)
- Skills: `agent-skills:browser-testing-with-devtools`, `/review` (`agent-skills:code-review-and-quality`)

---

Later build steps (7–10): tasks are added here from `tasks/plan.md` when each step starts.
