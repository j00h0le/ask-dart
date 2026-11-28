# Implementation Plan: Ask DART

Phases = build steps from `SPEC.md` §13. Tasks with acceptance boxes live in `tasks/todo.md`, the only place work gets ticked. `todo.md` holds the current step's tasks only, written from the outline below when the step starts, each with a `Skills:` line; finished steps move to `tasks/done.md`.

## Overview
Ask DART answers questions over 30 companies' DART filings (486 filings: regular reports and major-event reports), citing every claim and refusing when the filings don't support an answer. Built layer by layer, each layer scored on a locked test set and a frozen corpus snapshot: ingestion → keyword search → vector search + RRF → reranker → a plain pipeline (6a) → the agent (6b), which must beat it → UI and deployment → eval gate → ablations and write-up. Decisions already made are indexed in `docs/DECISIONS.md`; scores live in `evals/results/README.md`.

## Decisions still to make (each gets options + the owner's OK + an ADR)
- **Models per agent role** and **conversation-memory store** (step 6a).
- **Number citations** and **XBRL facts stage B** (step 6a, ADR 0035, 0037).
- **Structured report facts** (step 6b): DART's DS002 (report facts such as dividends, share counts, buybacks, shareholders, pay) and DS005 (event terms) as exact data behind a `get_report_facts` tool, in one new table (migration the owner approves), also used to check numbers during claim verification (`research/findings/dart-api.md`). Not adopted until that ADR.
- **Hosting** for the API, embedding model, reranker and frontend (step 7); the database likely needs Supabase Pro (ADR 0018).

## Phases

Finished phases, one line each (tasks and done notes: `tasks/done.md`):
- **Phase 0: Setup** (done): pytest + ruff, `/constraints` (fast check as a post-edit hook, task check per task), CI running the full check on every push.
- **Phase 1 = Build step 2: Ingestion** (done, merged 2026-11-25): corpus selection (30 companies, regular + event filings), XML → markdown with tables on a grid, section-aware chunks with metadata and contextual headers, structured financials, parser coverage check.
- **Phase 2 = Build step 3: Keyword search + eval harness** (done, merged 2026-11-25): oversized rows split, Korean BM25 in Postgres (ADR 0027), eval harness + corpus snapshot, locked test set (123 questions), baseline rows 1 and 1p, caption-only chunks joined.
- **Phase 3 = Build step 4: Vector search + RRF** (done, merged 2026-11-27): per-sub-question scoring (ADR 0034), BGE-M3 (ADR 0036), XBRL spike (ADR 0037), RRF k = 40 with vector × 2 (ADR 0038), filtered HNSW scan (ADR 0039), table text stays full (ADR 0040), query-rewrite rows.

### Phase 4 = Build step 5: Reranker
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

### Phase 5 = Build step 6a: Plain pipeline (the baseline the agent must beat, ADR 0035)
Inputs gathered earlier: `research/findings/corpus-stats.md` (company aliases such as NC = 엔씨소프트; `get_financials` matches accounts by `account_id`, falls back to `CIS` when there's no `IS`, banks need their own accounts, Q4 alone = FY − Q3). Search recall is measured with the pipeline's own resolved filters beside the step 4–5 ceiling rows. Models per role (ADR), each with a fallback model (ADR 0029) → model-call layer: timeouts, limited retries, fallback, structured outputs (Pydantic schemas), prompts laid out for caching (fixed parts first), untrusted text marked as data, and the git commit + model ids recorded on every trace and eval result (SPEC §10.3, §10.4) → company alias list + period and date-range resolver (pure code, tested; date ranges for event questions) → query-understanding node in one call (follow-ups made standalone, typed form, 1–3 report-term queries; ask back via LangGraph `interrupt`; refuse; visitors' text marked as data with `<`/`>` escaped) → one search per sub-question over the report-term queries **and** the question itself (task 4.9), reranked against the question (ADR 0041) → the RRF merge read again on this pool (ADR 0038's note) → **number citations ADR** (figure → statement-table chunk mapping, one method for `get_financials` figures and XBRL facts) and `get_financials` (several periods and companies per call) → **XBRL notes facts, staged** (ADR 0037): stage A, no migration: a `get_facts(company, period, query, basis)` prototype reading the cached XBRL ZIPs, each fact mapped in memory to the note-table chunk that shows it (value at the table's unit, period check, labels; small values need label agreement; keyed on `(rcept_no, chunk_index)`; facts with no clear chunk cited by the notes section + filing link, marked as DART data) → **notes diagnostic set** (12–15 notes questions, half numbers and half prose, written blind, its own file beside the locked test set; scored with and without `get_facts`) → stage B only if stage A shows facts help (the owner's call on the paired outcomes): `xbrl_facts` table (migration the owner approves, doubt review), the main ingest reads the cached ZIPs (statements-only filings logged; the grid parser stays the fallback) → `calculate` (fixed operations over cited figures, exact decimals, units; ADR 0042) and source ids on every search and `get_financials` result, rendered into citations by code (ADR 0042) → generation with citations in the question's language, each linking to the filing on DART (ADR 0021), with the page only where the filing's page breaks are per page (ADR 0025: per-filing flag + threshold check, migration the owner approves) → claim verification (answer / partial / refuse; numbers checked against the structured financials), logging what each step dropped → AI judge on a different model from the answer model (own prompt; Ragas/DeepEval only if better) → conversation memory → **refusal and clarify probe set** (`evals/probes.jsonl`, 30–40 questions; the owner approves templates, a fresh blind agent writes them, the owner checks every outcome; ADR 0034) → the reranker's final score cutoff and its refusal side set on the probe set, and the evidence-check rule (reranker score, or a hybrid-rank rule if step 5 dropped the reranker's order; ADR 0041) → answer-level eval runner (outcomes with Wilson intervals, number checks, judge scores, cost, latency) → Langfuse traces → **checkpoint 6a** with full eval run (first answer-level row; answer targets A1–A9 confirmed or moved). Skills: `langchain-build-agent` (with the ADR 0014 override), `source-driven-development` (LangGraph, Langfuse), `api-and-interface-design` (tools, eval format), `observability-and-instrumentation`, `security-and-hardening` (untrusted text in prompts), `claude-api` if a Claude model is chosen, `documentation-and-adrs`, `doubt-driven-development` (models per role, number citations, outcome logic, probe-set design).

