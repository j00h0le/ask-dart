# Tasks

The only place work gets ticked. Each task ends with one commit (change + tests + ticked boxes + a 1–3 line done note). Phases and the outline for later steps: `tasks/plan.md`. Finished steps (1–6a, setup) move to `tasks/done.md` at their checkpoint.

Each task's `Skills:` line lists what to load before starting it, on top of the `/build` pair (`agent-skills:incremental-implementation` + `agent-skills:test-driven-development`), which every task uses even when started without `/build`.

Commands used below: `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .` (exist after task 0.1).

---

## The rest of v1 (branch `step7/v2-ui`, which holds `lean/agent`; merged to `main` at checkpoint 6b)

Planned 2026-12-08 (`/agent-skills:plan`), before deployment (owner). v1's answers stay frozen: these tasks score it, serve it and show it, and change nothing about how it searches, writes or checks. Order and choices: `tasks/plan.md`, Phase 5b and Phase 6.

### Task L.8: Ragas for v1
- [x] One shared Ragas module, used by `evals.lean` and `evals.answer`: v1's reply is scored with the same metrics and settings as v2's, on the passages and figures v1's writing step read; goal accuracy on the question and final reply, since v1 has no tool loop
- [x] Factual correctness in Ragas's `recall` mode for both, so a correct answer with extra facts isn't marked down (owner, 2026-12-08; whether the extras are supported is faithfulness's job). The mode is saved with each run, and `evals.compare` refuses to compare runs with different ones
- [x] `evals.compare` reads the Ragas metrics, paired. A run of 10 development questions through v1 and v2 gives checkpoint 6b's cost estimate; the test set untouched
- Verify: `uv run pytest tests/test_answer_eval.py tests/test_lean_eval.py tests/test_evals.py`; the two runs in `evals/results/`
- Files: `evals/ragas_scores.py` (new, moved from `evals/lean.py`), `evals/lean.py`, `evals/answer.py`, `evals/compare.py`, their tests
- Skills: `agent-skills:source-driven-development` (Ragas)
- Depends on: none · Size: M
- Done 2026-12-08: `evals/ragas_scores.py` scores both pipelines, only on what the model wrote (lines our code adds were being graded as claims). Ten questions each: checkpoint 6b should cost about $8.
- Surprise: faithfulness failed on v2's longest answers at 4,096 reply tokens, so the limit is now 16,000 (`evals/results/README.md`).

### Task L.15: v1's conversations in Postgres
- [x] v1 uses the same store as v2 (`open_checkpointer()`), its threads kept apart from v2's, so an id from one pipeline never opens the other's conversation
- [x] A follow-up, and the reply to an ask-back, resume after a process restart; no filing text in a checkpoint
- [x] A turn that fails, runs out of time or is stopped leaves the conversation as it was before it
- Verify: `uv run pytest -m integration tests/test_memory.py`, `uv run pytest tests/test_graph.py`
- Files: `backend/agent/graph.py` (the thread handling only), `backend/agent/__main__.py` (`--thread`), `backend/memory/checkpointer.py`, `tests/test_memory.py`, `tests/test_graph.py`
- Skills: `agent-skills:source-driven-development` (LangGraph persistence and `interrupt`)
- Depends on: none · Size: S
- Done 2026-12-08: each v1 turn runs on an in-memory copy of its thread, saved to Postgres (as `v1:<id>`) only when it ends or pauses, so an unfinished turn, a reply to an ask-back included, changes nothing. Checked live in three processes: an ask-back, its reply, a follow-up ($0.0034).

### Task L.16: v1 on `POST /ask`, within the same limits
- [x] `pipeline: "v1"` streams its four steps (understand, search, write, check) as a new `stage` event, then the same `result` event as v2: the answer citing `[id]`s, their sources, the outcome, and an ask-back's choices. A report asked of v1 is a 422
- [x] The rate limit and the daily cost cap cover both pipelines together; v1's spend is counted however the question ends. A client that leaves stops v1 before its next step
- [x] The model and connection pool are loaded once for both pipelines. Logs and traces name the pipeline. v2's requests and events stay as they are
- Verify: `uv run pytest tests/test_api.py tests/test_guardrails.py`; then, in the Docker image, a v1 figure question, a follow-up, an ask-back with its reply, and a refusal
- Files: `backend/api/v1.py` (new: v1's steps and result as events), `backend/api/app.py`, `backend/api/events.py`, `backend/agent/graph.py` (a way to stop from outside), `tests/test_api.py`
- Skills: `agent-skills:api-and-interface-design`, `agent-skills:security-and-hardening` (limits, input), `agent-skills:observability-and-instrumentation`
- Depends on: L.15 · Size: M
- Done 2026-12-08: `backend/api/v1.py` runs v1 in lockstep with the stream, so a client that leaves stops it before its next stage. Checked in the Docker image (figure, follow-up, ask-back and reply, refusal, a client leaving): 7.6–18.1 s and $0.001–0.002 an answer.
- Surprise: the image needed `evals/corpus_snapshot.json` (v1 reads periods against it), and v1's log lines carried error and claim text, which the API's logs now leave out.

### Checkpoint 6b: v1 and v2 compared
- [x] The owner agrees the spend, from L.8's small runs, before the full runs
- [x] v1 and v2 on the same commit: the development set and both probe halves, one run each, scored by our evals and Ragas (our own AI judge is not run: it can't score v2). The held-out set is not run
- [x] A comparison table by question type (lookups, comparisons, multi-year, events, refusals and ask-backs) with paired intervals, cost and latency, in `evals/results/README.md`; A1–A9 for both, A10; the staged agent as one row from its existing runs; v2's report scores from L.10. One run each, so run-to-run noise is stated as a limit
- [ ] `scripts/check.sh full` and the database tests pass; `/review`, then `/code-simplify` on flagged files if needed (full test suite afterwards)
- [ ] The owner approves; `step7/v2-ui` (which holds `lean/agent` and `step6b/agent`) merged to `main`
- Skills: `/review` (`agent-skills:code-review-and-quality`), `/code-simplify` (`agent-skills:code-simplification`)

### Task L.17: v2's labels and number check (owner, 2026-12-08)
Found by reading v2's misses at checkpoint 6b (`evals/results/README.md`). It changes what v2 answers, so checkpoint 6b's v2 scores stop describing it.
- [ ] The label: correcting a false premise is an `answer`; something nobody asked for and not found doesn't make an answer `partial`; a reply that gives related figures isn't a `refuse`. The owner decides what "not available, but here are related figures" counts as
- [ ] The number check lets a sentence repeat a number from the question only when it also cites a figure that holds; everything else stays as strict. Find out why it passed pr-d2-t's figure, 1,000 times too high, and close that
- [ ] Tuned and checked on new questions, not the development or probe questions read at the checkpoint, nor the research set (ADR 0079); the owner agrees the spend before v2 is run again in full (about $4.60, plus Ragas)
- Verify: `uv run pytest tests/test_lean_agent.py tests/test_lean_check.py`, then the new questions live
- Files: `backend/lean/agent.py`, `backend/lean/check.py`, their tests
- Skills: `langchain-build-agent`
- Depends on: checkpoint 6b · Size: M

### Task L.18: The research question set (owner, 2026-12-08; ADR 0079)
- [x] `evals/research_set.jsonl`: 24 Korean questions, six each of `grid`, `find_explain`, `what_why` and `event_trace`, one of each six `partial`, written from the filings under ADR 0079's rules
- [x] Vetted: every quote found in its filing, every figure recomputed, every gap searched for; a vetting note in `research/findings/`
- [x] The format, the floor guard, the quote test and both eval commands (`--set research`) know the set
- [x] The owner checks every question and locks the set (change log in `evals/README.md`)
- Done 2026-12-08: 24 questions, 92 figures, locked on the owner's OK before either pipeline ran on it. Vetting replaced two questions that overlapped other sets and changed one the scorer couldn't read (`research/findings/research-set-vetting.md`).
- Verify: `uv run pytest tests/test_evals.py tests/test_floor_guard.py`, `uv run pytest -m integration tests/test_testset_quotes.py`
- Depends on: nothing; locked before L.17's code changes · Size: M

### Task L.19: v1 and v2 on the research set
- [ ] The owner agrees the spend, priced from checkpoint 6b's cost per question
- [ ] One run each on the same commit, after L.17; read under ADR 0079 decision 7 and written up in `evals/results/README.md`, whichever way it falls
- Depends on: L.17, L.18 · Size: S

### Task U.9: v1's space in the UI
- [ ] A v1 / v2 switch in the top bar. Each pipeline keeps its own conversation while the other is in front, and a running question goes on; "new chat" clears only the one in front
- [ ] v1's four steps show live, then fold above the answer as v2's do. Citations, sources, outcomes, ask-back choices, time and cost work as for v2; the report choice and the report example are v2 only
- Verify: `npm test` (`stage` events; two conversations kept apart), then in the browser: a v1 question, a follow-up, an ask-back, and a switch while a question runs, at desktop and phone width
- Files: `frontend/src/lib/ask.ts`, `frontend/src/lib/use-conversation.ts`, `frontend/src/lib/labels.ts`, `frontend/src/components/turn.tsx`, `frontend/src/app/page.tsx`
- Skills: `astryx`, `agent-skills:frontend-ui-engineering`
- Depends on: checkpoint 6b · Size: M

### Task U.10: v1's searches in the debug panel
- [ ] Each of v1's searches (one per company and period) sends the existing `search` event once it is done: its queries, candidates, reranking and times, and the passages under the score cutoff, greyed out
- [ ] The panel shows v1's own stages (several queries merged before reranking) without changing v2's
- Verify: `uv run pytest tests/test_api.py`, `npm test`; then a comparison question on v1 in the browser
- Files: `backend/api/v1.py`, `backend/lean/trace.py`, `backend/api/events.py`, `frontend/src/lib/ask.ts`, `frontend/src/components/retrieval-trace.tsx`
- Skills: `astryx`, `agent-skills:api-and-interface-design`
- Depends on: U.9 · Size: S

### Task U.11: The pipelines page
- [ ] A page linked from the top bar: the shared foundation, then v1's fixed steps and v2's loop side by side, in Korean and English, readable on a phone and by a screen reader
- [ ] Below them, checkpoint 6b's comparison in one small table, with no winner declared and a link to the full results
- Verify: `npm test`, `npm run build`; the page in the browser at desktop and phone width, and going there and back keeps the conversations
- Files: `frontend/src/app/pipelines/page.tsx` (new), `frontend/src/components/` (the diagram, new), `frontend/src/lib/labels.ts`, `frontend/src/app/layout.tsx`
- Skills: `astryx`, `accessibility-engineering`
- Depends on: checkpoint 6b, U.9 · Size: S

### Checkpoint 7b: both pipelines in the UI
- [ ] `scripts/check.sh full` passes; `npm run astryx -- doctor` is clean
- [ ] `/test` (the changed flows in a real browser), then `/review`; `/code-simplify` on flagged files if needed
- [ ] The owner approves; deployment is planned next (hosting, scheduled ingest, security pass, `/ship`)
- Skills: `agent-skills:browser-testing-with-devtools`, `/review` (`agent-skills:code-review-and-quality`)

---

## Build step 7, first part: v2's UI (branch `step7/v2-ui`, from `lean/agent`)

v2's UI on the local API, built from Astryx's own parts. Order, choices and what waits: `tasks/plan.md`, Phase 6. Checkpoint 7a passed 2026-12-08; the rest of v1 is above.

Kept light: unit tests for the code with logic (reading the stream, turning events into what's on screen), a look in the browser for the rest. No coverage, page-speed or visual-test gates on the frontend.

### Task U.1: Frontend scaffold and its checks
- [x] Next.js + TypeScript in `frontend/` with Astryx set up the way its README says for Next.js; one page renders with the theme
- [x] `scripts/check.sh task` also runs the frontend's lint, type check and tests (Vitest, Next.js's documented choice) when a file in `frontend/` changed; CI also runs its build
- [x] The frontend commands in `docs/COMMANDS.md` and the new checks in `CONSTRAINTS.md`, whose accessibility and page-speed line becomes "looked at by hand at the checkpoint, no gate"
- Verify: `npm run astryx -- doctor`, `npm run build`, `scripts/check.sh task`
- Files: `frontend/` (generated), `scripts/check.sh`, `.github/workflows/` (the CI file), `CONSTRAINTS.md`, `docs/COMMANDS.md`
- Skills: `astryx`, `agent-skills:source-driven-development` (Next.js, Vitest), `agent-skills:ci-cd-and-automation`
- Depends on: none · Size: S
- Done 2026-12-07: Next.js 16.5 and Astryx 0.7.19 in `frontend/`, one themed page; `scripts/check.sh task` takes 38 s with the frontend in it. Surprise: Next.js's guide adds jsdom, which needs Node 24.15 (this Mac has 24.14), so tests run in plain Node. The CI change runs for the first time at the next push.

### Task U.2: Ask a question, watch the steps, read the answer
- [x] The chat page, from Astryx's `ai-chat` template: a question goes to `POST /ask`, each tool call shows live in plain words (`ChatToolCalls`), then folds into one line above the answer (`Markdown`), with time and cost below it
- [x] A follow-up stays on the same thread; "new chat" starts another; a stop button ends the request
- [x] Every ending in `backend/api/events.py` has its own message: `error`, a stream cut off, 409, both 429s, 422, the API not running
- Verify: `npm test` (events split across network chunks; events to screen state), `uv run pytest tests/test_api.py` (allowed origin), then a figure question, a follow-up and a stop in the browser
- Files: `backend/api/app.py` (FastAPI's `CORSMiddleware`, origins from a setting), `frontend/src/lib/ask.ts` (event types, reading the stream, state) and its test, `frontend/src/app/page.tsx`, `frontend/src/components/turn.tsx`, `frontend/src/lib/use-conversation.ts`, `frontend/src/lib/markdown.ts`, `frontend/src/lib/labels.ts` (Korean and English from the start)
- Skills: `astryx`, `agent-skills:frontend-ui-engineering`, `agent-skills:source-driven-development` (FastAPI CORS), `agent-skills:security-and-hardening` (allowed origins)
- Depends on: U.1 · Size: M
- Done 2026-12-07: the chat page works against the live API: a figure question (19.6 s, $0.05), its follow-up, a stop (the API saw it leave) and a question after it, at desktop and phone width. Ids still show as `[...]` until U.3.
- Surprise: standard markdown doesn't make `**13.07%**입니다` bold, so the UI puts a zero-width space inside the markers. `API_ALLOWED_ORIGINS` is read from the environment, not `.env`.

### Task U.3: Citations open their source
- [x] `[id]` markers, grouped ones (`[a, b]`) too, show as numbered buttons through `Markdown`'s `sources` and its `citation` component; the same source keeps its number
- [x] A click opens the source in the side panel (a dialog on a phone): company, report, section, period, basis, value, what the agent read, and a link to the filing on DART (none for a calculation)
- [x] Filing text is shown as text, never as HTML
- Verify: `npm test` (grouped ids, numbering), then a passage, a figure and a calculation opened in the browser
- Files: `frontend/src/components/answer.tsx`, `frontend/src/components/source-panel.tsx`, `frontend/src/lib/citations.ts` and its test, `frontend/src/app/page.tsx`
- Skills: `astryx`, `agent-skills:frontend-ui-engineering`
- Depends on: U.2 · Size: M
- Done 2026-12-07: checked live on one answer with 12 sources: a figure, a calculation and a passage with its table opened beside the chat, a figure in the phone's drawer. Filing text is escaped so only its tables keep their markup. Grouped ids are tested, not seen live. Left for U.6: where keyboard focus goes when the desktop panel closes.

### Checkpoint 7-A: the main path
- [x] The owner asks a few questions in the browser and says what to change before the rest is built
- Passed 2026-12-07: the owner said to go on to U.4, with no changes asked for.

### Task U.4: Reports and the other outcomes
- [x] An answer / report switch by the question box; a report shows in the chat, its key-figures table and citations included, through the same `Markdown` as an answer (the API already sends it as markdown)
- [x] `clarify` shows its companies as buttons, and a click asks the next question on the same thread; `partial` and `refuse` are labelled; a short note when a limit ended the research early or the number check removed sentences
- Verify: `npm test` (each outcome), then a report, "LG 매출?" and a refusal in the browser
- Files: `frontend/src/app/page.tsx`, `frontend/src/components/answer.tsx`, `frontend/src/lib/ask.ts` and its test, `frontend/src/lib/labels.ts`
- Skills: `astryx`, `agent-skills:frontend-ui-engineering`
- Depends on: U.3 · Size: S
- Done 2026-12-07: checked live: "LG 2025년 매출?" offers two companies and a click answers on the same thread, 애플 is refused, and a 네이버 report (19.3 s, $0.07) shows its table and citations. The partial label and the limit note are built, not seen live. The note on removed sentences is the API's own text, so the UI adds none.

### Task U.5: What's covered: filings list, example questions, footer
- [x] `GET /filings`: every stored filing's company, report name, date and DART link, read from the database (no filing text); the left column lists them by company
- [x] An empty chat offers a few example questions (a figure, a comparison, an event, a report); they aren't taken from the locked test sets
- [x] The footer from `SPEC.md` §11: DART as the source, accuracy not guaranteed, not investment advice
- Verify: `uv run pytest tests/test_api.py`, then the list and an example question in the browser
- Files: `backend/api/app.py`, `tests/test_api.py`, `frontend/src/components/filings.tsx`, `frontend/src/app/page.tsx`, `frontend/src/lib/labels.ts`
- Skills: `astryx`, `agent-skills:api-and-interface-design`, `supabase-postgres-best-practices`
- Depends on: U.2 · Size: M
- Done 2026-12-07: `GET /filings` (486 filings, 83 KB, 17 ms) fills the left column by company, a drawer on a phone; each opens on DART in a new tab. Checked live: the event example answered (19.3 s, $0.05), the report example asked as a report (then stopped), and the list's message with the API down. Known limit: the longest event names are cut until the column is widened.

### Task U.6: Finish: typing effect, language switch, phone and accessibility
- [x] The finished answer is revealed with Astryx's `useStreamingText`; a click shows it all; off for visitors who prefer reduced motion
- [x] A Korean / English switch for the labels, remembered in the browser
- [x] The page works on a phone and by keyboard alone (focus returns to the citation when the source panel closes), and an axe check of it finds nothing serious
- Verify: `npm test`, then the page in the browser at phone and desktop width, light and dark
- Files: `frontend/src/components/answer.tsx`, `frontend/src/app/page.tsx`, `frontend/src/lib/labels.ts`, `frontend/src/app/providers.tsx`
- Skills: `astryx`, `accessibility-engineering`, `agent-skills:browser-testing-with-devtools`
- Depends on: U.4, U.5 · Size: S
- Done 2026-12-07: an answer is typed at 10 characters a frame (about 600 a second at 60 Hz); a click or any key shows the rest. The language switch keeps the conversation. Citation to source and back by keyboard works at both widths; axe finds nothing serious in dark or light (left: Astryx's sidebar resize handle is outside a landmark, moderate). Not tried with a screen reader. Known limit: a long answer leaves the chat at its end, not its start.

### Task U.7: Retrieval trace: a debug panel for each filing search
Asked for by the owner on 2026-12-07, after trying the UI; built from a prototype the owner approved.
- [x] While a filing search runs, the API streams its stages (dense @100, BM25 @100, RRF @50, rerank @8) with settings, counts and times, then each kept passage's rank at every stage; no filing text, and search results don't change
- [x] A Debug button left of the language button opens the trace in the right panel, above the source, with a movable divider; remembered in the browser; not on phones
- [x] The panel follows the newest search, earlier ones can be chosen, and it says so when a question had none; technical terms stay in English in both languages
- Verify: `uv run pytest tests/test_lean_trace.py`, `npm test`, then a question with two searches in the browser
- Files: `backend/lean/trace.py`, `backend/lean/tools.py`, `backend/lean/agent.py`, `backend/search/hybrid.py`, `backend/api/events.py`, `frontend/src/components/retrieval-trace.tsx`, `frontend/src/components/side-panel.tsx`
- Skills: `astryx`, `agent-skills:api-and-interface-design`
- Depends on: U.6 · Size: M
- Done 2026-12-07: checked live on a question with two searches (dense 247–551 ms, BM25 33–60 ms, rerank about 0.5 s; the first search after a start is slower). Surprise: LangGraph's live `custom` stream deadlocks with `max_concurrency` 1, so `wrap_tool_call` now keeps tool calls one at a time and in order. Known limit: dense, BM25 and RRF are one call, so they finish together on screen.

### Task U.8: Quieter citations, and a trace for questions without a search
The owner's changes after trying U.7 (2026-12-07); UI only.
- [x] Citations are named by question (1a, 1b, then 2a), so no two answers in a chat share a label; the source panel uses the same name
- [x] A citation is a small raised mark, not a badge; where a paragraph, bullet or table cell cites one source several times in a row, only the last shows
- [x] Without a filing search, the debug panel lists what the agent looked up instead; the filter row is as small as the stages' settings
- Verify: `npm test`, then a figure question and a follow-up that searches, in the browser
- Files: `frontend/src/lib/citations.ts`, `frontend/src/components/answer.tsx`, `frontend/src/components/retrieval-trace.tsx`, `frontend/src/app/globals.css`
- Skills: `astryx`
- Depends on: U.7 · Size: S
- Done 2026-12-07: checked live on two questions (1a, then 2a–2d). The repeat rule is tested on the owner's example, not seen live. Known limit: the last mark also seems to cover an uncited sentence between two citations of one source (accepted by the owner).

### Checkpoint 7a: v2's UI, on the local API
- [x] `scripts/check.sh full` passes; `npm run astryx -- doctor` is clean
- [x] `/test` (the changed flows in a real browser), then `/review`; `/code-simplify` on flagged files if needed, with the full test suite afterwards
- [x] The owner approves, and decides what comes next: deploying v2 or resuming v1 (decided 2026-12-08: v1)
- Browser checks passed 2026-12-08, kept lean at the owner's request: an event question with its live trace, a follow-up, citations, a report, a stop, a refusal, Korean and phone width. One fix: a report row no longer repeats "period-end". `/review`: no required fixes.
- Passed 2026-12-08: the owner approved. Known limit: a stop lets the turn's queued tool calls finish first (the same before this branch), so a follow-up right after one can get `thread_busy`. For the security pass: `GET /filings` has no rate limit.
- Skills: `agent-skills:browser-testing-with-devtools`, `/review` (`agent-skills:code-review-and-quality`), `/code-simplify` (`agent-skills:code-simplification`)

---

## Lean track: one ReAct agent, five tools, one number check (branch `lean/agent`, owner 2026-12-06)

A simpler agent beside today's (`backend/lean/`, nothing in `backend/agent/` changes): LangChain `create_agent` (a ReAct loop on LangGraph) with middleware for its limits, five tools that carry the domain knowledge, and a code check on ids and numbers. Corpus, search, RRF and rerank are reused. The decision record is ADR 0078.

No doubt-review subagents on the lean track unless the owner asks for one (owner, 2026-12-06). Caps and checks are bounds, not exact guarantees: a small, written overshoot beats look-ahead arithmetic.

**Two pipelines, v1 and v2 (owner, 2026-12-07).** The project now shows two pipelines on one foundation (ingestion, chunks, embeddings, hybrid search and rerank) and how they compare, with no winner declared: **v1** is step 6a's plain pipeline (pipeline mode in `backend/agent/`, frozen as it is), **v2** is the lean agent (`backend/lean/`). They are compared on our evals and Ragas; reports are v2 only. Today's staged agent (agent mode in `backend/agent/`) leaves the story but stays in the repo, one row in the write-up. The rest of step 6b is this track: Ragas for v1 (L.8), v2 reports (L.9–L.10), memory and serving for both (L.11–L.14), then checkpoint 6b. Outline: `tasks/plan.md`.

### Task L.1: Retrieval tools: `search_filings`, `read_section`, `get_report_facts`
- [x] Each tool a thin wrapper over existing code (hybrid search + rerank, section reads, report facts), returning text with citable ids and recording every source in one registry
- [x] Filters (company, year, report type, section) optional hints, never walls; a section a report leaves out says so and names where it is
- Verify: `uv run pytest tests/test_lean_tools.py`
- Files: `backend/lean/` (new), `tests/test_lean_tools.py` (new)
- Skills: `agent-skills:api-and-interface-design` (the tool interface)
- Tier: 2
- Size: M
- Done 2026-12-06: `backend/lean/tools.py` (one `Toolbox`, a `Registry` of sources); top 8 of a 50-chunk pool, no score cutoff; `read_section` with a blank or wrong section lists the contents (replaces list_filings/list_sections). 23 tests; checked on the local DB.

### Task L.2: Figure tools: `get_financials`, `calculate_metric` with the formula library
- [x] `get_financials` takes everyday account words, maps them through the existing term data, returns figures with id, period, kind and basis
- [x] `calculate_metric`: a metric name (operating margin, debt ratio, growth, ...) or an expression; inputs fetched for the same period, kind and basis; Decimal math; returns result, formula and each input with its id
- Verify: `uv run pytest tests/test_lean_figures.py`
- Files: `backend/lean/`, `tests/test_lean_figures.py` (new)
- Skills: `agent-skills:api-and-interface-design`
- Tier: 1 (figures and formulas a score rests on)
- Size: M
- Done 2026-12-06: `backend/lean/figures.py` (10 metrics: margins, debt/current/equity ratio, growth, cagr; ROE/ROA left to expressions) and a restricted `ast` evaluator; `Toolbox.get_financials`/`calculate_metric` on 6a's `financials` and ledger. 60 tests. Doubt review found 5 holes (mixed-unit division, Decimal crashes, sourceless numbers, scaled ratios, minus sign hiding 자본잠식), all fixed and pinned; known limits: facts don't mix with statement figures (no basis), companies unchecked.

### Task L.3: The agent loop
- [x] `StateGraph`: model node (Claude Sonnet 5.5, ~300-word prompt, tools bound) and tools node, one conditional edge; step, cost and time caps in code; conversation memory through the existing checkpointer
- [x] New dependency `langchain-anthropic` (owner OK 2026-12-06)
- Verify: `uv run pytest tests/test_lean_agent.py` (fake model)
- Files: `backend/lean/agent.py`, `backend/lean/prompt.md`, `pyproject.toml`, `tests/test_lean_agent.py` (new)
- Skills: `langchain-build-agent` (explicit `StateGraph` per CLAUDE.md), `agent-skills:source-driven-development` (langchain-anthropic, LangGraph)
- Tier: 2 (owner, 2026-12-06)
- Size: M
- Done 2026-12-06: `backend/lean/agent.py` (2 nodes, 1 conditional edge; 12 steps, $0.50, 240 s, checked before each call, then one final call that may overshoot by one call) and `prompt.md` (349 words). 31 tests; one live Sonnet call $0.009. Simplified to Tier 2 by the owner after two doubt cycles; their first-cycle fixes kept (cache-write charge, tool errors, cut or refused replies).

### Task L.3a: The agent on `create_agent` (owner, 2026-12-06)
- [x] `agent.py` builds the agent with LangChain `create_agent` (Sonnet 5.5, the five tools, `prompt.md`) instead of the hand-built graph; step, cost and time limits as middleware (the standard model- and tool-call limits where they fit, small custom ones for cost and time), then one final answer with tools off; limits are bounds, not exact guarantees
- [x] Kept from L.3: the tool schemas, the prompt, the model settings (effort, prompt caching), memory of (question, answer) pairs only, every tool error returned to the model as text; the hand-built nodes, look-ahead and their tests removed
- [x] Standard pieces over hand-built ones: tracing through Langfuse's LangChain callback handler in the agent's config (only `backend/tracing.py`'s on/off flag kept, no hand-opened spans); cost from each reply's `usage_metadata` in the cost middleware, so `backend/lean/` no longer imports `backend/llm/call.py`
- [x] New dependency `langchain` (owner OK 2026-12-06)
- [x] Each tool defined once (owner, 2026-12-06): `lean_tools` builds LangChain tools per turn from the Toolbox's bound methods with the argument models in `tools.py` as strict `args_schema`; tool errors through the standard handling; the duplicate classes in `agent.py` deleted (sources as an artifact skipped: `calculate_metric` resolves `[ids]` through the shared registry)
- Verify: `uv run pytest tests/test_lean_agent.py` (fake model); one live question, its trace in Langfuse
- Files: `backend/lean/agent.py`, `pyproject.toml`, `tests/test_lean_agent.py`
- Skills: `langchain-build-agent`, `langfuse` (the callback handler), `agent-skills:source-driven-development` (`create_agent`, its middleware, the Langfuse handler)
- Tier: 2
- Size: M
- Done 2026-12-06: `create_agent` with `Limits` (steps, spend from `usage_metadata`, time, final call with `tool_choice` none, caching, memory pairs) plus the standard tool-call limit and tool-error middleware; tools run one at a time (`max_concurrency` 1: toolbox id counters aren't thread-safe). 28 agent tests, 2 tool tests; one live question $0.0095, its trace in Langfuse (session costs match).

### Task L.4: Number check and CLI
- [x] Every `[id]` was returned by a tool; every number is in a source its sentence cites or in a calculation result (display rounding allowed); one repair turn, then the sentence is cut and the answer says so (after the agent returns, or as `create_agent` middleware, whichever is simpler)
- [x] `python -m backend.lean "질문"` prints the answer, sources and the tool trace
- Verify: `uv run pytest tests/test_lean_check.py`
- Files: `backend/lean/check.py`, `backend/lean/__main__.py`, `tests/test_lean_check.py` (new)
- Skills: none beyond the `/build` pair
- Tier: 2 (owner, 2026-12-06)
- Size: S
- Done 2026-12-06: `backend/lean/check.py` (6a's amount readers and display-rounding match; table numbers at their "단위" line) in `Limits` middleware: repair turn keeps the tool results, cut in `after_agent`; CLI in `__main__.py`. 26 tests; 5 live questions $0.15: the repair fixed uncited numbers and numbers cited to the wrong row; known limit: numbers without a unit unchecked.

### Task L.5: Eval: `--system lean` and Ragas
- [x] A thin lean runner (`evals/lean.py`, new): runs the lean agent on the test set and probes, scores it with Ragas's current API (metrics from `ragas.metrics.collections`, scored per sample; the old `ragas.metrics` imports are deprecated; lean's LangChain messages converted to Ragas's own message classes for the agent metrics; all checked against the docs first), and keeps our gold-figure check and refusal scoring; the test set untouched. For the lean agent, Ragas **replaces** our own judge (`evals/judge.py`) rather than running beside it; `evals/answer.py` and the judge stay only for the 6a/6b baseline runs
- [x] New dependency `ragas` (owner OK 2026-12-06): faithfulness, factual correctness, context precision and recall, response relevancy, tool-call accuracy, agent goal accuracy; one run's cost measured before more
- [x] Results saved in the format `evals/compare.py` reads, so paired comparisons with intervals work across lean and baseline runs
- Verify: `uv run pytest tests/test_lean_eval.py`; one lean run in `evals/results/`
- Files: `evals/lean.py` (new), `pyproject.toml`, `tests/test_lean_eval.py` (new)
- Skills: `agent-skills:source-driven-development` (Ragas)
- Tier: 2 (owner, 2026-12-06)
- Size: M
- Done 2026-12-06: `evals/lean.py` (Ragas 0.4.4 collections on Haiku 5.5, our outcome and figure checks; owner: Haiku judge, tool-call accuracy dropped as the locked set has no gold tool calls) and a structured final reply in the agent (outcome, answer, ask-back candidates; owner) so refusals and ask-backs score. 6-question run: 6/6 outcome, agent $0.22, Ragas $0.036 for 4 graded (~$7 a full run). Surprise: the refusal and ask-back ran to the 12-step limit; ~830 lines, over the 600 bound.

### Task L.6: Lean vs today's agent
- [x] 3 runs each on the 64 Korean development questions with gold figures; mean and spread per metric; held-out closed (owner, 2026-12-06: 1 lean run, 3 of today's agent)
- [x] A section in `evals/results/README.md`
- Verify: the runs in `evals/results/`
- Skills: none beyond the `/build` pair
- Tier: 2 (owner, 2026-12-06)
- Size: S
- Done 2026-12-07: lean against today's agent on the 64 at `99c0cf9`: `number` 0.781 vs 0.854, −0.073 [−0.193, +0.031]; `outcome` 0.953 vs 0.859, +0.094 [+0.026, +0.172]; ~15× the cost. Fails the rule fixed in advance (`number` mean below). Surprise: 9 of lean's 14 figure misses had sentences cut by its own number check; `check.sentences()` gives a citation after a period to the next sentence (confirmed in rq-005, rq-007).

L.6a–L.6c fix what L.6's misses traced to (owner, 2026-12-07; causes in `evals/results/README.md`, Task L.6), then measure again before L.7. General fixes only, no tuning to single questions.

### Task L.6a: Lean fixes: citation placement, outcome after the cut, period rules, sourced numbers in calculations
- [x] `check.sentences()`: a run of `[ids]` that starts a piece after a sentence end belongs to the sentence before it (`…입니다. [id] 다음 문장…`; reproduced on rq-002, rq-005, rq-007)
- [x] The prompt asks for each sentence's citation before its period; one citation does not cover the sentences before it (qu-004's case; owner, 2026-12-07: the check stays strict)
- [x] Outcome set after the check: an answer with a cut sentence is at most partial
- [x] Prompt: no period named means the latest filed report; a span of years means each year in it (num-007, fu-006, my-002)
- [x] `calculate_metric`'s expression also takes a number copied with the id it came from (`2,034,565,352,256[20261116001828#95]`), checked in code against that source, refused naming the number when it isn't there; the formula library unchanged (owner, 2026-12-07; rq-002: last year's column is printed in this year's report, but the earlier report isn't in the corpus)
- [x] Lean eval records keep the cut sentences and each tool call's arguments
- Verify: `uv run pytest tests/test_lean_check.py tests/test_lean_tools.py tests/test_lean_eval.py`
- Files: `backend/lean/check.py`, `backend/lean/prompt.md`, `backend/lean/agent.py`, `backend/lean/tools.py`, `evals/lean.py`, their tests
- Size: M (under the 600-line bound; split off the calculator item if it grows)
- Done 2026-12-07: all six, and the repeated tool calls fixed at their cause (owner): the reply format bound beside usable tools set them off (62 of 96 sampled replies, 0 of 96 without), so the reply is now plain text and one small call labels its outcome. Live checks: no step-limit stop or repeated call (`evals/results/README.md`, Task L.6a).
- Surprise: the model follows a tool's hint only outside the data tags, so the tools now name the latest report there; num-007, fu-006 and my-002 right in 4 of 4 runs each.
- Known limits: a copied number's row, column and period aren't checked; the calculator can't divide 원 by 명 (num-005).

### Task L.6b: Figure scorer: unit in brackets, one rounding
- [x] `figure_matched` reads a number followed by a bracketed unit (`117(단위: 백만원)`, `631,573 (단위: 백만원)`; num-005, un-006)
- [x] A shown value matches when it is within half a unit of the gold value at the gold's precision (47.25% against 47.2%: cmp-015, missed by both agents); a test pins that a wrong value still fails
- [x] Every saved answer run L.6 reads (today's agent's three, lean's one) rescored the same way, before and after listed; the test set untouched
- Verify: `uv run pytest tests/test_answer_eval.py`; the rescored runs in `evals/results/`
- Files: `evals/answer.py`, `evals/lean.py` (if its rescore needs it), `tests/test_answer_eval.py`
- Size: S
- Done 2026-12-07: both scorer fixes; L.6's four runs rescored: today's agent 0.854 → 0.870 (mean of 3), lean 0.781 → 0.812, paired −0.057 [−0.172, +0.042]; L.6's read unchanged (`evals/results/README.md`, Task L.6b).
- Surprise: `rescore` never re-read answers, and today's agent's saved text includes its source list, so it now reads the claims only. un-006 stays a miss: its second gold figure isn't in the answer.

### Task L.6c: Lean measured again
- [x] Lean on the same 64 questions after L.6a–L.6b, paired with L.6's three runs of today's agent (rescored at L.6b); cut sentences and step-limit stops read from the new records; whether the 12-step limit should move, from that read
- [x] A short section in `evals/results/README.md` under L.6's
- Verify: the run in `evals/results/`
- Size: S
- Done 2026-12-07: `number` 0.875 vs today's 0.870, +0.005 [−0.089, +0.089]; `outcome` 0.812 vs 0.859, −0.047 [−0.156, +0.057]; no step-limit stop (max 7 steps), so 12 stays; $0.031 a question, was $0.049 (`evals/results/README.md`, Task L.6c).
- Surprise: all 16 cut sentences simply lack a citation, and they account for 9 of the 12 outcome misses. Not fixed here.

### Task L.6d: Uncited sentences repaired, not cut (owner, 2026-12-07)
- [x] The repair note names, for each failing number, the tool results that show it (at most three, the answer's own sources first), says an [id] in a later sentence doesn't count, and asks for every other sentence to be copied as it is
- [x] The check itself stays as strict: a sentence's numbers need their own citation, and a test pins it
- [x] Live check before and after on L.6c's 9 cut answers, and after on questions outside the 64
- Verify: `uv run pytest tests/test_lean_check.py`
- Files: `backend/lean/check.py`, `tests/test_lean_check.py`
- Size: S
- Done 2026-12-07: on the 9 questions, 2 runs each, answers with a cut went from 10 of 18 to 1 of 18; 0 cuts on 13 questions outside the 64 (`evals/results/README.md`, Task L.6d). The 64 not run again.
- Surprise: the old repair turn could break sentences that had passed (my-005), since it rewrote the whole answer.

### Task L.6e: English questions answered in English (owner, 2026-12-07)
- [x] An English question (no Hangul in this turn's question) gets a closing system-prompt line to answer in English, through LangChain's `dynamic_prompt`; a Korean question's prompt is unchanged
- [x] The number check and its "removed" line use the question's language, not any Hangul in the answer
- [x] Live check on the 16 English development questions
- Verify: `uv run pytest tests/test_lean_agent.py tests/test_lean_check.py`
- Files: `backend/lean/agent.py`, `backend/lean/check.py`, their tests
- Size: S
- Done 2026-12-07: 32 of 32 answers in English over 2 runs (6 of 13 before); details in `evals/results/README.md`, Task L.6e.
- Known limits: a question that mixes in any Hangul counts as Korean (fixed in L.10a); the English reader can take a year for a headcount ("2024 recipients are probably employees").

### Task L.6f: Company-wide average pay (owner, 2026-12-07)
- [x] `get_report_facts` points from the employee facts to the report's table that prints the company-wide 1인평균 급여액, outside the data tag
- [x] One live check (owner: one only)
- Verify: `uv run pytest tests/test_lean_tools.py`
- Files: `backend/lean/tools.py`, `tests/test_lean_tools.py`
- Size: XS
- Done 2026-12-07: cmp-007 right in its one live run, both averages cited (`evals/results/README.md`, Task L.6f).
- Surprise: the calculator's refusal to divide 원 by 명 was right to keep; pay over year-end headcount isn't the printed average (NC: 109 against 117백만원).

### Task L.7: Bookkeeping for v1 and v2 (owner, together)
- [x] One ADR for the two-pipeline framing (owner, 2026-12-07): v1 (6a pipeline mode) and v2 (the lean agent) on one foundation, compared on our evals and Ragas with no winner declared; reports v2 only; the staged agent leaves the story, its code kept. It supersedes ADR 0014 (one agentic system instead of v1 + v2) and amends ADR 0035 (6b must beat 6a) and ADR 0060 (A10's keep rule); those, ADR 0069 (lead-following set) and the 6b component ADRs change status lines only
- [x] SPEC (architecture, §2: A10 becomes a reported v2 − v1 comparison with intervals, not a bar; build order) and CLAUDE.md (architecture, build order, the agent rule) rewritten for v1 and v2; `docs/DECISIONS.md` lines updated
- [x] The superseded 6b tasks (6b.10a–6b.10c, 6b.14–6b.18, checkpoints 6b-C and the old 6b) moved to `tasks/done.md` as superseded; 6b.3b stays deferred
- [x] The same ADR records the framework-first rule (owner, 2026-12-07; now at the top of CLAUDE.md) and what it changed: memory tables made by LangGraph's `setup()` and no scheduled cleanup for now (amends ADR 0045), no separate ask for a framework's own packages, Langfuse features allowed, process tiers and the fresh-session task cap dropped (ADR 0062 and 0074 status lines), docs-lint format rules and the coverage ratchet dropped. It also records why v2 stays on `create_agent`, not Deep Agents (owner, 2026-12-07): Q&A needs few tool calls, Deep Agents' extras add steps and cost and are harder to cap and measure; reports try `TodoListMiddleware` first (L.9)
- [x] `backend/agent/` stays: v1 is its pipeline mode
- Verify: `scripts/check.sh task` (docs lint)
- Files: `docs/adr/*` (new + status lines), `docs/DECISIONS.md`, `SPEC.md`, `CLAUDE.md`, `tasks/todo.md`, `tasks/done.md`
- Skills: `agent-skills:documentation-and-adrs`
- Depends on: L.6f · Size: M (docs only)
- Done 2026-12-07: ADR 0078; SPEC, CLAUDE.md, README and the plan tell the v1/v2 story; ten superseded sections moved to `tasks/done.md`. No code changed.
- Reviewed by the owner 2026-12-07, A9's split included (v1 keeps its bar, v2 reported).

### Task L.9: v2 report mode
- [x] `answer(..., mode="report")` on the same agent: a report schema (title, sections of cited sentences, what couldn't be found) filled by a separate structured-output call after the research, never `create_agent`'s `response_format` beside usable tools (it brings back L.6a's repeated calls), report-mode caps in code (more steps, time and cost, still bounds), the number check on every section
- [x] A key-figures table (owner, 2026-12-07): the model names each row and picks its figures by id; code fills the values, places them by period and refuses a row that mixes basis or kind (3개월, 누적, 기말)
- [x] `TodoListMiddleware` (LangChain's, not Deep Agents) tried on a few reports and kept only if it helps; a LangGraph fan-out per section only if one run can't finish a report within its caps
- [x] `python -m backend.lean --report "<request>"` prints the report, its sources and the tool trace
- Verify: `uv run pytest tests/test_lean_report.py` (new)
- Files: `backend/lean/agent.py`, `backend/lean/report.py` (new), `backend/lean/prompt.md` (or a report prompt beside it), `backend/lean/__main__.py`, `tests/test_lean_report.py` (new)
- Skills: `langchain-build-agent`, `agent-skills:source-driven-development` (`with_structured_output`, `TodoListMiddleware`), `agent-skills:api-and-interface-design` (the report schema the API and UI read)
- Depends on: L.7 · Size: M
- Done 2026-12-07: `backend/lean/report.py` and `report.md`; research ends in notes, one call with no tools writes the report, code fills the table and checks every part (one repair, then left out). Live on three requests: 22–34 s, $0.07–0.22, 2–4 model calls before the writing, nothing cut; LG asks back, 애플 refuses.
- `TodoListMiddleware` not kept (one run each on the three: same sections, gaps equal or more, cost up on two); no fan-out, no run came near a limit. Known limits: "not found" can still list something the request didn't ask for (then `partial`); a row's name is the model's.

### Task L.10: Report set and its scoring
- [x] A handful of report requests (company and period), written once and not edited to raise scores, beside the locked test set (untouched)
- [x] Scored with what we already have: Ragas faithfulness and relevancy, citations stored, sentences cut by the number check, key figures matched against structured data
- [x] One run of the set in `evals/results/` with its cost
- Verify: `uv run pytest tests/test_lean_report_eval.py`; the run in `evals/results/`
- Files: `evals/report_set.jsonl` (new), `evals/lean_reports.py` (new), `evals/lean.py`, `tests/test_lean_report_eval.py` (new)
- Depends on: L.9 · Size: S
- Done 2026-12-07: 8 requests locked before the run (its own commit, so the run is on a clean one); `evals/lean_reports.py`. One run, $0.83: gold figures 40 of 40, citations 71 of 71, faithfulness 0.975, outcome 3 of 8.
- Found by reading: complete reports labelled `partial` for gaps nobody asked about, and a Korean report for an English request that names its company in Hangul (`evals/results/README.md`). Not fixed here.

### Task L.10a: The two report problems L.10 found (owner, 2026-12-07)
- [x] The reply language follows the request's sentence, not any Hangul in it (an English request may name its company in Korean), for answers and reports; `text_language` stays as it is for the reranker's cutoffs
- [x] "Not found" holds only what the request asks for: each item quotes the request's words and code checks the quote; a failing item gets the report's one repair, then is removed and counted, so the report stays a partial
- [x] The report eval scores the language; tuned on new requests, then the locked eight run once more, unchanged
- Verify: `uv run pytest tests/test_lean_agent.py tests/test_lean_report.py tests/test_lean_report_eval.py`; the run in `evals/results/`
- Files: `backend/lean/agent.py`, `backend/lean/report.py`, `backend/lean/report.md`, `evals/lean_reports.py`, their tests
- Depends on: L.10 · Size: S
- Done 2026-12-07: both fixed; the locked eight rerun at `ee2b240`: outcome 8 of 8 (was 3), language 8 of 8, gold figures still 40 of 40 (`evals/results/README.md`). The eight had been read before the fixes, so this isn't a score on unseen requests. Known limit: a Korean question quoting a long English sentence reads as English.

### Task L.11: Conversation memory in Postgres, v2 first (replaces 6b.14)
- Scope (owner, 2026-12-07): v2 only for now; v1 moves to the same store when its work resumes
- [x] `langgraph-checkpoint-postgres`'s `PostgresSaver` behind `open_checkpointer()` (`new_checkpointer()` stays the in-memory one), for v2's agent, keyed by thread id, in a store v1's graph can share later; its tables made by its own `setup()` in a schema the API doesn't expose; the serializer allowlist kept
- [x] v2's `turn` state (this turn's messages, tool results included) kept out of checkpoints: today it is saved with the thread, against SPEC's "filing text never enters a checkpoint" (found in L.9)
- [x] A follow-up resumes on the same thread after a process restart, for v2 (tested)
- Verify: `uv run pytest -m integration tests/test_memory.py`
- Files: `backend/memory/checkpointer.py`, `backend/lean/agent.py`, `backend/lean/__main__.py` (`--thread`), `pyproject.toml`, `tests/test_memory.py`, `tests/test_lean_agent.py`
- Skills: `agent-skills:source-driven-development` (LangGraph Postgres saver)
- Depends on: L.7 · Size: S
- Done 2026-12-07: v2's threads live in Postgres (schema `langgraph`); a live follow-up ("그럼 2024년은?") resumed in a second process. Surprise: LangGraph also saves a turn that crashes midway, filing text included, so `answer` now puts the thread back. Needs a direct or session-mode database URL, not a transaction-mode pooler (step 7).

### Task L.12: FastAPI with streaming, v2 first (replaces 6b.16)
- Scope (owner, 2026-12-07): v2 only for now; v1 joins the same endpoint (`pipeline: "v1"`, its `interrupt` resumed for an ask-back) when its work resumes
- [x] FastAPI and a server. `POST` a question with a thread id, `pipeline` (`v2`) and `mode` (`answer` or `report`): each step streamed as server-sent events from LangGraph's own `stream` (updates; not messages, so no figure is on screen before the number check), then the answer or report, citations and outcome
- [x] Ask-back: v2's ask-back is its reply, and the user's answer is the next turn on the same thread
- [x] Cancelled when the client disconnects, with no further model calls (tested). Inputs validated (length, thread id, pipeline, mode). Errors sent as typed events without internals. Time to first event measured (A8)
- [x] The event contract written down for step 7's UI; tests with the test client
- Verify: `uv run pytest tests/test_api.py` (new)
- Files: `backend/api/app.py` (new), `backend/api/events.py` (new), `backend/lean/agent.py` (`stream_answer`), `backend/lean/live.py` (new), `pyproject.toml`, `tests/test_api.py` (new)
- Skills: `agent-skills:api-and-interface-design` (FastAPI endpoints), `agent-skills:source-driven-development` (FastAPI streaming, LangGraph streaming), `agent-skills:security-and-hardening` (user input), `agent-skills:observability-and-instrumentation`
- Depends on: L.11 · Size: M
- Done 2026-12-07: `POST /ask` streams v2's steps, then one `result` or `error`; a client that leaves stops the agent before its next step. Live (3 questions, local): first event under 0.1 s, first tool step 1.9 and 2.2 s for a figure question, 4.7 s for a report, so A8's 2 s is borderline if it means the first tool step.

### Task L.13: Guardrails and request logging, v2 first (replaces 6b.17)
- Scope (owner, 2026-12-07): v2 only for now; v1's spend joins the same daily cap when it joins the endpoint
- [x] A rate limit per client and a daily cost cap (it refuses with a clear message and resets daily), on top of the per-question caps. No route triggers ingestion. A standard rate-limit library if one fits
- [x] A structured log line and an error report per request. A Langfuse trace per question with the thread as its session and the pipeline recorded. No keys or internals in logs, events or traces
- [x] Tests: the limit hit, the cap hit, a log and a trace checked for secrets
- Verify: `uv run pytest tests/test_api.py tests/test_guardrails.py` (new)
- Files: `backend/api/guardrails.py` (new), `backend/api/logs.py` (new), `backend/lean/agent.py`, `backend/api/app.py`, `backend/tracing.py`, `tests/test_guardrails.py` (new)
- Skills: `agent-skills:security-and-hardening` (rate limits, input handling), `agent-skills:observability-and-instrumentation`, `agent-skills:source-driven-development` (the limiter), `langfuse`
- Depends on: L.12 · Size: S
- Done 2026-12-07: 5 questions a minute and 50 a day per visitor, $3 a day in all (both settings); the cap's count matched the agent's own cost on a live answer and report ($0.101). Surprise: Langfuse's LangChain handler sent errors' full text to its cloud; it now gets the type name only. Counts reset when the process restarts.

### Task L.14: Docker image for the API, v2 first (replaces 6b.18)
- Scope (owner, 2026-12-07): v2 only for now; v1's question is checked in the image when it joins the endpoint
- [x] A Dockerfile (uv, a non-root user, no secrets in the image, `.dockerignore`) that serves the API against the local stack, with a health check. Where BGE-M3 runs stays a setting, decided at step 7
- Verify: `docker build`, then the health check and one v2 question against the local stack
- Files: `Dockerfile`, `.dockerignore`, `backend/api/app.py` (health route), `backend/api/logs.py`, `pyproject.toml` (CPU torch on Linux), `tests/test_guardrails.py`
- Skills: `agent-skills:security-and-hardening` (image contents), `agent-skills:source-driven-development` (uv in Docker), `agent-skills:observability-and-instrumentation`
- Depends on: L.13 · Size: S
- Done 2026-12-07: the API runs in Docker as a non-root user, 647 MB compressed (2.9 GB on disk) with no keys or weights inside; a live v2 question took 13 s and $0.04, with 2.2 GB of memory in use. Surprise: PyPI's Linux torch brings CUDA, so Linux now gets the CPU build. BGE-M3 loads in the API's process from a mounted volume; a hosted endpoint would need code (step 7).

### Quick v2 check before the UI (owner, 2026-12-07; not checkpoint 6b, which waits for v1)
- Done 2026-12-07 on `6fa7723`: 2,897 unit and 75 database tests pass; five live questions through the Docker image (figure, follow-up, refusal, English, report) ended as they should. `scripts/check.sh full` failed only on `diskcache` (through Ragas), a known vulnerability with no fix; the owner OK'd a 90-day exception (`CONSTRAINTS.md` E1).
- Found: `calculate_metric` refuses a plain difference between two years (97.15조 − 66.19조, or two margins), by a rule in `_like_for_like` (`backend/lean/figures.py`), so answers said they couldn't compute it. Fixed the same day (owner): `[a] - [b]` of one company's same figure in two periods, or of two margins (in %p), runs on `calculate`'s `difference`; every other mix of periods is still refused. Checked live on three questions; the eval sets not run again.

---

## Build step 6b: The staged agent (ADR 0035)

The staged agent's record, kept as written (ADR 0078). Its open tasks were superseded by the lean track above and sit in `tasks/done.md`; 6b.3b stays deferred.

Planned 2026-12-02 (`/agent-skills:plan` with `planning-and-task-breakdown`), revised the same day after a fresh-context review (11 findings, all taken), on branch `step6b/agent`. The agent must beat the 6a pipeline on comparison and multi-year questions (A10), and every component stays only if it earns its place on the same questions.

Order:
1. The chunk fix first.
2. The rules that judge the agent and the spending plan, fixed before anyone reads a per-question result on the new chunks.
3. 6a measured again on those chunks.
4. The riskiest new pieces: tool calling through our model-call layer, run concurrently, and search that can take parallel loops.
5. The simple route end to end, with a go/no-go at checkpoint 6b-B.
6. The complex route and the extra tools.
7. Serving.

Headroom, from 6a's runs (`evals/results/README.md`): 64 of 78 misses were generation or verification, 14 search. On the 34 comparison and multi-year development questions the judge marked 21 correct, and 24 with the gold evidence. So A10 has to come mostly from planning and focused research per sub-question, not search alone.

Probe judging half: never read before checkpoint 6b (ADR 0055 decision 9). ADRs are numbered when written. Test files marked (new) don't exist yet.

```
6b.0 chunk fix ─ 6b.1 A10 + keep rules ADR ─ 6b.2 roles, caps, budget ADR ─ 6b.3 re-chunk + 6a rerun ─ CP A
   ─ 6b.3a passage-number ADR + generate fixes + drop topics ─ 6b.4 tool use, concurrent ─ 6b.5 search for parallel loops ─ 6b.6 tools ─ 6b.7 agent mode + eval format
   ─ 6b.8 research loop (simple route) ─ 6b.9 evidence check + retry ─ CP B (go/no-go)
   ─ 6b.11 router + planner + Send ─ 6b.12 browsing tools ─ 6b.12a comparison citations + calculate ─ 6b.13 get_table ─ 6b.14 Postgres memory ─ 6b.15 ask_user ─ CP C
   ─ 6b.16 FastAPI streaming ─ 6b.17 guardrails ─ 6b.18 Docker ─ checkpoint 6b
alongside 6b.4–6b.9: 6b.10 structured report facts (decided by CP B; build tasks before CP C only if adopted)
after CP B: 6b.10a lead-following set ADR + scan ─ 6b.10b set written and locked (owner) ─ 6b.10c eval code; read at checkpoint 6b and step 7
```

### Task 6b.0: Tables keep their notes and bracketed titles (chunker)
- [x] The draft note and failing tests from worktree `keen-goldwasser-050128` (`research/findings/chunker-table-context.md`, `tests/test_chunker_table_context.py`) brought onto this branch; its rules 1 (a notes-only table joins its table) and 2 (a bracketed title reaches its table past short title lines) in the chunker make them pass; rule 3 (text `※` paragraphs) stays out
- [x] ADR amending ADR 0032 (0032 changes its status line and `docs/DECISIONS.md` line only), SPEC §10.1's chunker line; a doubt review of the two rules before any re-chunk, findings in the ADR
- [x] A dry re-chunk of the 486 stored filings from `data/raw/` matches the note (151,413 → 150,639 chunks, 1,120 new texts, no chunk over 3,000 characters, 0 locked-set quotes lost), or each difference is explained
- Verify: `uv run pytest tests/test_chunker_table_context.py tests/test_chunker.py`; docs lint
- Files: `backend/ingest/chunker.py`, `tests/test_chunker_table_context.py`, the findings note, `docs/adr/*` (new), `docs/DECISIONS.md`, `SPEC.md`
- Skills: `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (a corpus change every score sits on)
- Depends on: checkpoint 6a · Size: M
- Done 2026-12-02: ADR 0059. Three doubt cycles changed the draft: notes capped at 300 each, titles move even after a table, only headings ride above a moved title (narrowed by the owner after cycle 3). Dry run: 150,844 chunks (−569), 1,305 new texts, 0 quotes lost; draft counts differ, ADR explains. Limits: ~44 titles miss their table.

### Task 6b.1: A10 and the component keep rules, fixed before any result is read
- [x] ADR, A10:
  - the measure: the judge's correctness verdict, the expected outcome, or both;
  - the questions: the 30 Korean comparison and multi-year development questions, with the 4 English duplicates reported apart (they move with their originals);
  - repeat runs per arm, fixed in advance, and the smallest gain that design can detect;
  - the baseline: a pipeline-mode run on the same commit as the agent run, with changes to shared nodes (generate, verify) applying to both modes and cutoffs kept per mode;
  - what an oracle run means for an agent that browses;
  - that A10 is in-sample (the agent is tuned on these questions), so step 7's held-out run adds a paired agent-vs-6a read on its comparison and multi-year questions, and pipeline mode is kept for it;
  - what happens on a miss: ADR 0035 says simplify until it beats 6a; the ADR says what happens if that ends back at 6a
- [x] The keep rule for each component (router + planner, evidence check + retry, section tools, `get_table` and its labelled render, loop ask-back, report facts if adopted): on which questions, against what (6a or the agent without it), and the guard on everything else (A3, A4, confidently wrong, cost p95, latency); probe tuning half only before checkpoint 6b
- [x] Doubt review, findings in the ADR; SPEC §2's A10 line and `evals/README.md` point to it; accepted by the owner before 6b.3's runs are read
- Verify: docs lint
- Files: `docs/adr/*` (new), `docs/DECISIONS.md`, `SPEC.md`, `evals/README.md`
- Skills: `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (eval and scoring design)
- Depends on: none · Size: S
- Done 2026-12-02: ADR 0060 (accepted). A10 on judge correctness, 5 runs per arm vs. same-commit pipeline; keep reads leave-one-out before A10. Three doubt cycles, 34 findings. Surprise: likely gain ≈ the smallest detectable gain; 6b.2 must price the runs.

### Task 6b.2: Agent roles, models, caps and the step's spending plan
- [x] ADR, roles: a model, a fallback (ADR 0029) and a deadline for each new role: the research loop (tool calling), the router's unclear cases, the planner, the evidence grader, the best-effort write-up. Tool calling on Anthropic and on the OpenAI fallback is checked against current docs
- [x] ADR, caps: all in code:
  - steps per loop, loops per question, retries ≤ 2, time and cost per question, an explicit `recursion_limit`;
  - a shared spend budget that reserves before each parallel call (review 6a-A);
  - Voyage tokens counted in it and in the run record;
  - ADR 0044's caps and A9 (ADR 0057) restated for the agent, with the owner's OK
- [x] The spending plan:
  - a table of every planned run in 6b against what's left of the month (Anthropic $25, Voyage free allowance + $2);
  - rerank results cached on disk per (query, pool) so repeat runs are free;
  - judge verdicts cached for unchanged (question, answer) pairs;
  - Voyage pacing in process for parallel loops, amending ADR 0048 decision 4;
  - the owner checks both consoles' usage before 6b.3;
  - doubt review, findings in the ADR; SPEC §10.3 updated
- Verify: docs lint
- Files: `docs/adr/*` (new), `docs/DECISIONS.md`, `SPEC.md`
- Skills: `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (choosing a model, agent caps), `agent-skills:source-driven-development` (Anthropic and OpenAI tool use, LangGraph `Send`, Voyage limits), `claude-api`
- Depends on: none (alongside 6b.0–6b.1) · Size: S
- Done 2026-12-02: ADR 0061 (accepted). Haiku 5.5 for every new role, fallback restarts a loop; reserve-before-call budget; Voyage paced. Plan: ~$69 Anthropic, ~637M Voyage tokens; limits raised (Jan $65, Voyage $30). Surprise: Voyage's free tokens are one-time.

### Task 6b.3: Re-chunk the stored filings; 6a measured again
- [x] An ingest mode that re-chunks only the stored filings from `data/raw/` with no DART list calls, so no new or corrected filing enters. Then:
  - the database is backed up first;
  - the set of stored `rcept_no` is unchanged after the run;
  - changed chunks are re-embedded, every chunk has a vector, and the counts go in the done note
- [x] The locked sets and `evals/corpus_snapshot.json` stay unchanged; any edit needed stops for the owner's OK. Checks after the re-chunk:
  - `tests/test_testset_quotes.py` (integration) passes;
  - the figure-map eval is rerun;
  - the results README notes that runs before the re-chunk can't be rescored or re-judged on the new chunks (citations key on `rcept_no#chunk_index`)
- [x] 6a measured again on the new chunks:
  - the retrieval target rows (3ps-rq, 6a-rr) as new rows in `rows.json`, the old ones labelled "before";
  - ADR 0055's cutoff rule rerun on its tuning data; if the values move, a new ADR, since the judging half was already read (ADR 0055 decision 9);
  - the answer runs, normal and oracle (tuning probes only), paired against the 045256d runs
- [x] Before those answer runs, the answer eval records every verify drop in full: the claim text, the drop reason and stage, and the cited ids. Old runs still load. Today only counts are kept, so whether a drop was right can't be read (side review of 6a's runs, 2026-12-02: verify dropped a claim in 23 of 68 answerable misses, 5 of them on A10's 30 questions)
- Verify: `uv run pytest -m integration tests/test_testset_quotes.py`; `uv run python -m evals.report --check`; the runs in `evals/results/`
- Files: `backend/ingest/__main__.py`, `backend/ingest/store.py`, `evals/answer.py`, tests, `evals/results/rows.json`, `evals/results/README.md`
- Skills: `supabase`, `supabase-postgres-best-practices` (backup, bulk reload), `agent-skills:observability-and-instrumentation` (unattended ingest), `agent-skills:doubt-driven-development` (deletes and rewrites chunks)
- Tier: 1 (rewrites stored chunks; scores rest on it)
- Depends on: 6b.0, 6b.1, 6b.2 · Size: M (long runs)
- Done 2026-12-03: backed up (`local-20261202.dump`), then `--rechunk`: 486 filings, receipts and 41,509 financial lines unchanged, 151,413 → 150,844 chunks (ADR 0059's count), 1,283 re-embedded, 0 without a vector. Quotes and figure map unchanged; retrieval rows unchanged except fu-006-en (rank 10 → 11). Answer runs inside noise against 045256d (normal outcome +0.014, oracle +0.029); 35 verify drops now logged in full.
- Cutoff rule rerun: ko 0.6666 → 0.6669, en 0.649 → 0.6489, same kept counts, under the 0.001 margin; The owner recorded it as noise, so `CUTOFFS` is unchanged and there is no new ADR. Surprise: a test called `main --rechunk` unstubbed and rewrote part of the real DB before it was stopped (the full run redid it); the test now patches `store.connect` and `--no-embed` is refused. One doubt cycle (drop ids recorded as written, not folded; `stored_filings` filter removed).

### Checkpoint 6b-A: rules before code
- [x] The owner approves the 6b.1 and 6b.2 ADRs and reads 6b.3's results on the new chunks; no agent code has run on the eval sets
- Passed 2026-12-03: the owner approved, after 6b.3's results (cutoff move recorded as noise).

### Task 6b.3a: Passage-number ADR; generate claims no gap the evidence covers; the dropped-claim line names its topic (shared node)
Shared by both modes, so A10 stays fair (ADR 0060 decision 4). Cause, from reading 6a's runs and `backend/agent/prompts/generate.md`: a calculation's inputs may only be figure ids from `get_financials` ("Never a passage id"). So a number printed in a text table (headcount, shares, dividends per share, business-section figures) can be cited but never used in a difference or growth rate. my-002 had all three headcounts and could only say it couldn't compute; the model followed the rules. The owner split the build into 6b.3b (2026-12-03): code reads three standard DART tables into figures.
- [x] ADR 0063 amending ADR 0050: code reads three standard DART form tables (직원 등 현황, 주식의 총수 현황, 주요배당지표) into figures with code-built period, kind, unit and basis; nothing else from passages enters a calculation. Doubt review (3 cycles max), findings in the ADR; the owner's OK before 6b.3b's code
- [x] Generate:
  - doesn't state "not in the evidence" for a fact its passages hold (text-004, nt-np1);
  - answers every side of a comparison it has evidence for, and a comparing claim cites every side (my-008, cmp-009, my-010)
- [x] Verify's dropped-claim line names the companies and periods each dropped claim was about (ADR 0064, read from its text by code, no model text), instead of only the generic "일부 내용은 공시로 확인되지 않아 답변에서 제외했습니다" (cmp-009, my-008, my-010, num-001)
- [x] Tests: the dropped-claim line (ADR 0064's list: companies and periods from the claim text, a wrong citation, merging, over 3, no company, a refusal, the not-covered line kept)
- [x] One paired answer run against 6b.3's runs, in pipeline mode (agent mode comes at 6b.7): normal and oracle, development set plus probe tuning half.
  - A3, A4 and confidently wrong mustn't worsen (ADR 0060 decision 9's bounds).
  - The drop log shows whether verify removes the new comparison claims
- Done 2026-12-03: ADR 0063 (code reads three DART forms) accepted after three doubt cycles, build deferred as 6b.3b; generate comparison rules and ADR 0064's drop line landed. Runs inside noise; guards pass (oracle wrong 9 → 12 once, pooled 9.0). Surprise: verify drops unsourced `제N기` labels and misread 백만원 in par-003. The oracle rerun ran the judging half by mistake; stripped (owner).
- Verify: `uv run pytest tests/test_generate.py tests/test_verify.py`; docs lint; the runs in `evals/results/`
- Files: `docs/adr/0063-*`, `docs/adr/0064-*`, `docs/DECISIONS.md`, `SPEC.md`, `backend/agent/prompts/generate.md`, `backend/agent/prompts/verify.md`, `backend/agent/verify.py`, tests, `evals/results/README.md`
- Skills: `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (number-check logic, answer/partial/refuse), `claude-api` (prompt changes)
- Tier: 1 (answer/partial/refuse logic, number claims)
- Depends on: checkpoint 6b-A, 6b.3's drop log · Size: M

### Task 6b.3b: Figures read by code from three standard DART tables (ADR 0063) (deferred)
Readers superseded by ADR 0068 (6b.10d–e); decision 9 is kept there. Deferred by the owner (2026-12-03): 3 of 158 questions are missed for a calculation from a text table, against 35 misses with other causes (`tasks/plan.md`). Not on the path to 6b.8.
- [ ] Readers under ADR 0063: 직원 등 현황 (the company total only; skipped unless rows are 남/여, unique and add up), 주식의 총수 현황 (Ⅳ, Ⅴ, Ⅵ from 합계; skipped unless Ⅳ − Ⅴ = Ⅵ), 주요배당지표 (현금배당금총액; skipped unless the 기수 or year columns count down); `정정 전` copies and continuation chunks skipped; period from a period-end 기준일 or the dividend columns; the later filing wins when two disagree
- [ ] gather adds each read cell as a figure (id `<passage id>:<cell key>`, label, period, kind, unit, basis built in code) listed in `<figures>` and citing its passage; `명` as a dimension in display, `calculate` and the number check (a 명 or 주 amount in a claim citing a read passage must match its figures, never passed to the model)
- [ ] Tests on the reviewed chunks (ADR 0063 Consequences) and my-002; a findings note counting the form tables each reader takes and skips across the corpus
- [ ] One paired answer run against 6b.3a's runs (normal and oracle, development plus probe tuning): A3, A4 and confidently wrong mustn't worsen; the drop log counts claims on the new figures that verify removed
- [x] Done before any agent tuning or keep read (6b.8 on), or deferred with the deferral in `tasks/plan.md` (deferred, 2026-12-03). Cutoff drops before generate (text-004 answered only with the gold passages) are left to 6b.8's research loop and 6b.12's `read_section`
- Verify: `uv run pytest tests/test_forms.py tests/test_calculate.py tests/test_generate.py tests/test_verify.py`; docs lint; the runs in `evals/results/`
- Files: `backend/agent/forms.py` (new), `backend/agent/calculate.py`, `backend/agent/generate.py`, `backend/agent/verify.py`, `backend/agent/prompts/*`, tests, `SPEC.md`, `evals/results/README.md`
- Skills: `agent-skills:doubt-driven-development` (number-check logic), `agent-skills:api-and-interface-design` (the figure ids and fields calculate and verify depend on)
- Tier: 1 (number claims)
- Depends on: 6b.3a, the owner's OK on ADR 0063 · Size: L

### Task 6b.4: Tool use in the model-call layer, safe under parallel calls
- [x] Tool calling:
  - `backend/llm/` runs a tool-calling turn on Anthropic and on the OpenAI fallback from one tool definition (Pydantic inputs → each provider's schema);
  - the same deadlines, retries, fallback, budget and run record as structured calls;
  - tool definitions sit in the cached fixed part, in a fixed order
- [x] Every tool input the model sends is validated in code before it runs; an invalid one goes back to the model as a tool error and is counted
- [x] Concurrency, as 6b.2 decides (sync clients with a lock, or async):
  - the budget reserves before a call starts and is charged safely from parallel branches;
  - a call in flight can be cut off when the question is cancelled;
  - tests on recorded responses from both providers (one tool call, parallel calls, a text ending, a refusal, an invalid input) and on concurrent charging
- Done 2026-12-03: `backend/llm/tools.py` (one `Tool` → both strict schemas, inputs checked in code, whole-loop fallback) on `call`'s engine; every try reserves its worst case first (1,224 chars reserved vs 743 tokens billed live) and `Budget.cancel()` stops the next try (in flight runs to its deadline, ADR 0061). Live Haiku and gpt-5-mini replies recorded (gpt-5-mini added at 6b.5). Surprise: OpenAI has no credit, and its 429 `credit_balance_exhausted` was retried; now a stop.
- Verify: `uv run pytest tests/test_llm_tools.py tests/test_llm.py`
- Files: `backend/llm/call.py`, `backend/llm/tools.py` (new), `backend/llm/settings.py`, `tests/test_llm_tools.py` (new), `tests/test_llm.py`
- Skills: `claude-api`, `agent-skills:source-driven-development` (both SDKs' tool use), `agent-skills:api-and-interface-design` (tool definitions), `agent-skills:security-and-hardening` (model-written tool inputs)
- Tier: 2 (interface, tests pin it; its security checks on model-written inputs are Tier 1 if they change a rule)
- Depends on: checkpoint 6b-A · Size: M

### Task 6b.5: Search ready for parallel loops
- [x] Rerank results cached on disk per (query, pool), and Voyage calls paced in process across parallel loops (6b.2's ADR); Voyage tokens charged to the shared budget
- [x] Hybrid search falls back to keyword only when vector search fails, flagged and logged (left for 6b at task 6a.4)
- [x] Tests: cache hit and miss, pacing under concurrent calls, the fallback
- Done 2026-12-03: `CachedReranker` (disk, content-keyed) and one `Pacer` at 80% of Voyage's limits, settled on Voyage's count (live: 126 tokens, the repeat 0 from disk); tokens go to `Budget` (1M per question). From ADR 0061 too: `encode` under one lock; on the owner's OK, `psycopg-pool` (`store.open_pool()`, one connection per search; the evals keep `OneConnection` until 6b.7). Prep: real gpt-5-mini tool replies recorded.
- Verify: `uv run pytest tests/test_rerank.py tests/test_hybrid.py`
- Files: `backend/search/rerank.py`, `backend/search/hybrid.py`, `backend/agent/retrieve.py`, `backend/search/embed.py`, `backend/llm/call.py`, `backend/agent/graph.py`, `evals/answer.py`, tests
- Skills: `agent-skills:performance-optimization` (pacing, cache), `agent-skills:observability-and-instrumentation` (fallback flags), `agent-skills:source-driven-development` (Voyage limits)
- Tier: 2 (caching and pacing; tests pin them)
- Depends on: 6b.4 · Size: S

### Task 6b.6: Research tools over what 6a built
- [x] `search_filings`, `get_financials` and `calculate` as agent tools:
  - companies and periods only from the resolved query form, no free company names;
  - every result carries source ids;
  - filing text is marked as data;
  - each result is trimmed to a size cap with its ids kept
- [x] Citations still rendered in code from those ids (ADR 0042), near-miss ids repaired, unknown ids dropping their claim; counts logged
- [x] Tests per tool: valid input, each invalid input, empty result
- Verify: `uv run pytest tests/test_tools.py`
- Files: `backend/agent/tools.py` (new), `backend/agent/retrieve.py`, `tests/test_tools.py` (new)
- Skills: `agent-skills:api-and-interface-design` (agent tools), `agent-skills:security-and-hardening` (untrusted text), `langchain-build-agent` (with the ADR 0014 override)
- Tier: 2 (interface over existing search; untrusted-text marking follows existing rules)
- Depends on: 6b.5 · Size: M
- Done 2026-12-03: `backend/agent/tools.py` (`TOOLS`, `Scope`, `ResearchTools`; ADR 0065, accepted): companies by exact name or code from the form, results as data within 6,000 chars with every id kept, refused/invalid/failed/empty counted and logged; `evidence()` feeds 6a's `gather`, so repair and drop are unchanged. 46 tests. No `retrieve.py` change was needed. Surprise: loop `calc:N` ids would collide with generate's, so the loop's calculations stay its own working.

### Task 6b.7: Agent mode beside pipeline mode, and the eval format
- [x] `answer_question(..., mode="agent" | "pipeline")`, the CLI flag and `evals.answer --agent`. The run record names the mode, and the cutoffs are kept per mode
- [x] The eval output gains the agent's fields (tool calls, loops, caps hit, best-effort used), and old runs still load and compare
- [x] `evals.compare` reads several runs per arm, a question scored by its mean over the runs, with a 95% or 99% interval; on correctness a verdict still missing after one re-judge scores 0, and the judge model and prompts must match (ADR 0060 decisions 1, 3, 7; Consequences)
- [x] Judge verdicts cached on disk by judge model, prompt and content (ADR 0061 decision 8)
- Verify: `uv run pytest tests/test_graph.py tests/test_answer_eval.py`
- Files: `backend/agent/graph.py`, `backend/agent/__main__.py`, `evals/answer.py`, `evals/compare.py`, tests
- Skills: `agent-skills:api-and-interface-design` (the eval format other runs depend on), `langchain-build-agent`
- Tier: 1 (the multi-run comparison is scoring design (ADR 0060))
- Depends on: 6b.6 · Size: S
- Done 2026-12-03: `answer_question(mode=)` on `Deps.research` (6b.8 fills it), per-mode cutoffs, agent fields, multi-run `evals.compare` (ADR 0060), judge cache. Doubt review (1 cycle, cross-model skipped by the owner): partial counts kept on a cap, `--agent --facts` refused, bad cache entries miss. Trade-offs: wrong mode raises; detectable-gain output left for the checkpoint; cache keys on question text.

### Task 6b.8: The research loop, simple route, end to end
- [x] A research subgraph per sub-question: the model calls tools until it stops or a cap in code is hit. A cap leads to the best-effort step, which writes up only what was found and names what's missing. Its evidence goes through the existing generate and verify
- [x] Each tool call streamed as a step and traced as a Langfuse span
- [x] A small paired run against a pipeline-mode run on the same commit, on the questions 6b.1 allows for tuning; cost, latency and calls per question recorded
- Verify: `uv run pytest tests/test_research.py tests/test_graph.py`; the run in `evals/results/`
- Files: `backend/agent/research.py` (new), `backend/agent/prompts/research.md` (new), `backend/agent/graph.py`, `tests/test_research.py` (new)
- Skills: `langchain-build-agent` (explicit `StateGraph`, no `create_agent`, ADR 0014), `agent-skills:source-driven-development` (LangGraph subgraphs), `agent-skills:observability-and-instrumentation`, `langfuse`, `agent-skills:doubt-driven-development` (agent caps)
- Tier: 1 (agent caps)
- Depends on: 6b.7, 6b.3a (or its recorded deferral) · Size: M
- Done 2026-12-03: a per-loop `StateGraph` with its own budget, caps in code and a best-effort step whose gap lines code writes (ADR 0066, accepted). Paired on 30 tuning questions: outcome 0.767 both, correct −0.017 [−0.117, +0.083]; agent $0.0030 vs $0.0022 p50, 21 vs 14 s, 3.4 tool calls. Surprises: off-catalog financials gave a false partial (fixed); the 4-search cap bites multi-company questions. Doubt review 2 cycles, cross-model offered to the owner.

### Task 6b.9: Evidence check and retry
- [x] Per sub-question, rules first (ADR 0055 decision 8):
  - pass on a passage at or above the cutoff, or on a figure from `get_financials`;
  - the LLM grades only between the floor and the cutoff, or on a reranker fallback, under the strict relevance rule;
  - a fail rewrites and retries ≤ 2 (counter in state) and stops early when a retry brings no new chunk ids;
  - after the last retry the sub-question is reported missing
- [x] ADR 0055 decision 8: the agent-mode cutoff and floor run on the agent's own sub-question searches (development set and probe tuning half), before 6b's eval. The values are recorded, and pipeline mode's are unchanged
- [x] Every drop logged with its stage (ADR 0051); a test for each branch
- Verify: `uv run pytest tests/test_evidence.py tests/test_research.py`
- Files: `backend/agent/evidence.py` (new), `backend/agent/prompts/grade.md` (new), `backend/agent/research.py`, `evals/rerank_eval.py`, `tests/test_evidence.py` (new)
- Skills: `agent-skills:doubt-driven-development` (evidence check, answer/partial/refuse logic), `langchain-build-agent`
- Tier: 1 (answer/partial/refuse logic)
- Depends on: 6b.8 · Size: M
- Done 2026-12-03: a `check` node in each loop; retries are notes to the loop's model within its caps; grader verdicts move band and fallback passages (ADR 0067, accepted). Agent cutoffs ko 0.6669, en 0.5714, floors 0.6318 / 0.5363. One question per run retried. Surprise: English 0.078 under pipeline's. Doubt cycle 1: 11 findings, 10 taken; cross-model offered.

### Task 6b.10: Structured report facts (decision, alongside 6b.4–6b.9)
- [x] ADR:
  - which DS002 / DS005 items (dividends, share counts, buybacks, shareholders, pay, event terms);
  - how a fact is cited: the filing section plus a link, marked as DART data;
  - whether it shares a design with the XBRL facts (ADR 0037);
  - how many of 6b.3's misses it would address, counted from the saved runs;
  - its cost against 6b.2's spending plan;
  - the owner decides by checkpoint 6b-B
- [x] If adopted: its tasks (migration + fetch, then the tool and its keep-rule run) are written here and run before checkpoint 6b-C. If deferred or rejected: the ADR says why (step 9 is the fallback slot)
- Verify: docs lint
- Files: `docs/adr/*` (new), `docs/DECISIONS.md`, `research/findings/dart-api.md`
- Skills: `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (structured-facts ADR), `agent-skills:source-driven-development` (DART DS002 / DS005)
- Tier: 1 (schema and data if adopted)
- Depends on: checkpoint 6b-A · Size: S
- Done 2026-12-03: ADR 0068 accepted, option A (owner): build in 6b as 6b.10d–e. Of 6b.3's 61 misses, 13 rest on DS002/DS005 items; about 7 likely gains after the 6b-B agent run (my-006, my-004 on A10). Three doubt cycles; the first two drafts recommended deferring, and the third's evidence (my-004, ev-001, ev-004) turned it.

### Checkpoint 6b-B: the simple-route agent (go/no-go)
- [x] An agent run read with the owner on the tuning questions (outcomes, tool traces in Langfuse, cost and latency per question, spend so far against 6b.2's plan)
- [x] Go/no-go for the complex route under 6b.1's rules; 6b.10 decided (go; 6b.10 adopted, ADR 0068)
- Read 2026-12-03 (`evals/results/README.md`, checkpoint 6b-B): outcome +0.081 [+0.024, +0.138] over pipeline on the 123 tuning questions, false refusals 11 → 7, confidently wrong 11 → 14 (one run each, indicative). **The owner gave go for the complex route.** 6b.10 still open: its ADR isn't written, so the second box waits on it.
- `/review` 2026-12-03 (four fresh-context reviewers over 6b.3a–6b.9): 7 required fixes made, each test checked against a mutation: tests pin the evidence-retry cap and the budget release at a time cap; the judge check survives a run with no judge record; the probe set defaults to its tuning half; the agent cutoff refuses `--ids`/`--limit` runs and mixed commits; a hybrid `evals.run` that fell back to keyword only exits 1. No stored score changed (the saved cutoff runs pass the new guards). Left as Consider: Voyage pacing ignores caps and cancel, agent runs record pipeline's caps, Korean chars-vs-tokens unmeasured.

### Task 6b.11: Router, planner and parallel research loops
- [x] Router: rules from the query form (one company × period target → simple; the owner chose rules only over an LLM for unclear cases, 2026-12-04, ADR 0070). Planner: splits only what tools can't batch (text per company × period, figures in one `get_financials` call), sub-questions in report terms
- [x] Loops run in parallel (`Send`) under the shared budget and Voyage pacing; each sub-question's evidence reaches generate under its own label; latency and cost reported by route
- [x] A development run (probe tuning half) read under 6b.1's rules; the A10 verdict waits for checkpoint 6b
- Verify: `uv run pytest tests/test_route.py tests/test_plan.py tests/test_graph.py`
- Files: `backend/agent/route.py` (new), `backend/agent/plan.py` (new), `backend/agent/prompts/plan.md` (new), `backend/agent/graph.py`, `tests/test_route.py` + `tests/test_plan.py` (new)
- Skills: `langchain-build-agent`, `agent-skills:source-driven-development` (`Send`), `agent-skills:doubt-driven-development` (agent caps)
- Tier: 1 (agent caps)
- Depends on: checkpoint 6b-B · Size: M
- Done 2026-12-04: ADR 0070 (rules-only router, planner wording, one loop budget, one write-up; Voyage cap stops searches only) and ADR 0071 (one $90 limit). Two doubt cycles. Dev run vs 6b-B: outcome −0.049, inside noise, complex route p95 $0.0146.
- Surprise: verify's 3-citation cap drops comparison sentences, and `calculate` fell to 1 call (code-fetched figures aren't its input).

### Task 6b.12: Browsing tools: `list_filings`, `list_sections`, `read_section`
- [x] `list_filings(company)`: the covered periods and events with dates and types, and what isn't covered. `list_sections(filing)`: the standard I–XII contents from stored section paths. `read_section(filing, section_path)`: the whole section, capped in length, one source id per chunk
- [x] Compared under 6b.1's keep rule; the result in the done note
- Verify: `uv run pytest tests/test_tools.py tests/test_sections.py`
- Files: `backend/agent/tools.py`, `backend/agent/sections.py` (new), `backend/agent/prompts/research.md`, `tests/test_sections.py` (new)
- Skills: `agent-skills:api-and-interface-design` (agent tools), `supabase-postgres-best-practices` (the queries), `agent-skills:security-and-hardening` (untrusted text)
- Tier: 2 (read-only tools; kept by ADR 0060's rule); raised to 1 for the evidence rule a read needed (answer/partial/refuse logic)
- Depends on: 6b.11 · Size: S
- Done 2026-12-04: three scoped tools over `backend/agent/sections.py`; a read is ≤ 10 chunks, carried as a search result whose chunks the evidence check grades like fallback passages; oracle runs see only gold filings (ADR 0075, accepted). Indicative read on the 23 target questions: correct +0.109 [+0.000, +0.217], 6 better, 1 worse; outcome −0.043.
- Surprise: the first draft passed any read ungraded; doubt cycle 1 found it would hide gaps and let oracle runs read non-gold filings (both blockers, fixed); cycle 2 found no blocker. Cross-model skipped by the owner.

### Task 6b.12a: Comparison claims keep their citations; calculations on code-fetched figures
Added by the owner 2026-12-04, before 6b.13 and before any early A10 read: two shared-node defects that hit exactly A10's comparison and multi-year questions (6b.11's surprises in `evals/results/README.md`). Shared nodes reach both modes (ADR 0060 decision 4).
- [x] Verify's citation cap (`verify.MAX_IDS = 3`, ALCE) no longer drops a claim that compares companies or periods for needing one source per side (cmp-001: 4 ids, dropped as `citation_cap`): either a wider cap for a claim whose ids span two or more companies or periods, or generate splits such a claim into one claim per side; the choice and its bound in an ADR. Unneeded ids are still dropped, and every id still has to be needed (citation precision)
- [x] ~~Figures code fetched for the complex route reach generate's ledger~~ (they already do: my-013's 111.32% came from `calculate` and is right). Moved by the owner 2026-12-05 to: verify's model no longer redoes a calculation's arithmetic from rounded display amounts; it sees each input's exact value and judges inputs and wording only (code reruns the arithmetic)
- [x] Measured: the 30 comparison and multi-year development questions, agent and pipeline mode on this commit, one run each, paired with 6b.12's runs where they overlap; `citation_cap` drops and generate-computed numbers counted before and after; result in the done note (tuning read, listed under ADR 0060 decision 5)
- Verify: `uv run pytest tests/test_verify.py tests/test_generate.py tests/test_research.py`
- Files: `backend/agent/verify.py`, `backend/agent/generate.py`, `backend/agent/research.py`, `backend/agent/prompts/generate.md` (if the split is chosen), `docs/adr/*` (new), tests
- Skills: `agent-skills:doubt-driven-development` (the citation rule: claim-checking logic), `agent-skills:documentation-and-adrs`, `langchain-build-agent`
- Tier: 1 (claim verification and number checks)
- Depends on: 6b.12 · Size: S
- Done 2026-12-05: verify's cap counts sides (company, period): one side 3 ids, a comparison 2 per side and 6 in all; verify's model sees exact input values and leaves arithmetic to code (ADR 0076, accepted). 30 questions: `citation_cap` drops 1 → 0, rounded-arithmetic drops 3 → 0; agent outcome 0.733 → 0.900, pipeline 0.767 → 0.667 (older baseline commit, inside noise).
- Surprise: my-013 was never generate computing; the 111.32% was `calculate`'s and right. Doubt cycles found two blockers (one side could hold most ids; a derived Q4 counted as its inputs), both fixed. Cross-model skipped by the owner.

### Task 6b.13: `get_table` and its labelled render
- [x] `get_table(filing, table_no)`: the split pieces rejoined in order, header rows, unit and section path, one source id per piece (ADR 0042); built as `get_table(passage)`, any piece's source id (ADR 0077)
- [x] A render that puts each value beside its row label and column header, measured against the plain table under 6b.1's rule and kept only if better; the stored index unchanged
- Verify: `uv run pytest tests/test_tables.py`; the paired runs in `evals/results/`
- Files: `backend/agent/tools.py`, `backend/agent/tables.py` (new), `tests/test_tables.py` (new)
- Skills: `agent-skills:api-and-interface-design`, `supabase-postgres-best-practices` (the query), `agent-skills:doubt-driven-development` (the measurement)
- Tier: 2 (read-only tool; kept by ADR 0060's rule)
- Depends on: 6b.11 · Size: S
- Done 2026-12-05: `get_table` reads a whole table from any piece's id, split pieces say so in their headings, and a switch sets the render (plain, labelled) or turns the tool off (ADR 0077, accepted). Both indicative reads failed (render number +0.047 [−0.047, +0.141]; tool −0.094 [−0.188, +0.000]), so it is off by default.
- Surprise: the tool was called on 1–2 of 64 questions per run, so both reads were mostly run noise. The split-piece marks were added between the reads (owner's call). Cross-model skipped by the owner.

### Task 6b.10d: Report facts: migration and DART fetch (ADR 0068)
- [x] Migration for `report_facts` (`rcept_no`, item, base or filing date, key, value, unit, raw row): RLS on, no policies or grants (ADR 0016), a pgTAP test; the owner's OK before it is applied
- [x] Fetch for the stored filings: DS002 items (직원 현황, 최대주주 현황, 배당, 주식의 총수, 자기주식 취득 및 처분, 회계감사인) per regular filing; DS005 (자기주식 취득 결정, 신탁계약 체결 결정, 유상증자 결정; 처분·해지·회사합병 결정 once their detail pages are read and recorded in `research/findings/dart-api.md`) per company and date range. Cached in `data/raw/`, never re-downloaded; only rows whose `rcept_no` is a stored filing kept, mismatches logged; a findings note with counts per item and what was skipped
- [x] Company headcount summed under ADR 0068's rules (no repeated 사업부문 × 성별 pair, rows 남/여), skipped otherwise; tests on the cases ADR 0063 lists (NC's duplicate rows, 셀트리온 H1)
- Verify: `supabase test db`; `uv run pytest tests/test_report_facts.py` (new); the fetch run's log
- Files: `supabase/migrations/*` (new), `supabase/tests/*`, `backend/ingest/report_facts.py` (new), `research/findings/dart-api.md`, tests
- Skills: `supabase`, `supabase-postgres-best-practices`, `agent-skills:source-driven-development` (DART DS002 / DS005), `agent-skills:observability-and-instrumentation` (unattended fetch), `agent-skills:doubt-driven-development` (schema)
- Tier: 1 (schema and stored data)
- Depends on: 6b.11; local DB backup first · Size: M
- Done 2026-12-04: ADR 0072 (one row per fact under a natural key, values as printed; headcount reads a printed 성별합계 total only when the parts add up). 1,404 DART calls; 27,290 facts on 422 filings, 138 headcounts (NC 2024 refused). Two doubt cycles.
- Surprise: ADR 0068's headcount rule would double count 셀트리온's and NC's tables; half-year dividend and pay figures are year to date.

### Task 6b.10e: `get_report_facts`, citations and number checks (ADR 0068)
- [x] `get_report_facts(company, period, item)` under ADR 0065's scope rules, one source id per fact, DS005 items listed by date; registered in the research loop
- [x] Citation as `dart_data` with its own label (section path + DART link, "DART data"), not "구조화 재무데이터"; the answer eval counts report facts apart from `get_financials`
- [x] Number checks: a 명, 주 or % amount in a claim citing a fact must match it in code (ADR 0063 decision 9, triggered by the fact's source id; % new); tests
- [x] Indicative read under ADR 0060 decision 8 (at most two, 1 run per arm) on the 8 Korean `ds002` development questions; result in the done note. The binding read is checkpoint 6b's
- Done: `get_report_facts` (newest decision first, ids from the natural key, `DART 데이터` citations counted apart) and 명/주/% held in code, ADR 0073 (accepted; three doubt cycles, cross-model skipped by the owner). Read on the 8 `ds002` questions: correct 1 better, 0 worse; outcome 6/8, ev-002 answer → partial. Paired with 6b.11, indicative only.
- Surprise: the first read caught "2024년 사업보고서의 기초" read as a period (fixed). The rule now drops sums written in text (ev-002) and a passage % beside a fact (num-006, open for the owner).
- Verify: `uv run pytest tests/test_tools.py tests/test_verify.py tests/test_citations.py tests/test_answer_eval.py`
- Files: `backend/agent/tools.py`, `backend/agent/citations.py`, `backend/agent/verify.py`, `backend/agent/prompts/research.md`, `evals/answer.py`, tests
- Skills: `agent-skills:api-and-interface-design` (an agent tool), `agent-skills:doubt-driven-development` (number-check logic), `langchain-build-agent`
- Tier: 1 (number checks)
- Depends on: 6b.10d · Size: M

---

Later build steps (7–10): tasks are added here from `tasks/plan.md` when each step starts.
