# Implementation Plan: Ask DART

Phases = build steps from `SPEC.md` §13. Tasks with acceptance boxes live in `tasks/todo.md`, the only place work gets ticked. `todo.md` holds the current step's tasks only, written from the outline below when the step starts, each with a `Skills:` line; finished steps move to `tasks/done.md`.

## Overview
Ask DART answers questions over 30 companies' DART filings (486 filings: regular reports and major-event reports), citing every claim and refusing when the filings don't support an answer. Built layer by layer, each layer scored on a locked test set and a frozen corpus snapshot: ingestion → keyword search → vector search + RRF → reranker → a plain pipeline (6a) → the agent (6b), which must beat it → UI and deployment → eval gate → ablations and write-up. Decisions already made are indexed in `docs/DECISIONS.md`; scores live in `evals/results/README.md`.

## Decisions still to make (each gets options + the owner's OK + an ADR)
- **Models and caps for 6b's new roles** (router, planner, research loop, evidence grader, best-effort; task 6b.2). ~~**A10's measure with each component's keep rule** (task 6b.1)~~ (decided: ADR 0060).
- ~~**Number citations** and **XBRL facts stage B** (step 6a, ADR 0035, 0037)~~ (decided: number citations ADR 0049; stage B not taken, ADR 0037 Outcome).
- **Structured report facts** (step 6b): DART's DS002 (report facts such as dividends, share counts, buybacks, shareholders, pay) and DS005 (event terms) as exact data behind a `get_report_facts` tool, in one new table (migration the owner approves), also used to check numbers during claim verification (`research/findings/dart-api.md`). Adopted by ADR 0068: built as 6b.10d–e after 6b.11, judged by the keep read at checkpoint 6b.
- **Hosting** for the API, embedding model, reranker and frontend (step 7); the database likely needs Supabase Pro (ADR 0018).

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

