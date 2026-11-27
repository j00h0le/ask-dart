# Implementation Plan: Ask DART

Phases = build steps from `SPEC.md` §13. Tasks with acceptance boxes live in `tasks/todo.md`, the only place work gets ticked. To keep that file short, it holds detailed tasks for the setup phase and the next two build steps; each later step's tasks are written there (from the outline below) when that step starts, each with a `Skills:` line (the outline names the skills per step).

## Overview
Build step 1 proved we can fetch and parse one 사업보고서. Next: a working setup (tests, lint, quality bar, CI), then ingest the corpus (30 companies × FY2023–FY2025 annual reports + the 2026 quarterly/half-year reports, ~180 filings, plus 306 주요사항보고서; 486 filings in all) into Supabase (done: the 10 large companies, then the 20 mid-caps, then the event filings). Then build the search layer by layer, scoring each layer on a locked test set and frozen corpus snapshot. Then build one agentic system on top (query understanding → route/plan → bounded research loop → evidence check → generate → verify), put it behind a streaming UI and deploy it, add the eval gate, and finish with ablations and the write-up.

## Architecture decisions already made
- One agentic system, explicit LangGraph `StateGraph` with a step-capped research loop; no Deep Agents / `create_agent` (ADR 0014).
- Evaluation on a frozen corpus snapshot, ~110 weighted questions (~90 development + ~20 held-out), layer table + ablation table (ADR 0015, 0020).
- Retrieval layer written by us (no LangChain loaders / vector stores).
- Citations = section path + a link to the filing on DART, plus the page counted from `<PGBRK>` only for filings whose page breaks are per page (ADR 0007, 0021, 0025; threshold and per-filing flag set in step 6a); numbers-tool figures cite their report location.
- DART rules: stock-code lookup, name filter for regular reports, final versions, cached downloads (ADR 0005, rule 4 amended by 0013).
- Corpus: 30 companies (10 large + 20 mid-caps); 3 latest 사업보고서 + 분기·반기보고서 filed after the latest one + 주요사항보고서 since the oldest annual report's year; period (or event type and date), statement basis and unit on every chunk (ADR 0012, 0013, 0018, 0019). Tests and lint: pytest + ruff.
- Test set written blind to the system, with a held-out set picked and written by a fresh agent blind to the system and checked by the owner; sources carry a verbatim quote, so recall is scored by quote containment; layers compared on the same questions (ADR 0020, 0024). Every citation links to the filing on DART (ADR 0021).

