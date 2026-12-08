# Implementation Plan: Ask DART

Phases = build steps from `SPEC.md` §13. Tasks with acceptance boxes live in `tasks/todo.md`, the only place work gets ticked. `todo.md` holds the current step's tasks only, written from the outline below when the step starts, each with a `Skills:` line; finished steps move to `tasks/done.md`.

## Overview
Ask DART answers questions over 30 companies' DART filings (486 filings: regular reports and major-event reports), citing its sources and refusing when the filings don't support an answer. **The project shows two pipelines built on one foundation and how they compare** (owner, 2026-12-07): ingestion, chunking, embeddings and hybrid search with rerank are shared; what differs is everything between the question and the answer. **v1** is the non-agentic pipeline (step 6a: understand, one search per sub-question, generate, verify); **v2** is the agentic one (the lean agent: one ReAct agent, five tools, a number check). They are compared on the same questions by our evals and Ragas, from simple lookups to comparisons, multi-year and event questions and refusals, with no winner declared (ADR 0078); v2 alone also writes reports. Built layer by layer, each layer scored on a locked test set and a frozen corpus snapshot: ingestion → keyword search → vector search + RRF → reranker → v1 (6a) → v2 and serving (6b) → UI with v1 and v2 as separate spaces → the comparison write-up → a hosted version with the eval gate (ADR 0080). Decisions already made are indexed in `docs/DECISIONS.md`; scores live in `evals/results/README.md`.

## Decisions still to make (each gets options + the owner's OK, and an ADR where a future reader would ask why)
- **Hosting** for the API, embedding model, reranker and frontend (the hosted version, after step 9; ADR 0080); the database likely needs Supabase Pro (ADR 0018).
- ~~Ragas answer accuracy for both pipelines, in place of factual correctness (owner, 2026-12-08), confidently wrong left out of the comparison (owner, 2026-12-08), the two-pipeline framing (ADR 0078), models and caps for 6b's roles (6b.2), A10's measure (ADR 0060), number citations (ADR 0049), XBRL facts stage B (ADR 0037), structured report facts (ADR 0068)~~ (decided).

## Phases

Finished phases, one line each (tasks and done notes: `tasks/done.md`):
- **Phase 0: Setup** (done): pytest + ruff, `/constraints` (fast check as a post-edit hook, task check per task), CI running the full check on every push.
- **Phase 1 = Build step 2: Ingestion** (done, merged 2026-11-25): corpus selection (30 companies, regular + event filings), XML → markdown with tables on a grid, section-aware chunks with metadata and contextual headers, structured financials, parser coverage check.
- **Phase 2 = Build step 3: Keyword search + eval harness** (done, merged 2026-11-25): oversized rows split, Korean BM25 in Postgres (ADR 0027), eval harness + corpus snapshot, locked test set (123 questions), baseline rows 1 and 1p, caption-only chunks joined.
- **Phase 3 = Build step 4: Vector search + RRF** (done, merged 2026-11-27): per-sub-question scoring (ADR 0034), BGE-M3 (ADR 0036), XBRL spike (ADR 0037), RRF k = 40 with vector × 2 (ADR 0038), filtered HNSW scan (ADR 0039), table text stays full (ADR 0040), query-rewrite rows.

### Phase 4 = Build step 5: Reranker (done, merged 2026-11-28)
Tasks 5.0–5.4 in `tasks/todo.md` (`/agent-skills:plan`, 2026-11-28), on branch `step5/reranker`. **Voyage rerank-3** over the API with a fixed instruction (ADR 0043, after task 5.1 ruled out local BGE-reranker-v2-m3), over the top **50** of hybrid search (fixed; 100 reported). The keep rule is ADR 0041, fixed before any reranker runs: it replaced the owner's 2026-11-27 rule after a doubt review found 12 problems (the strict test sat on the typed-question row step 6a won't run; it judged R@10 though downstream reads the top 5 and the cutoff; refusal questions have no sources, so the cutoff couldn't be tuned as written). Two consistency reviews the same day aligned the ADRs, SPEC and docs with it (task 5.0).