### Phase 5 = Build step 6a: Plain pipeline (the baseline the agent must beat, ADR 0035; done, merged 2026-12-02)
Tasks 6a.0–6a.16 in `tasks/todo.md` (`/agent-skills:plan`, 2026-11-28, revised after a fresh-context review), plus checkpoint 6a's fixes and decisions 6a.17–6a.22, on branch `step6a/pipeline`, with five light checkpoints (6a-A to 6a-E) before checkpoint 6a. The outline below is what the tasks cover.
Inputs gathered earlier: `research/findings/agentic-rag-references.md` (citation checks, number checks, oracle runs, loop limits) and `research/findings/corpus-stats.md` (company aliases such as NC = 엔씨소프트; `get_financials` matches accounts by `account_id`, falls back to `CIS` when there's no `IS`, banks need their own accounts, Q4 alone = FY − Q3). Search recall is measured with the pipeline's own resolved filters beside the step 4–5 ceiling rows. Models per role (ADR), each with a fallback model (ADR 0029) → model-call layer: timeouts, limited retries, fallback, structured outputs (Pydantic schemas), prompts laid out for caching (fixed parts first), untrusted text marked as data, and the git commit + model ids recorded on every trace and eval result (SPEC §10.3, §10.4) → company alias list + period and date-range resolver (pure code, tested; date ranges for event questions) → query-understanding node in one call (follow-ups made standalone, typed form, 1–3 report-term queries; ask back via LangGraph `interrupt`; refuse; visitors' text marked as data with `<`/`>` escaped) → one search per sub-question over the report-term queries **and** the question itself (task 4.9), reranked against the question (ADR 0041) → the RRF merge read again on this pool (ADR 0038's note) → **number citations ADR** (figure → statement-table chunk mapping, one method for `get_financials` figures and XBRL facts) and `get_financials` (several periods and companies per call) → **XBRL notes facts, staged** (ADR 0037): stage A, no migration: a `get_facts(company, period, query, basis)` prototype reading the cached XBRL ZIPs, each fact mapped in memory to the note-table chunk that shows it (value at the table's unit, period check, labels; small values need label agreement; keyed on `(rcept_no, chunk_index)`; facts with no clear chunk cited by the notes section + filing link, marked as DART data) → **notes diagnostic set** (12–15 notes questions, half numbers and half prose, written blind, its own file beside the locked test set; scored with and without `get_facts`) → stage B only if stage A shows facts help (the owner's call on the paired outcomes): `xbrl_facts` table (migration the owner approves, doubt review), the main ingest reads the cached ZIPs (statements-only filings logged; the grid parser stays the fallback) → `calculate` (fixed operations over cited figures, exact decimals, units converted by a named step, tested on 3-step chains; ADR 0042) and source ids on every search and `get_financials` result, rendered into citations by code (ADR 0042), near-miss id formats repaired before an unknown id drops its claim → generation with citations in the question's language, each linking to the filing on DART (ADR 0021), with no page (ADR 0052: the threshold check found no filing whose page breaks match its printed pages) → claim verification (ADR: claims checked for citation recall and precision the ALCE way, at most 3 ids per claim, unneeded ids dropped; numbers compared on value, unit, sign and period with a tolerance fixed before the first run; answer / partial / refuse), logging what each step dropped → AI judge on a different model from the answer model (own prompt, checked with Cohen's kappa against blind agent scorers with control claims, ADR 0054; Ragas/DeepEval only if better) → conversation memory → **refusal and clarify probe set** (`evals/probes.jsonl`, 30–40 questions; the owner approves templates, a fresh blind agent writes them, the owner checks every outcome; ADR 0034) → the reranker's final score cutoff and its refusal side set on the probe set, and the evidence-check rule (reranker score, or a hybrid-rank rule if step 5 dropped the reranker's order; ADR 0041) → answer-level eval runner (outcomes with Wilson intervals, the confidently-wrong rate as its own number, number checks, judge scores, cost, latency, and an oracle-evidence run that splits search misses from generation and verification misses) → Langfuse traces → **checkpoint 6a** with full eval run (first answer-level row; answer targets A1–A9 confirmed or moved). Skills: `langchain-build-agent` (with the ADR 0014 override), `source-driven-development` (LangGraph, Langfuse), `api-and-interface-design` (tools, eval format), `observability-and-instrumentation`, `security-and-hardening` (untrusted text in prompts), `claude-api` if a Claude model is chosen, `documentation-and-adrs`, `doubt-driven-development` (models per role, number citations, outcome logic, probe-set design).

### Phase 5b = Build step 6b: The agent (in progress, branch `step6b/agent`)
Tasks 6b.0–6b.18, 6b.3a and 6b.10a–6b.10e in `tasks/todo.md` (6b.3b deferred, below) (`/agent-skills:plan`, 2026-12-02, revised the same day after a fresh-context review: 11 findings, all taken), with three light checkpoints (6b-A to 6b-C) before checkpoint 6b.
```
6b.0 chunk fix ─ 6b.1 A10 + keep rules ADR ─ 6b.2 roles, caps, budget ADR ─ 6b.3 re-chunk + 6a rerun ─ CP A
   ─ 6b.3a passage-number ADR + generate fixes + drop topics ─ 6b.4 tool use, concurrent ─ 6b.5 search for parallel loops ─ 6b.6 tools ─ 6b.7 agent mode + eval format
   ─ 6b.8 research loop (simple route) ─ 6b.9 evidence check + retry ─ CP B (go/no-go)
   ─ 6b.11 router + planner + Send ─ 6b.12 browsing tools ─ 6b.12a comparison citations + calculate ─ 6b.13 get_table ─ 6b.14 Postgres memory ─ 6b.15 ask_user ─ CP C
   ─ 6b.16 FastAPI streaming ─ 6b.17 guardrails ─ 6b.18 Docker ─ checkpoint 6b
alongside 6b.4–6b.9: 6b.10 structured report facts (adopted at CP B, ADR 0068; built as 6b.10d–e after 6b.11, before CP C)
after CP B: 6b.10a lead-following set ADR + scan ─ 6b.10b set written and locked (owner) ─ 6b.10c eval code; read at checkpoint 6b and step 7
```
**Deferred (owner, 2026-12-03): 6b.3b**, figures read by code from three standard DART tables (ADR 0063, accepted). The owner counted 3 of 158 questions missed for a calculation from a text table, against 35 misses with other causes, so the readers aren't worth building before the agent. Its task stays in `tasks/todo.md` for step 9's failure write-up or later.