## Decisions this plan will ask for (each gets options + the owner's OK + an ADR)
- ~~**Chunk table schema** (step 2, task 2.5)~~: decided, ADR 0016 (server-only access).
- ~~**Database client** (task 2.6)~~: decided, ADR 0022 (psycopg 3, direct connection). ~~**Financials table** (task 2.7)~~: decided, ADR 0023.
- ~~**Oversized table rows**~~: done (task 3.0, ADR 0026; 0 chunks over the limit). Was (task 3.0, first in step 3): 1,808 chunks are single rows over the 3,000-char limit, up to 23,976 chars; the chunker splits them inside the long cell, labels repeated, each piece keeping its parent row. Placed before the baseline so every layer scores the same chunks. Same task (checkpoint 2): split tables repeat every `<THEAD>` row, not only the first (~5,900 chunks lost their second header row), and units written inside a table or with a prefix fill `unit`.
- ~~**Parser coverage check in the ingest command**~~: done (task 2.8a, the owner's OK). A filing fails when raw `<SECTION-n>`/`<TABLE>` tags in `<BODY>` never reach the parser, so a partial parse never replaces a stored filing.
- **Near-duplicate results** (after the step 3 baseline): 22% of regular-report chunks repeat word for word in another filing from the same company; measure how often the top k repeats one passage, then decide on collapsing to the newest filing or MMR (SPEC §15 item 6).
- ~~**Korean keyword search in Postgres**~~: decided and built (tasks 3.1, 3.2, ADR 0027): Kiwi morphemes stored as a Postgres `tsvector`, BM25 scored in SQL with the metadata filters; median 16 ms within a company.
- **Embedding model** (step 4): keep vectors small (`halfvec`, no wider than needed) so ~176k chunks fit comfortably in the hosted database (ADR 0018). **Reranker** (step 5).
- **Models per agent role** and **conversation-memory store** (step 6a).
- **Structured report facts** (step 6b, ADR then): DART's DS002 정기보고서 주요정보 (30 endpoints: dividends, share counts, buybacks, largest shareholders, executives, employees, pay …) and DS005 주요사항보고서 주요정보 (36 endpoints: the terms of each event type) give exact figures as data (`research/findings/dart-api.md`). Proposal: cover the 5–8 most-asked DS002 items (and the main DS005 event types) for the 30 companies, cached like every DART download (~900 calls once for DS002), stored in one new table (migration, the owner approves), behind a `get_report_facts` tool, and used to check numbers during claim verification. Citations point at the filing, plus the matching chunk where one is found. Not adopted until that ADR.
- **Hosting** for the API, reranker and frontend (step 7). The database likely needs Supabase Pro ($25/month): the corpus outgrows the free tier's 500 MB, and free projects pause after a week of inactivity (ADR 0018).

## Phases

### Phase 0: Setup (on branch `step2/ingestion`, before step 2 work) (done)
- 0.1 Scaffold tests and lint: pytest + ruff, first tests for the step 1 parser on a small fixture.
- 0.2 **The owner runs `/constraints`**; then check the fast check runs as a post-edit hook and the task check at the end of every `/build` task.
- 0.3 CI: GitHub Actions running the full check on every push (needs a GitHub remote).

### Phase 1 = Build step 2: Ingestion (done, merged to `main` 2026-11-25)
- 2.1 Select and fetch a company's corpus filings (3 annual + current-year quarterly/half-year), with fiscal year and period; corpus list in config.
- 2.2 Parser: attach unit tables ("(단위 : 억원)") to the table they describe; keep page numbers per block.
- 2.3 Section- and table-aware chunker with metadata (incl. period, statement basis, unit).
- 2.4 Contextual header per chunk.
- 2.5 Local Supabase + first migration (filings, chunks); RLS on, server-only access (ADR 0016).
- 2.6 Ingest command: corpus → chunks in local Supabase, logged, re-runnable without re-downloading. (done)
- 2.7 DART structured financials fetched, cached and stored (three-month, year-to-date and balance apart), loaded by the same command. (done)
- 2.8 Add 20 mid-cap companies (ADR 0018): list proposed against the criteria, approved by the owner, ingested with their financials. (done)
- 2.8a Parser coverage check in the ingest command. (done)
- 2.9 Add 주요사항보고서 (ADR 0019): fetch and select, event metadata, migration (owner approves), event headers, ingest. (done)
- **Checkpoint 2:** corpus ingested (30 companies, regular + event filings); spot-check chunks, including a mid-cap and an event filing; `/review` (+ `/code-simplify` if flagged); the owner's review; merge to `main`. (done 2026-11-25: the spot-check found two table problems, folded into 3.0; the review's three fixes: API key kept out of logs, stale cached financials refetched, the rolling rule's deletion)

### Phase 2 = Build step 3: Keyword search + eval harness + test set + baseline (done, merged 2026-11-25)
- 3.0 Split oversized table rows (labels repeated, parent row kept) and re-ingest from the cache. (done)
- 3.1 Spike: Korean keyword search options → ADR → the owner picks. (done: ADR 0027)
- 3.2 Keyword search with metadata filters (company, year, period, basis, section; report type and filing-date range for event filings). (done)
- 3.3 Eval harness + corpus snapshot (all 30 companies, regular + event filings; the snapshot's filings must stay queryable once ingests start deleting filings that left the corpus, first in March 2027): test set format with a development / held-out split and a verbatim quote per source, recall@k scored by quote containment, paired comparisons between runs, results to `evals/results/` (ADR 0024).
- 3.4 Test set (~110 questions: ~90 development + ~20 held-out, ten types incl. event / cross-document, ~15 English duplicates), written by ADR 0020's rules (the owner approves the templates; a fresh blind agent picks and writes the held-out questions, ADR 0024 amendment), with some questions on topics DART's structured report data also covers (dividends, shareholders, employees, buybacks) so step 9 can measure a structured lookup → the owner checks every answer → locked.
- 3.5 Baseline run: keyword layer, plus how often the top k repeats one passage across filings (SPEC §15 item 6).
- 3.6 Caption-only chunks: join table captions cut off from their table to that table's chunk, re-ingest from the cache, rerun the baseline (added after 3.5: 26% of top-10 slots were such pieces).
- 3.7 Period-filtered eval row: `evals.run --periods` limits search to the expected periods (events: filing dates), reported beside each layer's company-only row (added after 3.6, owner's call).
- **Checkpoint 3:** full eval run (layer table rows 1 and 1p); `/review`; the owner's review; merge.

### Phase 3 = Build step 4: Vector search + RRF (done, merged 2026-11-27)
Tasks 4.0–4.1 first (from the outside review after checkpoint 3, ADR 0034, 0035): retrieval scored per sub-question with recall@50 and a quote guard (4.0, done); SPEC, targets and agent plan updated (4.1, done). Then tasks 4.2–4.9 in `tasks/todo.md`, sliced vertically so one complete path works on a small slice before the full corpus is embedded:

```
4.2 model test → ADR 0036 (owner picks)
 └─ 4.3 embeddings table + embed job, run on a 3-company slice (migration: owner approves)
     └─ 4.3a XBRL spike: notes facts vs. the filing's tables (check only; ADR 0037: staged go)
         └─ 4.4 vector search + eval --layer vector on the slice
             └─ 4.5 RRF hybrid on the slice
                 └─ checkpoint 4a: slice rows + full-corpus cost → owner OKs the full embed
                     └─ 4.6 full corpus embedded; rows 2, 2p, 2s, 2ps
                         └─ 4.7 filtered-scan setting + latency (S5)
                             └─ checkpoint 4b
                                 ├─ 4.8 table embedding text variants (measured)
                                 └─ 4.9 query-rewrite row (Opus 5.5 + Haiku 5.5, $0.31; done)
                                     └─ checkpoint 4: full eval, /review, owner, merge
```
Task 4.3a was added on 2026-11-26 (owner's OK) after the XBRL coverage check (`research/findings/xbrl-coverage.md`): DART serves XBRL for all 180 regular filings, 159 with the notes, and notes passages are the hardest for search. The spike settles whether XBRL facts match the notes tables and can be cited; the build waits for step 6a, where the facts get used. Rows 2, 2p, 2s, 2ps; targets S1, S2, S5 on row 2ps; English reported. Skills: `source-driven-development` (embedding API, pgvector), `supabase` + `supabase-postgres-best-practices` (migration, vector index, iterative scans), `documentation-and-adrs`, `observability-and-instrumentation` (embed job), `performance-optimization` (S5), `doubt-driven-development` (model choice 4.2, table design 4.3, table-text winner 4.8).

### Phase 4 = Build step 5: Reranker
Reranker choice (multilingual; test two, ADR) → reorders the top 50 of hybrid search (100 tested) → top k with score cutoff → cutoff calibration on answerable vs. unanswerable questions → **checkpoint 5** with full eval run (rows 3, 3p, 3s, 3ps + 3ps-rq; targets S1, S3, S5). **Keep rule** (owner, 2026-11-27, fixed before any reranker runs; a doubt review checks it first, `.ade/state.md`): pass S1 and S3 on row 3ps **and** no loss on row 3ps-rq (Haiku 5.5 rewrites + question pool, reranked against the original question; paired R@10 mean ≥ 0, interval not wholly below 0); if the rows disagree, the owner decides from both; the cutoff is tuned on both rows. Skills: `source-driven-development` (rerankers), `documentation-and-adrs`, `performance-optimization` (reranker latency).

### Phase 5 = Build step 6a: Plain pipeline (the baseline the agent must beat, ADR 0035)
Models per role (ADR), each with a fallback model (ADR 0029) → model-call layer: timeouts, limited retries, fallback, structured outputs (Pydantic schemas), prompts laid out for caching (fixed parts first), untrusted text marked as data, and the git commit + model ids recorded on every trace and eval result (SPEC §10.3, §10.4) → company alias list + period and date-range resolver (pure code, tested; date ranges for event questions) → query-understanding node in one call (follow-ups made standalone, typed form, 1–3 report-term queries; ask back via LangGraph `interrupt`; refuse) → one search per sub-question → **number citations ADR** (figure → statement-table chunk mapping, one method for `get_financials` figures and XBRL facts) and `get_financials` (several periods and companies per call) → **XBRL notes facts, staged** (ADR 0037): stage A, no migration: a `get_facts(company, period, query, basis)` prototype reading the cached XBRL ZIPs, each fact mapped in memory to the note-table chunk that shows it (value at the table's unit, period check, labels; small values need label agreement; keyed on `(rcept_no, chunk_index)`; facts with no clear chunk cited by the notes section + filing link, marked as DART data) → **notes diagnostic set** (12–15 notes questions, half numbers and half prose, written blind, its own file beside the locked test set; scored with and without `get_facts`) → stage B only if stage A shows facts help (the owner's call on the paired outcomes): `xbrl_facts` table (migration the owner approves, doubt review), the main ingest reads the cached ZIPs (statements-only filings logged; the grid parser stays the fallback) → generation with citations in the question's language, each linking to the filing on DART (ADR 0021), with the page only where the filing's page breaks are per page (ADR 0025: per-filing flag + threshold check, migration the owner approves) → claim verification (answer / partial / refuse; numbers checked against the structured financials), logging what each step dropped → AI judge on a different model from the answer model (own prompt; Ragas/DeepEval only if better) → conversation memory → **refusal and clarify probe set** (`evals/probes.jsonl`, 30–40 questions; the owner approves templates, a fresh blind agent writes them, the owner checks every outcome; ADR 0034) → answer-level eval runner (outcomes with Wilson intervals, number checks, judge scores, cost, latency) → Langfuse traces → **checkpoint 6a** with full eval run (first answer-level row; answer targets A1–A9 confirmed or moved). Skills: `langchain-build-agent` (with the ADR 0014 override), `source-driven-development` (LangGraph, Langfuse), `api-and-interface-design` (tools, eval format), `observability-and-instrumentation`, `security-and-hardening` (untrusted text in prompts), `claude-api` if a Claude model is chosen, `documentation-and-adrs`, `doubt-driven-development` (models per role, number citations, outcome logic, probe-set design).

### Phase 5b = Build step 6b: The agent
Structured report facts ADR (DS002/DS005: which items, citations) + its migration and fetch → tools (`search_filings`, `get_financials`, `list_filings` with events by date and type, `list_sections` / `read_section`, `get_facts` if built in 6a, and `get_report_facts` if the ADR adopts it; the structured-facts ADR decides whether XBRL and DS002/DS005 facts share one design) → router (rules first) + planner (splits only what tools can't batch) → research loops per sub-question run in parallel (`Send`), with step/time/cost caps and a best-effort step when caps are hit → rule-first evidence check + retry ≤2 → each component compared with 6a on the same questions → FastAPI with streaming (graph cancelled when the client disconnects), rate limiting, cost cap, Langfuse, logging → Docker → **checkpoint 6b** with full eval run (A10: the agent beats 6a on comparison and multi-year questions). Skills: `langchain-build-agent` (with the ADR 0014 override), `source-driven-development` (LangGraph), `api-and-interface-design` (tools, FastAPI), `observability-and-instrumentation`, `security-and-hardening` (rate limits, input handling), `documentation-and-adrs`, `doubt-driven-development` (agent caps, evidence check, structured-facts ADR).

### Phase 6 = Build step 7: UI + deployment
Frontend scaffold (Next.js + Astryx in `frontend/`) → three-column UI with live agent steps, citations with DART links, partial/refusal/clarify states, source viewer and retrieval trace (Korean + English labels) → footer (DART source, no accuracy guarantee, not investment advice) and the OpenDART must-dos (`research/findings/opendart-terms.md`: key server-side, no DART proxy, short cited excerpts, non-commercial) → scheduled rolling ingest for the hosted database (never triggered by visitors) + the event-correction rule → one-page README with results so far → accessibility check → **security pass** (`security-and-hardening`) → **The owner runs `/ship`** → deploy → **checkpoint 7** with full eval run against the deployed system. Skills: `astryx`, `agent-skills:frontend-ui-engineering`, `accessibility-engineering`, `security-and-hardening`, `shipping-and-launch` (via `/ship`), `observability-and-instrumentation`, `doubt-driven-development` (security pass, hosted ingest that deletes filings).

### Phase 7 = Build step 8: Eval gate
Fast eval subset → add it to the CI workflow, failing the build when scores drop below the saved baseline → **checkpoint 8**. Skills: `ci-cd-and-automation`.

### Phase 8 = Build step 9: Ablations and write-up
Ablation runs (the step 6a pipeline as its own row; planner/router, evidence check + retry, numbers tool, XBRL facts tool, section tools, structured report facts, claim verification off one at a time) → judge check (~20 hand-scored answers) → held-out vs. development scores side by side (ADR 0020) → failure write-up (5 worst) → README, portfolio card, demo video → **checkpoint 9** with the final full eval run. Skills: `documentation-and-adrs` (write-up, README).

### Phase 9 = Build step 10 (optional): Caching

Every checkpoint: `/review` first, then `/code-simplify` on flagged files if it found unnecessary complexity (full test suite afterwards), then the owner's review. Nothing moves past a checkpoint without the owner's approval.

## Risks and mitigations
| Risk | Impact | Mitigation |
|---|---|---|
| Korean keyword search is poor in Postgres | High | Spike first in step 3 (3.1); measure on a few real questions before choosing |
| Query understanding resolves the wrong company or period, and everything after it is confidently wrong | High | Resolution in code (alias list, date rules), not the model; its own test-set type and metric; ask back when ambiguous |
| Agent latency and cost on a public demo | Med | Router keeps simple questions to one round; per-question step/time/cost caps; daily cost cap; latency reported by route |
| Financial-statement notes (~340k chars, ~1,400 tables per report) flood search results | Med | Chunk tables with their section path; section and basis metadata let search filter; measured by the eval |
| Quarterly reports mix three-month and year-to-date figures | Med | Keep both labelled in chunks and the `financials` table; recent-quarter questions check it |
| Report layouts differ across companies/years/report types (e.g. KB금융 bank statements, mid-caps, event filings) | Med | Ingest the whole corpus in step 2 and print per-filing stats; fixtures from more than one company and an event filing. Tasks 2.6 and 2.8 found four parser and client bugs this way (fixed); the ingest command now fails any filing whose raw sections or body tables don't reach the parser (task 2.8a); all 486 filings pass |
| The hosted database outgrows the free tier (~176k chunks with vectors and indexes) | Med | Small vectors in step 4 (`halfvec`); budget Supabase Pro ($25/month) for step 7 (ADR 0018) |
| Test questions drift toward what the system already handles | Med | Written blind to the system; the held-out set comes from a fresh agent with no view of the search code, scored only at steps 7 and 9 (ADR 0020, 0024) |
| Full eval runs (~110 questions, ablations) cost money | Med | Full runs only at checkpoints; CI uses a small subset; cost recorded per run |
| Docker must be running for local Supabase | Low | The owner starts Docker Desktop before task 2.5 |
| No GitHub remote yet | Low | Claude creates a private repo with `gh` in task 0.3 (done) |

## Open questions
- **Before step 3:** a monthly API spending limit (drives model choice and how often full evals run). (Pages in citations: decided, ADR 0025.)
- **Before step 7:** Supabase Pro ($25/month).
- Numeric targets: search targets set at checkpoint 3 and restated on the per-sub-question rows (SPEC §2, ADR 0033, 0034); answer targets confirmed at checkpoint 6a. Models per role are decided in step 6a (SPEC §15); the step 4 query-rewrite row (task 4.9) already shows Haiku 5.5 matching Opus 5.5 at writing search queries.
