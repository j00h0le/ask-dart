# Implementation Plan: Ask DART

Phases = build steps from `SPEC.md` §13. Tasks with acceptance boxes live in `tasks/todo.md`, the only place work gets ticked. To keep that file short, it holds detailed tasks for the setup phase and the next two build steps; each later step's tasks are written there (from the outline below) when that step starts.

## Overview
Build step 1 proved we can fetch and parse one 사업보고서. Next: a working setup (tests, lint, quality bar, CI), then ingest the full corpus (10 companies × FY2023–FY2025 annual reports + the 2026 quarterly/half-year reports, ADR 0012 + 0013, ~60 filings) into Supabase, then build search layer by layer, scoring each layer on a locked test set, then v1 answers + UI + deployment, the eval gate, the v2 agent, and the final comparison.

## Architecture decisions already made
- Retrieval layer written by us (no LangChain loaders / vector stores); v2 is an explicit LangGraph `StateGraph` (ADR 0009).
- Citations = section path + page counted from `<PGBRK>` (ADR 0007).
- DART rules: stock-code lookup, name filter for regular reports, final versions, cached downloads (ADR 0005, rule 4 amended by 0013).
- Corpus: 10 companies; 3 latest 사업보고서 + 분기·반기보고서 filed after the latest one; `period` (Q1/H1/Q3/FY) on every chunk (ADR 0012, 0013). Tests and lint: pytest + ruff.

## Decisions this plan will ask for (each gets options + the owner's OK + an ADR)
- **Korean keyword search in Postgres** (step 3, task 3.1 spike). Postgres' built-in full-text search has no Korean support and its ranking isn't BM25. Options to compare: Korean tokenising in Python (e.g. Kiwi) stored as Postgres text search; the PGroonga extension (Supabase ships it, supports Korean); BM25 in Python over the chunks.
- **Chunk table schema** (step 2, task 2.5): the first migration.
- **Embedding model** (step 4), **reranker** (step 5), **LLM and hosting** (step 6).

## Phases

### Phase 0: Setup (on branch `step2/ingestion`, before step 2 work)
- 0.1 Scaffold tests and lint: pytest + ruff, first tests for the step 1 parser on a small fixture.
- 0.2 **The owner runs `/constraints`**; then check the fast check runs as a post-edit hook and the task check at the end of every `/build` task.
- 0.3 CI: GitHub Actions running the full check on every push (needs a GitHub remote).

### Phase 1 = Build step 2: Ingestion
- 2.1 Select and fetch a company's corpus filings (3 annual + current-year quarterly/half-year), with fiscal year and period; corpus list in config.
- 2.2 Parser: attach unit tables ("(단위 : 억원)") to the table they describe; keep page numbers per block.
- 2.3 Section- and table-aware chunker with metadata.
- 2.4 Contextual header per chunk.
- 2.5 Local Supabase + first migration (filings, chunks) with RLS.
- 2.6 Ingest command: corpus → chunks in local Supabase, logged, re-runnable without re-downloading.
- 2.7 DART structured financials fetched, cached and stored (for test answer keys and the numbers tool).
- **Checkpoint 2:** corpus ingested; spot-check chunks; `/review` (+ `/code-simplify` if flagged); the owner's review; merge to `main`.

### Phase 2 = Build step 3: Keyword search + test set + baseline
- 3.1 Spike: Korean keyword search options → ADR → the owner picks.
- 3.2 Keyword search with metadata filter (company, year, section).
- 3.3 Eval harness: test set format, recall@5 scorer, results snapshot to `evals/results/`.
- 3.4 Test set draft (~80 questions, six types; number answers from DART financials) → the owner checks every answer → locked.
- 3.5 Baseline run: BM25 layer.
- **Checkpoint 3:** full eval run, scores in `evals/results/` (layer table, row 1); `/review`; the owner's review; merge.

### Phase 3 = Build step 4: Vector search + RRF (tasks written when the step starts)
Embedding model choice (ADR) → embeddings column + index migration → embed the corpus → vector search with the same filters → RRF merge → **checkpoint 4** with full eval run (row 2).

### Phase 4 = Build step 5: Reranker
Reranker choice (multilingual; test two, ADR) → top 20 → top 5 with score cutoff → cutoff calibration on answerable vs. unanswerable questions → **checkpoint 5** with full eval run (row 3).

### Phase 5 = Build step 6: v1 + UI + deployment
LLM choice (ADR) → v1 answer with citations / refusal → citation check against stored chunks → conversation memory + follow-up rewriting → FastAPI (rate limiting, `/metrics`, Langfuse traces, logging) → Docker → frontend scaffold (Next.js + Astryx in `frontend/`) → three-column UI (Fast mode only) → accessibility check → **security pass** (`security-and-hardening`) → **The owner runs `/ship`** → deploy → **checkpoint 6** with full eval run (row 4).

### Phase 6 = Build step 7: Eval gate
Fast eval subset → add it to the CI workflow, failing the build when scores drop below the saved baseline → **checkpoint 7**.

### Phase 7 = Build step 8: v2 agent
Numbers tool over DART financials → LangGraph graph (router → decompose → tools → grade → retry ≤2 in code → generate → citation check) → Fast/Agent toggle in API and UI → **`/ship`** before redeploying → **checkpoint 8** with full eval run (row 5).

### Phase 8 = Build step 9: Final evaluation and write-up
Full v1 vs. v2 run by question type (accuracy, cost, latency) → judge check (~20 hand-scored answers) → failure write-up (5 worst) → README, portfolio card, demo video → **checkpoint 9**.

### Phase 9 = Build step 10 (optional): Caching

Every checkpoint: `/review` first, then `/code-simplify` on flagged files if it found unnecessary complexity (full test suite afterwards), then the owner's review. Nothing moves past a checkpoint without the owner's approval.

## Risks and mitigations
| Risk | Impact | Mitigation |
|---|---|---|
| Korean keyword search is poor in Postgres | High | Spike first in step 3 (3.1); measure on a few real questions before choosing |
| Financial-statement notes (~340k chars, ~1,400 tables per report) flood search results | Med | Chunk tables with their section path; section metadata lets search filter or down-weight notes; measured by the eval |
| Report layouts differ across companies/years/report types (e.g. KB금융 bank statements) | Med | Ingest all ~60 filings in step 2 and print per-filing stats; fixtures from more than one company |
| Quarterly reports mix three-month and year-to-date figures | Med | Keep both labelled in chunks and the `financials` table; recent-quarter questions in the test set check it |
| Docker must be running for local Supabase | Low | The owner starts Docker Desktop before task 2.5 |
| No GitHub remote yet | Low | The owner creates the repo before task 0.3 |
| Eval runs cost money | Low | Full runs only at checkpoints; CI uses a small subset |

## Open questions
- None blocking. Numeric score targets are set after the step 3 baseline (SPEC §15).
