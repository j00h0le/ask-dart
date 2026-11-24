# Implementation Plan: Ask DART

Phases = build steps from `SPEC.md` §13. Tasks with acceptance boxes live in `tasks/todo.md`, the only place work gets ticked. To keep that file short, it holds detailed tasks for the setup phase and the next two build steps; each later step's tasks are written there (from the outline below) when that step starts, each with a `Skills:` line (the outline names the skills per step).

## Overview
Build step 1 proved we can fetch and parse one 사업보고서. Next: a working setup (tests, lint, quality bar, CI), then ingest the corpus (30 companies × FY2023–FY2025 annual reports + the 2026 quarterly/half-year reports, ~180 filings, plus the 주요사항보고서: ADR 0019 estimated 600–900, but the counts from task 2.8 point to ~350) into Supabase; the first 10 companies' regular reports went in first, then the 20 mid-caps (done), then the event filings. Then build the search layer by layer, scoring each layer on a locked test set and frozen corpus snapshot. Then build one agentic system on top (query understanding → route/plan → bounded research loop → evidence check → generate → verify), put it behind a streaming UI and deploy it, add the eval gate, and finish with ablations and the write-up.

## Architecture decisions already made
- One agentic system, explicit LangGraph `StateGraph` with a step-capped research loop; no Deep Agents / `create_agent` (ADR 0014).
- Evaluation on a frozen corpus snapshot, ~110 weighted questions (~90 development + ~20 held-out), layer table + ablation table (ADR 0015, 0020).
- Retrieval layer written by us (no LangChain loaders / vector stores).
- Citations = section path + page counted from `<PGBRK>` (ADR 0007); numbers-tool figures cite their report location. Open: page breaks are per page only in some filings (Samsung, CJ CGV FY2023, JB금융, 휴젤 …) and coarse in the rest (tasks 2.6, 2.8), so the owner decides whether pages stay in citations.
- DART rules: stock-code lookup, name filter for regular reports, final versions, cached downloads (ADR 0005, rule 4 amended by 0013).
- Corpus: 30 companies (10 large + 20 mid-caps); 3 latest 사업보고서 + 분기·반기보고서 filed after the latest one + 주요사항보고서 since the oldest annual report's year; period (or event type and date), statement basis and unit on every chunk (ADR 0012, 0013, 0018, 0019). Tests and lint: pytest + ruff.
- Test set written blind to the system, with a held-out set (ADR 0020); every citation links to the filing on DART (ADR 0021).

## Decisions this plan will ask for (each gets options + the owner's OK + an ADR)
- ~~**Chunk table schema** (step 2, task 2.5)~~: decided, ADR 0016 (server-only access).
- ~~**Database client** (task 2.6)~~: decided, ADR 0022 (psycopg 3, direct connection). ~~**Financials table** (task 2.7)~~: decided, ADR 0023.
- **Oversized table rows** (before step 4): 1,450 chunks (0.8%) are single rows over the 3,000-char limit, up to ~22,000 chars; embedding inputs have limits, so the chunker needs a rule to split them (not yet a task).
- **Parser coverage check in the ingest command** (proposed after task 2.8, before 2.9 adds a new document type): compare each filing's raw `<SECTION-n>`/`<TABLE>` counts with what the parser kept, and warn or fail the filing when they differ. Twice now a new layout silently dropped whole sections; the check that caught it was a one-off script. Not yet a task.
- **Korean keyword search in Postgres** (step 3, task 3.1 spike). Postgres' built-in full-text search has no Korean support and its ranking isn't BM25. Options to compare: Korean tokenising in Python (e.g. Kiwi) stored as Postgres text search; the PGroonga extension (Supabase ships it, supports Korean); BM25 in Python over the chunks.
- **Embedding model** (step 4): keep vectors small (`halfvec`, no wider than needed) so ~120k chunks fit comfortably in the hosted database (ADR 0018). **Reranker** (step 5).
- **Models per agent role** and **conversation-memory store** (step 6).
- **Structured report facts** (step 6, ADR then): DART's DS002 정기보고서 주요정보 (30 endpoints: dividends, share counts, buybacks, largest shareholders, executives, employees, pay …) and DS005 주요사항보고서 주요정보 (36 endpoints: the terms of each event type) give exact figures as data (`research/findings/dart-api.md`). Proposal: cover the 5–8 most-asked DS002 items (and the main DS005 event types) for the 30 companies, cached like every DART download (~900 calls once for DS002), stored in one new table (migration, the owner approves), behind a `get_report_facts` tool, and used to check numbers during claim verification. Citations point at the filing, plus the matching chunk where one is found. Not adopted until that ADR.
- **Hosting** for the API, reranker and frontend (step 7). The database likely needs Supabase Pro ($25/month): the corpus outgrows the free tier's 500 MB, and free projects pause after a week of inactivity (ADR 0018).