```
5.0 ADR 0041 (keep rule, one model) + docs aligned
 └─ 5.1 spike on the 27 step 4 spike questions: candidate lists built with the production search, input length vs. CPU latency
     └─ checkpoint 5a: input length picked, latency proxy read
         └─ 5.2 rerank module + evals.run --rerank (R@100, rerank latency, fake-reranker tests)
             └─ 5.3 keep verdict on 3ps-rq (81 Korean, R@5/R@10); rows 3, 3p, 3s, 3ps, 3ps-rq; near-duplicates
                 └─ 5.4 provisional score cutoff (answerable side; final at 6a with the probe set)
                     └─ checkpoint 5: full eval, /review, owner, merge
```
Keep rule (ADR 0041): on row 3ps-rq (the Haiku 5.5 rewrite + question pool reranked against the original question), paired against 2ps-rq on the 81 Korean questions, R@5 mean > 0 and the R@5 and R@10 lower bounds ≥ −0.03; row 3ps reports S1 and S3 (bar 0.80 × R@50 of the row reranked); 3ps-rq decides if they disagree. Recall is scored before the cutoff. S5 proxy: rerank p95 for 50 candidates ≤ 1.5 s on the M5 CPU, rechecked at step 7. Skills: `source-driven-development` (the model's API), `documentation-and-adrs`, `performance-optimization` (latency), `api-and-interface-design` (rerank), `doubt-driven-development` (cutoff).

### Phase 5 = Build step 6a: Plain pipeline, now v1 (done, merged 2026-12-02; first built as the baseline the agent had to beat, ADR 0035)
Tasks 6a.0–6a.16 in `tasks/todo.md` (`/agent-skills:plan`, 2026-11-28, revised after a fresh-context review), plus checkpoint 6a's fixes and decisions 6a.17–6a.22, on branch `step6a/pipeline`, with five light checkpoints (6a-A to 6a-E) before checkpoint 6a. The outline below is what the tasks cover.
Inputs gathered earlier: `research/findings/agentic-rag-references.md` (citation checks, number checks, oracle runs, loop limits) and `research/findings/corpus-stats.md` (company aliases such as NC = 엔씨소프트; `get_financials` matches accounts by `account_id`, falls back to `CIS` when there's no `IS`, banks need their own accounts, Q4 alone = FY − Q3). Search recall is measured with the pipeline's own resolved filters beside the step 4–5 ceiling rows. Models per role (ADR), each with a fallback model (ADR 0029) → model-call layer: timeouts, limited retries, fallback, structured outputs (Pydantic schemas), prompts laid out for caching (fixed parts first), untrusted text marked as data, and the git commit + model ids recorded on every trace and eval result (SPEC §10.3, §10.4) → company alias list + period and date-range resolver (pure code, tested; date ranges for event questions) → query-understanding node in one call (follow-ups made standalone, typed form, 1–3 report-term queries; ask back via LangGraph `interrupt`; refuse; visitors' text marked as data with `<`/`>` escaped) → one search per sub-question over the report-term queries **and** the question itself (task 4.9), reranked against the question (ADR 0041) → the RRF merge read again on this pool (ADR 0038's note) → **number citations ADR** (figure → statement-table chunk mapping, one method for `get_financials` figures and XBRL facts) and `get_financials` (several periods and companies per call) → **XBRL notes facts, staged** (ADR 0037): stage A, no migration: a `get_facts(company, period, query, basis)` prototype reading the cached XBRL ZIPs, each fact mapped in memory to the note-table chunk that shows it (value at the table's unit, period check, labels; small values need label agreement; keyed on `(rcept_no, chunk_index)`; facts with no clear chunk cited by the notes section + filing link, marked as DART data) → **notes diagnostic set** (12–15 notes questions, half numbers and half prose, written blind, its own file beside the locked test set; scored with and without `get_facts`) → stage B only if stage A shows facts help (the owner's call on the paired outcomes): `xbrl_facts` table (migration the owner approves, doubt review), the main ingest reads the cached ZIPs (statements-only filings logged; the grid parser stays the fallback) → `calculate` (fixed operations over cited figures, exact decimals, units converted by a named step, tested on 3-step chains; ADR 0042) and source ids on every search and `get_financials` result, rendered into citations by code (ADR 0042), near-miss id formats repaired before an unknown id drops its claim → generation with citations in the question's language, each linking to the filing on DART (ADR 0021), with no page (ADR 0052: the threshold check found no filing whose page breaks match its printed pages) → claim verification (ADR: claims checked for citation recall and precision the ALCE way, at most 3 ids per claim, unneeded ids dropped; numbers compared on value, unit, sign and period with a tolerance fixed before the first run; answer / partial / refuse), logging what each step dropped → AI judge on a different model from the answer model (own prompt, checked with Cohen's kappa against blind agent scorers with control claims, ADR 0054; Ragas/DeepEval only if better) → conversation memory → **refusal and clarify probe set** (`evals/probes.jsonl`, 30–40 questions; the owner approves templates, a fresh blind agent writes them, the owner checks every outcome; ADR 0034) → the reranker's final score cutoff and its refusal side set on the probe set, and the evidence-check rule (reranker score, or a hybrid-rank rule if step 5 dropped the reranker's order; ADR 0041) → answer-level eval runner (outcomes with Wilson intervals, the confidently-wrong rate as its own number, number checks, judge scores, cost, latency, and an oracle-evidence run that splits search misses from generation and verification misses) → Langfuse traces → **checkpoint 6a** with full eval run (first answer-level row; answer targets A1–A9 confirmed or moved). Skills: `langchain-build-agent` (with the ADR 0014 override), `source-driven-development` (LangGraph, Langfuse), `api-and-interface-design` (tools, eval format), `observability-and-instrumentation`, `security-and-hardening` (untrusted text in prompts), `claude-api` if a Claude model is chosen, `documentation-and-adrs`, `doubt-driven-development` (models per role, number citations, outcome logic, probe-set design).