### Phase 5b = Build step 6b: The agent
Structured report facts ADR (DS002/DS005: which items, citations) + its migration and fetch → tools (`search_filings`, `get_financials`, `list_filings` with events by date and type, `list_sections` / `read_section`, `get_table`, `ask_user` from the loop (once per question, cap in code), `calculate` (built in 6a), `get_facts` if built in 6a, and `get_report_facts` if the ADR adopts it; the structured-facts ADR decides whether XBRL and DS002/DS005 facts share one design) → router (rules first) + planner (splits only what tools can't batch) → research loops per sub-question run in parallel (`Send`), with step/time/cost caps and a best-effort step when caps are hit → rule-first evidence check + retry ≤2 → each component compared with 6a on the same questions → FastAPI with streaming (graph cancelled when the client disconnects), rate limiting, cost cap, Langfuse, logging → Docker → **checkpoint 6b** with full eval run (A10: the agent beats 6a on comparison and multi-year questions). Skills: `langchain-build-agent` (with the ADR 0014 override), `source-driven-development` (LangGraph), `api-and-interface-design` (tools, FastAPI), `observability-and-instrumentation`, `security-and-hardening` (rate limits, input handling), `documentation-and-adrs`, `doubt-driven-development` (agent caps, evidence check, structured-facts ADR).

### Phase 6 = Build step 7: UI + deployment
Frontend scaffold (Next.js + Astryx in `frontend/`) → three-column UI with live agent steps, citations with DART links, partial/refusal/clarify states, source viewer and retrieval trace (Korean + English labels) → footer (DART source, no accuracy guarantee, not investment advice) and the OpenDART must-dos (`research/findings/opendart-terms.md`: key server-side, no DART proxy, short cited excerpts, non-commercial) → scheduled rolling ingest for the hosted database (never triggered by visitors) + the event-correction rule → one-page README with results so far → accessibility check → **security pass** (`security-and-hardening`) → **The owner runs `/ship`** → deploy → **checkpoint 7** with full eval run against the deployed system. Skills: `astryx`, `agent-skills:frontend-ui-engineering`, `accessibility-engineering`, `security-and-hardening`, `shipping-and-launch` (via `/ship`), `observability-and-instrumentation`, `doubt-driven-development` (security pass, hosted ingest that deletes filings).

### Phase 7 = Build step 8: Eval gate
Fast eval subset → add it to the CI workflow, failing the build when scores drop below the saved baseline → **checkpoint 8**. Skills: `ci-cd-and-automation`.

### Phase 8 = Build step 9: Ablations and write-up
Ablation runs (the step 6a pipeline as its own row; planner/router, evidence check + retry, numbers tool, XBRL facts tool, section tools, `calculate`, `get_table`, loop ask-back (ADR 0042), structured report facts, claim verification off one at a time) → judge check (~20 hand-scored answers) → held-out vs. development scores side by side (ADR 0020) → failure write-up (5 worst) → README, portfolio card, demo video → **checkpoint 9** with the final full eval run. Skills: `documentation-and-adrs` (write-up, README).

### Phase 9 = Build step 10 (optional): Caching

Every checkpoint: `/review` first, then `/code-simplify` on flagged files if it found unnecessary complexity (full test suite afterwards), then the owner's review. Nothing moves past a checkpoint without the owner's approval.

## Risks and mitigations
Open risks only; settled ones are in `tasks/done.md` and the ADRs.

| Risk | Impact | Mitigation |
|---|---|---|
| Search scores assume perfect routing: the `ps` rows search the expected sources' company × period, so real recall is lower once query understanding picks them | High | Labelled as a ceiling in `evals/results/README.md`; step 6a measures recall with its own resolved filters beside the ceiling |
| Query understanding resolves the wrong company or period, and everything after it is confidently wrong | High | Resolution in code (alias list, date rules), not the model; its own test-set type and metric; ask back when ambiguous |
| BGE-M3 and the reranker run on CPU in the deployed app; latency there is unmeasured | Med | Step 5 uses an M5 CPU proxy (ADR 0041); step 7 measures on the chosen host and retunes input length if needed |
| Agent latency and cost on a public demo | Med | Router keeps simple questions to one round; per-question step/time/cost caps; daily cost cap; latency reported by route |
| Notes tables flood or hide results (hardest passages for search) | Med | Section and basis metadata; XBRL facts staged at 6a (ADR 0037) |
| Quarterly reports mix three-month and year-to-date figures | Med | Both labelled in chunks and the `financials` table; recent-quarter questions check it |
| 81 Korean questions decide every layer, so the system slowly tunes to them | Med | Paired tests, rules fixed before results, held-out set scored only at steps 7 and 9 |
| Test questions drift toward what the system already handles | Med | Written blind; locked; held-out written by a fresh agent (ADR 0020, 0024) |
| Full eval runs cost money | Med | Full runs only at checkpoints; CI uses a small subset; cost recorded per run |

Open questions live in `.ade/state.md`.