## Phases

### Phase 0: Setup (on branch `step2/ingestion`, before step 2 work)
- 0.1 Scaffold tests and lint: pytest + ruff, first tests for the step 1 parser on a small fixture.
- 0.2 **The owner runs `/constraints`**; then check the fast check runs as a post-edit hook and the task check at the end of every `/build` task.
- 0.3 CI: GitHub Actions running the full check on every push (needs a GitHub remote).

### Phase 1 = Build step 2: Ingestion
- 2.1 Select and fetch a company's corpus filings (3 annual + current-year quarterly/half-year), with fiscal year and period; corpus list in config.
- 2.2 Parser: attach unit tables ("(단위 : 억원)") to the table they describe; keep page numbers per block.
- 2.3 Section- and table-aware chunker with metadata (incl. period, statement basis, unit).
- 2.4 Contextual header per chunk.
- 2.5 Local Supabase + first migration (filings, chunks); RLS on, server-only access (ADR 0016).
- 2.6 Ingest command: corpus → chunks in local Supabase, logged, re-runnable without re-downloading. (done)
- 2.7 DART structured financials fetched, cached and stored (three-month, year-to-date and balance apart), loaded by the same command. (done)
- 2.8 Add 20 mid-cap companies (ADR 0018): list proposed against the criteria, approved by the owner, ingested with their financials. (done)
- 2.9 Add 주요사항보고서 (ADR 0019): fetch and select, event metadata, migration (owner approves), event headers, ingest.
- **Checkpoint 2:** corpus ingested (30 companies, regular + event filings); spot-check chunks, including a mid-cap and an event filing; `/review` (+ `/code-simplify` if flagged); the owner's review; merge to `main`.

### Phase 2 = Build step 3: Keyword search + eval harness + test set + baseline
- 3.1 Spike: Korean keyword search options → ADR → the owner picks.
- 3.2 Keyword search with metadata filters (company, year, period, basis, section; report type and filing-date range for event filings).
- 3.3 Eval harness + corpus snapshot (all 30 companies, regular + event filings): test set format with a development / held-out split, recall@k scorer with confidence intervals, results to `evals/results/`.
- 3.4 Test set (~110 questions: ~90 development + ~20 held-out, ten types incl. event / cross-document, ~15 English duplicates), written by ADR 0020's rules, with some questions on topics DART's structured report data also covers (dividends, shareholders, employees, buybacks) so step 9 can measure a structured lookup → the owner checks every answer → locked.
- 3.5 Baseline run: keyword layer.
- **Checkpoint 3:** full eval run (layer table row 1); `/review`; the owner's review; merge.

### Phase 3 = Build step 4: Vector search + RRF (tasks written when the step starts)
Embedding model choice (ADR) → embeddings column + index migration → embed the corpus → vector search with the same filters → RRF merge → optional test of "search small, read big" (SPEC §15) → **checkpoint 4** with full eval run (row 2). Skills: `source-driven-development` (embedding API, pgvector), `supabase-postgres-best-practices` (vector index), `documentation-and-adrs`, `performance-optimization` if search gets slow.

### Phase 4 = Build step 5: Reranker
Reranker choice (multilingual; test two, ADR) → top 20 → top k with score cutoff → cutoff calibration on answerable vs. unanswerable questions → **checkpoint 5** with full eval run (row 3). Skills: `source-driven-development` (rerankers), `documentation-and-adrs`, `performance-optimization` (reranker latency).