Why this order:
- **The table chunk fix comes first** (checkpoint 6a decision: cmp-007 and num-010 came from a table cut off from its note). The re-chunk covers only the stored filings, with no DART list calls, so no new filing enters.
- **A10's measure, each component's keep rule and the step's spending plan are fixed before any result on the new chunks is read**, as ADR 0041 and 0055 were. The baseline is a pipeline-mode run on the same commit as the agent run.
- **The riskiest pieces come first:** tool calling through our model-call layer, safe under parallel calls, and Voyage pacing and caching for parallel loops. The simple route follows, with a go/no-go at CP B.
- **6a's runs put most misses on generation and verification, not search** (`evals/results/README.md`). So A10 has to come from planning and focused research per sub-question. A10 is in-sample; step 7's held-out run adds the out-of-sample read.
- **The probe judging half is read once, at checkpoint 6b** (ADR 0055 decision 9).
- **Postgres memory (ADR 0045) comes before loop ask-back,** which has to resume mid-research.
- **Serving waits** until the owner has decided which components stay.
- **A lead-following set (6b.10a–c, owner, 2026-12-03)** adds one reported row where an agent should pay: the answer sits in a source named only in another. The locked test set has few such questions. Its rules are fixed by ADR before any question is written; the held-out half is drafted blind and read at step 7. Description, not a verdict; A10 is unchanged.

Skills: `langchain-build-agent` (with the ADR 0014 override), `source-driven-development` (LangGraph, both SDKs' tool use, Voyage, FastAPI), `api-and-interface-design` (tools, eval format, FastAPI), `observability-and-instrumentation`, `langfuse`, `performance-optimization` (pacing), `security-and-hardening` (rate limits, input handling), `documentation-and-adrs`, `doubt-driven-development` (agent caps, evidence check, A10 rule, structured-facts ADR, re-chunk), `supabase` (memory migration).

### Phase 6 = Build step 7: UI + deployment
Frontend scaffold (Next.js + Astryx in `frontend/`) → three-column UI with live agent steps, citations with DART links, partial/refusal/clarify states, source viewer and retrieval trace (Korean + English labels) → footer (DART source, no accuracy guarantee, not investment advice) and the OpenDART must-dos (`research/findings/opendart-terms.md`: key server-side, no DART proxy, short cited excerpts, non-commercial) → scheduled rolling ingest for the hosted database, report facts included if ADR 0068's keep read keeps them (never triggered by visitors) + the event-correction rule → one-page README with results so far → accessibility check → **security pass** (`security-and-hardening`) → **The owner runs `/ship`** → deploy → **checkpoint 7** with full eval run against the deployed system, including the held-out run's paired agent-vs-pipeline read on its comparison and multi-year questions (A10 out of sample, task 6b.1; pipeline mode stays in the code for it) and the lead-following set's held-out half under the same rule (6b.10a). Skills: `astryx`, `agent-skills:frontend-ui-engineering`, `accessibility-engineering`, `security-and-hardening`, `shipping-and-launch` (via `/ship`), `observability-and-instrumentation`, `doubt-driven-development` (security pass, hosted ingest that deletes filings).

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
| A10 has little headroom: on the 34 comparison and multi-year questions 6a was judged correct 21 times, and 24 with the gold evidence; run-to-run variance is a few questions | High | A10's measure, repeat runs and same-commit baseline fixed before any result is read (6b.1); go/no-go at CP B; held-out read at step 7; the agent targets planning and per-sub-question generation, not only search; a miss means simplify (ADR 0035) |
| Full eval runs cost money; 6b's runs may outgrow the month's Anthropic $25 and Voyage's free allowance, and parallel loops hit Voyage's rate limit | High | 6b.2's run-by-run spending plan; rerank and judge caches on disk; Voyage pacing in process (6b.5); full runs only at checkpoints; cost recorded per run |

Open questions live in `.ade/state.md`.