### Phase 5b = Build step 6b: v2 and serving (done, merged 2026-12-08)
First planned as the staged agent (tasks 6b.0–6b.13, 6b.3a and 6b.10d–e done on `step6b/agent`, 6b.3b deferred; ADR 0035, 0059–0077; `lean/agent` holds that branch). The owner then built a simpler agent beside it (the lean track, L.1–L.6, 2026-12-06) and reframed the project around two pipelines (2026-12-07). Tasks in `tasks/done.md`, L.17 and L.19 in `tasks/todo.md`; the staged agent's open tasks (6b.10a–c, 6b.14–6b.18, checkpoints 6b-C and 6b) are superseded and sit in `tasks/done.md`.
```
L.6a lean fixes ─┐
L.6b figure scorer ─┴─ L.6c lean measured again ─ L.6d uncited sentences ─ L.6e English replies ─ L.6f average pay ─ L.7 v1/v2 bookkeeping (owner)
   ─ L.9 v2 report mode ─ L.10 report set and scoring
   ─ L.11 Postgres memory (v2 first) ─ L.12 FastAPI streaming (v2 first) ─ L.13 guardrails (v2 first) ─ L.14 Docker (v2 first)
   ─ (v2's UI, Phase 6, up to checkpoint 7a) ─ L.8 Ragas for v1 ─ L.15 v1's conversations in Postgres ─ L.16 v1 on the API
   ─ checkpoint 6b: v1 and v2 compared
```
Why this order:
- **v2's known bugs first** (L.6a–L.6f): L.6 traced most of v2's misses to its number check, the figure scorer, missing period rules and the calculator, so the comparison waits for those fixes.
- **The docs follow the decision before more code** (L.7): one ADR, SPEC and CLAUDE.md say v1 and v2, so later tasks build to the new story.
- **Both pipelines are scored the same way** (L.8) before the comparison runs. The owner put v2's UI first (2026-12-07), then v1 before deployment (2026-12-08).
- **Reports are v2's own feature** (L.9–L.10), scored by their own small locked set; the locked test set is unchanged.
- **Framework pieces first** (CLAUDE.md's first rule, owner 2026-12-07): memory is LangGraph's Postgres checkpointer shared by both pipelines, both stream through LangGraph's own `stream`, limits use LangChain's middleware, and reports are a second mode of the same agent, put into their schema by a separate structured-output call after the research (never `response_format` beside usable tools: L.6a). Search stays ours (CLAUDE.md).
- **Serving comes last in the step**, once both pipelines are settled; one endpoint takes a `pipeline` setting, fixed per conversation, since the UI keeps v1 and v2 separate.

The rest of v1 (planned 2026-12-08):
- **v1 stays frozen.** It gets a store, an endpoint and a screen; what it searches, writes and checks doesn't change, so its answers stay the ones measured since step 6a.
- **One result shape for both pipelines.** The API turns v1's answer into v2's `result` event, so the UI's citations, sources and outcomes work for both. v1's steps get their own small event, because they are fixed stages, not tool calls.
- **Ragas first**, because its small run prices checkpoint 6b's runs.
- **One run of each pipeline at checkpoint 6b**, with the noise stated; the final read is at step 9.
- **A research question set** (L.18, L.19; ADR 0079): written and locked before L.17 changes v2, run once on each pipeline after it.
- **No repeat runs** (ADR 0079, 0080): each pipeline is read from one run per set, and the write-up says so.

Skills: `langchain-build-agent` (no Deep Agents), `source-driven-development` (Ragas, LangGraph checkpointer and streaming, FastAPI), `api-and-interface-design` (report schema, endpoint, event contract), `security-and-hardening` (rate limits, input handling), `observability-and-instrumentation`, `langfuse`, `documentation-and-adrs`.

### Phase 6 = Build step 7: UI + deployment
**First part: v2's UI on the local API** (tasks U.1–U.8, branch `step7/v2-ui` from `lean/agent`, since checkpoint 6b waits for v1). Deployment moved after step 9 (ADR 0080).
```
U.1 scaffold and checks ─ U.2 ask, steps, answer ─┬─ U.3 citations and sources ─ checkpoint 7-A (owner tries it) ─ U.4 reports and outcomes ─┬─ U.6 finish ─ U.7 retrieval trace ─ U.8 citation marks ─ checkpoint 7a
                                                  └─ U.5 filings list, examples, footer ──────────────────────────────────────────────────────┘
```
Choices:
- **Astryx's `ai-chat` template is the page**, and its parts do the work (looked up in 0.7.19, not run yet): `ChatToolCalls` for the steps, `Markdown` for answers and reports (`sources` turns `[id]` into a citation), `useStreamingText` for the typing effect, its resizable side panel for the source.
- **The browser calls FastAPI directly** (`CORSMiddleware`), with no Next.js proxy between them: nothing can hold the stream back, leaving the page still stops the agent, and the rate limit sees each visitor's own address.
- **No chat or state library.** React state, and a small reader for the event stream, the one part with real logic, so it gets the tests.
- **A report is shown in the chat**, not in a view of its own: the side panel stays free for its sources.
- **One conversation at a time.** A reload starts a new one; a list of past conversations would need the sources stored too, and checkpoints leave filing text out on purpose.

**Second part: v1 in the UI** (after checkpoint 6b; done, merged 2026-12-08): U.9 v1's space ─ U.10 v1's searches in the debug panel ─ U.11 the pipelines page ─ checkpoint 7b. The page comes last, so it can show the comparison's numbers.

Waits: the eval score card (step 9's numbers); highlighting the passage inside its full section (the panel shows what the agent read). `SPEC.md` §11 keeps them as the target.

**Last part: the hosted version, after Phase 8 (ADR 0080):** hosting, the scheduled ingest, the security pass, `/ship`, then deployment and checkpoint 7, where the targets on the deployed setup (S5, A8) are read. What to run there is decided then.

Astryx's setup is done (U.1); its three packages stay on the same exact version (ADR 0008).

**The whole step, as outlined before the split:** frontend scaffold (Next.js + Astryx in `frontend/`) → three-column UI with **v1 and v2 as separate spaces** (a switch brings one to the front; a conversation never changes pipeline), live steps for either pipeline, v2's report view, citations with DART links, partial/refusal/clarify states, source viewer and retrieval trace (Korean + English labels) → a page that shows both pipelines as diagrams (the shared foundation and where they split) → footer (DART source, no accuracy guarantee, not investment advice) and the OpenDART must-dos (`research/findings/opendart-terms.md`: key server-side, no DART proxy, short cited excerpts, non-commercial) → scheduled rolling ingest for the hosted database, report facts included (never triggered by visitors) + the event-correction rule → one-page README with results so far → accessibility check → **security pass** (`security-and-hardening`) → **The owner runs `/ship`** → deploy → **checkpoint 7** with a full eval run of both pipelines against the deployed system, including the held-out set (ADR 0020): v1 and v2 compared out of sample. Skills: `astryx`, `agent-skills:frontend-ui-engineering`, `accessibility-engineering`, `security-and-hardening`, `shipping-and-launch` (via `/ship`), `browser-testing-with-devtools` (`/test` before `/review`), `observability-and-instrumentation`, `doubt-driven-development` (offered to the owner for the security pass and the hosted ingest that deletes filings).

### Phase 7 = Build step 8: Eval gate (hosted version, after Phase 8: GitHub can't reach the local database)
Fast eval subset for both pipelines → add it to the CI workflow, failing the build when either drops below its saved baseline → **checkpoint 8**. Skills: `ci-cd-and-automation`.

### Phase 8 = Build step 9: Final scoring, the comparison write-up and the portfolio (next, on the local stack; ADR 0080)
Order: any last change to how v1 or v2 answers → **freeze the answer code** → final scoring → write-up → deliverables → **checkpoint 9**.
- **Final scoring (about $6; the owner OKs each run, with `--max-spend` set):** let `evals.answer` and `evals.lean` run the held-out set (both refuse it today) → v2 once on the development and probe sets, `--no-ragas` → v1 and v2 once each on the held-out set, with Ragas → v1's saved checkpoint 6b outcomes rescored under L.17's rule, then paired with v2's new run → the owner scores about 20 saved answers by hand, against the AI judge.
- **Write-up:** v1 against v2 by question type (lookups, comparisons, multi-year, events, refusals and ask-backs) with cost and latency, the research set and v2's reports from their existing runs, the staged agent as one row → held-out beside development scores (ADR 0020) → the worst misses of each pipeline → the limits ADR 0080 lists → the owner's reflections.
- **Deliverables:** README with both pipelines as diagrams and how to run it, the pipelines page's scores, the case-study page on the owner's portfolio site (a separate repo; contents paused, bookmark in `docs/portfolio-notes.md`), 60-second demo video and screenshots.
- **Then, on the owner's say-so, the repo goes public,** after a check for secrets and personal details in the files and the history.

Skills: `documentation-and-adrs` (write-up, README).

### Phase 9 = Build step 10 (optional): Caching

Every checkpoint: `/review` first, then `/code-simplify` on flagged files if it found unnecessary complexity (full test suite afterwards), then the owner's review. Nothing moves past a checkpoint without the owner's approval.

## Risks and mitigations
Open risks only; settled ones are in `tasks/done.md` and the ADRs.

| Risk | Impact | Mitigation |
|---|---|---|
| Search scores assume perfect routing: the `ps` rows search the expected sources' company × period, so real recall is lower once query understanding picks them | High | Labelled as a ceiling in `evals/results/README.md`; step 6a measures recall with its own resolved filters beside the ceiling |
| Query understanding resolves the wrong company or period, and everything after it is confidently wrong | High | Resolution in code (alias list, date rules), not the model; its own test-set type and metric; ask back when ambiguous |
| BGE-M3 and the reranker run on CPU in the deployed app; latency there is unmeasured | Med | Step 5 uses an M5 CPU proxy (ADR 0041); the hosted version measures on the chosen host and retunes input length if needed |
| v2's latency and cost on a public demo (cost per question: `evals/results/README.md`) | Med | Per-question step, time and cost caps in code; a daily cost cap across both pipelines (L.13); v1 stays available in its own space; cost and latency reported for both |
| Notes tables flood or hide results (hardest passages for search) | Med | Section and basis metadata; XBRL facts staged at 6a (ADR 0037) |
| Quarterly reports mix three-month and year-to-date figures | Med | Both labelled in chunks and the `financials` table; recent-quarter questions check it |
| 81 Korean questions decide every layer, so the system slowly tunes to them | Med | Paired tests, rules fixed before results, held-out set scored once, at step 9 |
| Test questions drift toward what the system already handles | Med | Written blind; locked; held-out written by a fresh agent (ADR 0020, 0024) |
| The v1–v2 comparison is read on few runs and one question set, so run-to-run noise or tuning to the 81 Korean questions can pass for a difference | High | Paired intervals, both pipelines scored by the same evals and Ragas settings, the held-out read at step 9, one run each stated as a limit (ADR 0080), and no winner declared, so the write-up reports differences with their intervals |
| Reports have no gold answers, so their scores are softer than the test set's | Med | A small report set written once (L.10); claim-level checks (citations stored, numbers traced, key figures from structured data) and Ragas carry the read |
| Full eval runs cost money; v2 and Ragas cost far more per run than v1, and parallel work hits Voyage's rate limit | High | Spend fixed with the owner before each checkpoint's runs; rerank, judge and Ragas costs recorded per run; caches on disk; Voyage pacing in process (6b.5); full runs only at checkpoints |
| Astryx is young and its `ai-chat` template is a demo: a part may not behave as its docs say | Low | U.2 and U.3 use the risky parts first, and checkpoint 7-A comes right after; exact versions pinned (ADR 0008) |

Open questions live in `.ade/state.md`.