### Phase 5 = Build step 6: The agent
Models per role (ADR) → company alias list + period and date-range resolver (pure code, tested; date ranges for event questions) → query-understanding node (typed form; ask back via LangGraph `interrupt`; refuse) → structured report facts ADR (DS002/DS005: which items, citations) + its migration and fetch → tools (`search_filings`, `get_financials` with report locations, `list_filings` with events by date and type, and `get_report_facts` if the ADR adopts it) → router + planner → research loops per sub-question run in parallel (`Send`), with step/time/cost caps and a best-effort step when caps are hit → evidence check + retry ≤2 → generation with citations in the question's language, each linking to the filing on DART (ADR 0021) → claim verification (answer / partial / refuse; numbers checked against the structured financials and report facts) → AI judge set up on a different model from the answer model → conversation memory + follow-up rewriting → FastAPI with streaming, rate limiting, cost cap, Langfuse, logging → Docker → **checkpoint 6** with full eval run (first full-system row; numeric targets agreed). Skills: `langchain-build-agent` (with the ADR 0014 override), `source-driven-development` (LangGraph, Langfuse), `api-and-interface-design` (tools, FastAPI), `observability-and-instrumentation`, `security-and-hardening` (rate limits, input handling), `documentation-and-adrs`.

### Phase 6 = Build step 7: UI + deployment
Frontend scaffold (Next.js + Astryx in `frontend/`) → three-column UI with live agent steps, citations with DART links, partial/refusal/clarify states, source viewer and retrieval trace (Korean + English labels) → accessibility check → **security pass** (`security-and-hardening`) → **The owner runs `/ship`** → deploy → **checkpoint 7** with full eval run against the deployed system. Skills: `astryx`, `agent-skills:frontend-ui-engineering`, `accessibility-engineering`, `security-and-hardening`, `shipping-and-launch` (via `/ship`), `observability-and-instrumentation`.

### Phase 7 = Build step 8: Eval gate
Fast eval subset → add it to the CI workflow, failing the build when scores drop below the saved baseline → **checkpoint 8**. Skills: `ci-cd-and-automation`.

### Phase 8 = Build step 9: Ablations and write-up
Ablation runs (planner/router, evidence check + retry, numbers tool, structured report facts, claim verification off one at a time) → judge check (~20 hand-scored answers) → held-out vs. development scores side by side (ADR 0020) → failure write-up (5 worst) → README, portfolio card, demo video → **checkpoint 9** with the final full eval run. Skills: `documentation-and-adrs` (write-up, README).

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
| Report layouts differ across companies/years/report types (e.g. KB금융 bank statements, mid-caps, event filings) | Med | Ingest the whole corpus in step 2 and print per-filing stats; fixtures from more than one company and an event filing. Tasks 2.6 and 2.8 found four parser and client bugs this way (fixed); 2.8 checked that every raw section and body table reaches the parser in all 180 filings. Make that check part of the ingest command (see decisions above) |
| The hosted database outgrows the free tier (~120k chunks with vectors and indexes) | Med | Small vectors in step 4 (`halfvec`); budget Supabase Pro ($25/month) for step 7 (ADR 0018) |
| Test questions drift toward what the system already handles | Med | Written blind to the system; held-out set scored only at steps 7 and 9 (ADR 0020) |
| Full eval runs (~110 questions, ablations) cost money | Med | Full runs only at checkpoints; CI uses a small subset; cost recorded per run |
| Docker must be running for local Supabase | Low | The owner starts Docker Desktop before task 2.5 |
| No GitHub remote yet | Low | Claude creates a private repo with `gh` in task 0.3 (done) |

## Open questions
- **Before step 3:** whether page numbers stay in citations (ADR 0007; settle before the corpus snapshot, task 3.3) and a monthly API spending limit (drives model choice and how often full evals run).
- **Before task 3.4:** the owner's time block for hand-checking ~110 test answers. **Before step 7:** Supabase Pro ($25/month).
- Numeric targets and models per role are decided in steps 3 and 6 (SPEC §15).
