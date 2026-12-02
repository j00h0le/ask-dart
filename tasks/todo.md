# Tasks

The only place work gets ticked. Each task ends with one commit (change + tests + ticked boxes + a 1–3 line done note). Phases and the outline for later steps: `tasks/plan.md`. Finished steps (1–5, setup) move to `tasks/done.md` at their checkpoint.

Each task's `Skills:` line lists what to load before starting it, on top of the `/build` pair (`agent-skills:incremental-implementation` + `agent-skills:test-driven-development`), which every task uses even when started without `/build`.

Commands used below: `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .` (exist after task 0.1).

---

## Build step 6a: Plain pipeline (branch `step6a/pipeline`)

Planned 2026-11-28 (`/agent-skills:plan` with `planning-and-task-breakdown`), revised the same day after a fresh-context review (18 findings, all taken). The baseline the 6b agent must beat (ADR 0035): understand → one search per sub-question → generate with citations → verify, as an explicit LangGraph `StateGraph` with caps in code (ADR 0014). Order: decisions and pure code first; then the measurable pieces before any answer exists (query understanding, recall with resolved filters, the figure-to-chunk map); then the answer path; then the answer-level eval. The probe set and the notes set need the owner's time, not the code, so they run alongside (6a.2a, 6a.2b). ADRs are numbered when written. Every task that calls a model runs under the per-run spend cap from 6a.0 (enforced in 6a.1). A8's "first streamed step" waits for streaming in 6b; 6a reports full-answer latency.

```
6a.0 decisions ─ 6a.1 model layer ─┐
6a.2 resolvers ────────────────────┴─ CP A ─ 6a.3 understand ─ 6a.4 search ─ 6a.5 figure map ADR ─ CP B
   ─ 6a.6 get_financials ─ 6a.7 calculate ─ 6a.8 generate + graph ─ CP C
   ─ 6a.9 verify ─ 6a.10 memory + ask-back ─ 6a.11 pages (none) ─ CP D
   ─ 6a.12 judge ─ 6a.13 cutoff rule ADR ─ 6a.14 answer runner ─ CP E
   ─ 6a.15 get_facts stage A ─ 6a.16 Langfuse ─ checkpoint 6a
alongside (done 2026-11-30): 6a.2a probe format + probes · 6a.2b notes set
```

### Task 6a.0: Models, spending limit, memory store, traces (decisions)
- [x] ADR: model and fallback per role (understand, generate, verify, judge; the judge differs from the answer model, SPEC §12.3) with prices; the monthly API spending limit, a per-question cost cap and a per-eval-run cap (A9); fallback from another provider (a second key) or another Claude model (ADR 0029)
- [x] ADR: conversation memory store (in-memory, LangGraph's Postgres saver, or a table of our own; a Postgres choice means tables made by a migration with RLS on, ADR 0016) and Langfuse (cloud or self-hosted; what a trace may hold, since visitors' questions leave for a third party)
- [x] Dependencies added with the owner's OK (`langgraph`, `anthropic` into the main list, any second-provider SDK, checkpointer, `langfuse`), versions checked against current docs
- Why first: every later task calls a model, and the spending limit bounds every eval run
- Verify: docs lint + `uv sync`; `scripts/check.sh task`
- Files: `docs/adr/*` (two new), `docs/DECISIONS.md`, `pyproject.toml`, `uv.lock`
- Skills: `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (choosing a model), `agent-skills:source-driven-development` (LangGraph, Anthropic SDK, Langfuse), `agent-skills:security-and-hardening` (trace contents, data sent to providers), `claude-api`
- Depends on: checkpoint 5 · Size: S
- Done 2026-11-28: ADR 0044 (Haiku 5.5 answers, Sonnet 5.5 judges with no fallback, gpt-5-mini backs up the pipeline; ~$0.04 a question with thinking counted; $30 a month split Anthropic $25 / OpenAI $3 / Voyage $2) and ADR 0045 (checkpointer in memory in 6a, Postgres in a private schema in 6b; Langfuse Cloud Hobby). Doubt review: 18 findings, all taken (the first cost table left out thinking). Added `anthropic` (now main), `openai`, `langgraph`, `langfuse`.

### Task 6a.1: Model-call layer
- [x] `backend/llm/`: a call per role with a timeout under the per-question time cap, retries only on errors that can pass (rate limit, 5xx, dropped connection), then the role's fallback; Pydantic structured outputs, a schema failure is an error (SPEC §10.3)
- [x] Prompts in files, fixed part first (cache-friendly); untrusted text wrapped as data with `<`/`>` escaped; each call returns usage, cost, latency, model id, fallback used; a spend budget object stops a question or an eval run at its cap (6a.0)
- [x] A run record (git commit, prompt files' hash, model id per role, embedding model, reranker) for traces and eval results (SPEC §10.4, §12.5); fake-client tests cover retry, fallback, schema failure, timeout, budget stop
- Verify: `uv run pytest tests/test_llm.py`
- Files: `backend/llm/__init__.py`, `backend/llm/call.py`, `backend/llm/prompts.py`, `backend/llm/record.py`, `tests/test_llm.py` (also `backend/llm/settings.py`, ADR 0046)
- Skills: `claude-api`, `agent-skills:source-driven-development` (structured outputs in each SDK), `agent-skills:api-and-interface-design`, `agent-skills:security-and-hardening` (untrusted text), `agent-skills:observability-and-instrumentation`, `agent-skills:doubt-driven-development` (caps)
- Depends on: 6a.0 · Size: M
- Done 2026-11-29: `call(role, prompt, user, schema, budgets)` with fallback, stops and per-role counts; 81 tests on fakes and stand-in HTTP for both SDKs. Surprises: Anthropic's `parse` reads a refusal as a schema error; spend limits arrive as 429s; SDK retries can't hold a deadline (ADR 0046). Doubt review: 24 found, 14 fixed; the hard 60 s stop moves to 6a.8. Review 6a-A: auth stops drop the provider's text (it can echo the key).

### Task 6a.2: Company and period resolvers (pure code)
- [x] Alias list: every corpus company's names from `corpCode.xml` (Korean, English, stock code) plus nicknames (삼전, 하이닉스, NC = 엔씨소프트); an ambiguous name (LG, SK) returns candidates; a name outside the corpus returns "not covered"
- [x] Periods against the snapshot's "as of" date: 작년, 최근, 3분기, 상반기, FY and quarter labels, multi-year spans → corpus period labels; event questions → a date range; a period the corpus lacks is reported missing, never guessed
- [x] A test resolves the company and period words written in each development question to its gold `query`; mismatches listed, unit tests per rule
- Verify: `uv run pytest tests/test_resolve.py`
- Files: `backend/agent/resolve.py`, `backend/agent/aliases.json`, `tests/test_resolve.py`
- Skills: `agent-skills:api-and-interface-design` (the resolved form other nodes read)
- Depends on: checkpoint 5 (parallel with 6a.0–6a.1) · Size: M
- Done 2026-11-29: `find_companies`/`resolve_company` (covered / ambiguous / not covered; Korean particles checked, so LG전자 isn't LG) and `resolve_periods` (labels, or a date range for events; `missing` for what the corpus lacks; notes for defaults, Q4, H2). 91 of 94 non-follow-up dev questions match gold; the 3 left are gold judgement calls, listed in the test. Follow-ups wait for 6a.3's rewrite. 전년 is only a comparison base.
  Checkpoint 6a-A review fixes: a bare quarter or half takes the year named before it (else bare ones share the latest year); two-digit years, 3Q25/1H 2026, months; quarters, halves and months narrow event ranges; unreadable period words come back `unresolved`, not defaulted; pre-corpus years the 2023 report's earlier columns still show resolve to it; possessive particle match (was exponential); atomic, checked alias refresh. The dev-set test now checks `missing` exactly and found `par-003` (gold keeps its gap in prose; listed). 164 tests.

### Task 6a.2a: Probe set (alongside; owner's time)
- [x] Format: `evals/testset.py` accepts a `probe` set, a not-covered company marker, ambiguous-name candidates and out-of-range period labels (2026Q4, 2020FY; 2021–2022 resolve to the 2023 report's earlier columns, task 6a.2); ADR amending ADR 0031; the floor guard locks `evals/probes.jsonl`
- [x] Templates for 30–40 probes (SPEC §12.2: companies outside the corpus, uncovered periods, false premises, near-miss metrics, ambiguous names), with expected outcomes and a tuning/judging split marked per probe (6a.13), approved by the owner in a probes section of `evals/templates.md`
- [x] A fresh agent blind to the code and the development questions writes the probes; the owner checks every expected outcome; locked (`evals/README.md` change log)
- Verify: `uv run pytest tests/test_evals.py tests/test_floor_guard.py`; owner's check recorded
- Files: `evals/testset.py`, `evals/templates.md`, `evals/probes.jsonl`, `scripts/floor_guard.py`, `tests/test_floor_guard.py`
- Skills: `agent-skills:doubt-driven-development` (probe-set design), `agent-skills:api-and-interface-design` (test set format)
- Depends on: checkpoint 5 · Size: M
- Done 2026-11-30: `evals/probes.jsonl`, 40 probes in 20 matched pairs (each half: refuse 7, answer 7, partial 3, clarify 3; 3 English), 26 companies, every quote found; format and split in ADR 0047. Template doubt review (10 findings, all taken): controls and a covered-but-absent kind added, subsidiaries not "uncovered", matched pairs, the split binds every probe-driven change. Surprise: Q3 reports print last year's quarter-end cash and equity; resolver gaps (작년 3분기, 10년 전) moved to 6a.3.

### Task 6a.2b: Notes diagnostic set (alongside; owner's time)
- [x] 12–15 notes questions, half numbers and half prose (ADR 0037), templates approved by the owner in a notes section of `evals/templates.md`, written blind by a fresh agent in the test set format, its own file beside the locked set
- [x] The owner checks every answer; locked like the probes
- Verify: `uv run pytest tests/test_evals.py`
- Files: `evals/templates.md`, `evals/notes_set.jsonl`, `scripts/floor_guard.py`, `evals/README.md`
- Skills: `agent-skills:doubt-driven-development` (scoring design)
- Depends on: 6a.2a (format) · Size: S
- Done 2026-11-30: `evals/notes_set.jsonl`, 15 questions (10 numbers, 5 prose) across 13 companies, 4 on the 별도 basis, every number off the statement face and every quote found. The stage B rule was set before any run (owner: at least 2 more number questions right and cited, no losses on prose or the locked set's notes questions); `get_facts` is frozen before scoring; loose citations counted apart.

### Checkpoint 6a-A: foundations
- [x] Decisions in; model-call layer and resolvers tested; the owner approves before the pipeline is built
- Done 2026-11-29: `/review` (two fresh-context reviewers): 6a.1 approved, 6a.2 changes requested; fixes in e4ed394. Owner approved.

### Task 6a.3: Understand node
- [x] One structured call returns the query form: standalone question (thread history), companies and periods as written, basis, metric, intent (lookup / comparison / trend / out of scope), language, optional section, 1–3 report-term queries; the resolvers turn it into corp codes and period labels or a date range
- [x] Outcome in code: proceed, ask back (ambiguous company, with options) or refuse (not covered, out of scope), each with its reason
- [x] `evals.understand`: company / period / basis accuracy against the gold `query`, ask-back and refuse decisions, cost; on the development set, and the probe set (A6); saved to `evals/results/`
- [x] Resolver fixes found by 6a.2a: last year's Q1/H1/Q3 flows read from this year's report for that quarter (balances stay missing except cash and equity; owner, 2026-11-30); "10년 전" read as a year, not the latest report; 현대 stays a group name (owner). Probe-driven changes use the probes' tuning half only (ADR 0047)
- Watch (6a.2a review, left for this task): the owner approved the probes' outcomes from a summary, not their gold `query` lines; when `evals.understand` first runs on the probes, a mismatch may be a gold error (fix through the change log, owner's OK; e.g. `pr-e3-j` lacks the "other 현대 companies not covered" option `pr-e1-t` has). Last year's Q3 flows vs balances depends on the item asked, so the period resolver alone can't decide it
- Verify: `uv run pytest tests/test_understand.py`; `uv run python -m evals.understand`
- Files: `backend/agent/understand.py`, `backend/agent/prompts/understand.md`, `evals/understand.py`, `tests/test_understand.py`
- Skills: `langchain-build-agent` (with the ADR 0014 override), `agent-skills:api-and-interface-design`, `agent-skills:security-and-hardening` (visitor text as data)
- Depends on: checkpoint 6a-A · Size: M
- Done 2026-11-30: `understand()` = one Haiku call + pure `interpret()` (proceed / ask back / refuse, reasons in code); single-turn questions resolve from their own words. A6 (143 questions, $0.017): company 1.00, period 0.97 dev / 0.95 probes, basis 0.89 / 0.93, decisions and ask-backs right; every miss left is a gold call (listed in `evals/results/README.md`). Resolver: `prior_year_columns`, N년 전. Doubt review: 8 found, 5 fixed (N년 전통, slow regex on long input, empty rewrites, made-up names).
  Checkpoint 6a-B review fixes: every company name must be written by the visitor (question, or history for a follow-up), so the model can't pick one and the LG in LG화학 isn't a group; "N년 전" takes only particles or a stop after 전 (전체, 전략, 전환 were read as years ago, a regression), unread forms (삼 년 전, 두 해 전) ask back; question and the latest 6 turns cut before the model; eval prints errors. The old run's forms re-interpreted: 0 of 143 outcomes change.

### Task 6a.4: Search node with resolved filters
- [x] One search per resolved company × period over the report-term queries and the question, reranked against the question, top 5 with the provisional cutoff; each passage carries a source id (`rcept_no`, chunk index) and its scores; passages under the cutoff logged as dropped
- [x] Recall row with the pipeline's own resolved filters and rewrites beside the 3ps-rq ceiling, the outer RRF merge read again on this pool (ADR 0038's note); rows in `evals/results/rows.json`
- [x] Voyage rate limits on the request path settled with the owner (pacing, one retry or a higher tier), tested with a fake reranker; reranker fallbacks counted
- Verify: `uv run pytest tests/test_retrieve.py tests/test_resolved_eval.py`; `uv run --group embed python -m evals.run --layer hybrid --resolved --rerank`
- Files: `backend/agent/retrieve.py`, `evals/run.py`, `evals/results/rows.json`, `tests/test_retrieve.py` (also `evals/resolved.py`, `tests/test_resolved_eval.py`, `backend/search/rerank.py`, ADR 0048)
- Skills: `agent-skills:api-and-interface-design` (the `search_filings` shape 6b reuses), `agent-skills:source-driven-development` (Voyage limits)
- Depends on: 6a.3 · Size: M
- Done 2026-11-30: `search_filings` + `retrieve` (top 5, provisional cutoff, source ids, drops logged, ≤ 6 searches); `--resolved` eval. Row 6a-rr vs 3ps-rq: R@5 −0.003, R@10 −0.053 [−0.103, −0.016] (6 worse: 2 gold period calls, 4 short queries). Owner chose one retry inside 2 s (ADR 0048): 23 of 149 calls served by it, 2 fell back (was 10).
- Surprise: the understand node's queries are fewer and shorter than task 4.9's rewrites; basis filters only when written (별도-only companies).
  Checkpoint 6a-B review fixes: a retry that ends in a malformed or miscounted reply is counted as retried (ADR 0048 decision 3); `--resolved` refuses a rerank depth other than the node's and records the node's settings only when reranked; a test that `retrieve` passes `base` to every search.

### Task 6a.5: Number citations ADR and figure map
- [x] ADR: a figure (from `get_financials` or an XBRL fact) maps to the statement or note table chunk that shows it (value at the table's unit, period check, labels; ADR 0035, ADR 0037 item 9); no match → statement section + filing link, marked as DART data, counted apart for A1
- [x] Measured before it stands: hit rate on the development set's expected `figures`; doubt review findings in the ADR
- Verify: `uv run pytest tests/test_figure_map.py`; `uv run pytest -m integration tests/test_figure_map.py`
- Files: `docs/adr/*` (new), `docs/DECISIONS.md`, `backend/agent/figure_map.py`, `tests/test_figure_map.py`
- Skills: `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (number citations)
- Depends on: checkpoint 6a-A · Size: M
- Done 2026-11-30: ADR 0049 (proposed): cite the statement cell on exact label, value at the table's unit, current-period column; else section + DART data. 68/68 dev figures, 99.65% of corpus statement figures; wrong-amount controls ≤ 0.2%. Also `evals/figure_map.py`. Doubt review: 7 findings, all taken (labels gated, cell in the citation, CIS table, titles fail closed).
- For 6a.6: 별도 figures and prior-year quarter columns have no `financials` row (num-008, rq-001).
  Checkpoint 6a-B review fixes: each figure has its own source id (cell `#chunk:rNcM`, or `#finN:kind` for a fallback) beside the chunk id, plus the printed value, unit and a fallback reason; `map_figures` maps several filings, reading each once, and refuses cross-filing figures; figures carry `line_no` and `account_id`; annual income test; dead title exclusion removed. Rerun: same numbers.

### Checkpoint 6a-B: measured before answering
- [x] Query-understanding accuracy, recall with resolved filters and the figure map's hit rate read with the owner; approval before the answer path
- Approved 2026-11-30 by the owner, with ADR 0049, after `/review` (6a.4 passed; 6a.3 and 6a.5 had 2 required findings each, all fixed in the review-fix commit). The quarter-label question it left open was settled in 6a.6 (`PeriodResolution.asked`).

### Task 6a.6: get_financials
- [x] `get_financials(companies, periods, accounts, basis)`: several companies and periods per call, accounts by XBRL `account_id` first, `CIS` when there's no `IS`, banks' own accounts, Q4 = FY − Q3, one unit; each figure carries a source id through 6a.5's map
- [x] Integration tests on the financials table for each rule
- Verify: `uv run pytest tests/test_financials_tool.py`; `uv run pytest -m integration tests/test_financials_tool.py`
- Files: `backend/agent/financials.py`, `tests/test_financials_tool.py`
- Skills: `agent-skills:api-and-interface-design` (tool shape 6b reuses), `supabase`, `supabase-postgres-best-practices` (queries)
- Depends on: checkpoint 6a-B · Size: S
- Done 2026-11-30: 24-account catalog keyed by XBRL ids; Q2 from the half-year report, Q4 and H2 derived with both inputs cited; misses come back with a reason (a bank's revenue points to 순이자이익). New `PeriodResolution.asked`: structured figures keep no prior-year columns, so the tool takes 2025Q3, not the 2026Q3 report. 57 tests; every company's 2025FY core lines found. For 6a.7: share the Q4 op.

### Task 6a.7: calculate
- [x] `calculate(op, inputs)` (ADR 0042): sum, difference, ratio, percent change, CAGR, Q4 = FY − Q3, exact decimals, explicit units; inputs must be figures with source ids (an unknown id is rejected); returns result, formula and input ids
- [x] Unit conversion is explicit: inputs in 억 / 백만 / 천원 are converted to 원 by a named step in the formula, never by the model; tests include 3-step chains (e.g. margin change between two years from four figures) and mixed-unit inputs (FinQA: accuracy falls to 22.78 past 2 steps and 43.88 with constants; `research/findings/agentic-rag-references.md`)
- Verify: `uv run pytest tests/test_calculate.py`
- Files: `backend/agent/calculate.py`, `tests/test_calculate.py`
- Skills: `agent-skills:api-and-interface-design`, `agent-skills:doubt-driven-development` (number logic)
- Depends on: 6a.6 · Size: S
- Done 2026-11-30: `calculate` + a `Ledger` (unknown ids refused, results chain as `calc:N`, ≤ 4 steps); `get_financials` derives Q4/Q2/H2 through it. ADR 0050 (proposed): figures carry kind and basis; like with like; sign changes refused with 흑자전환/적자전환/자본잠식; half-up `rounded()`. Two doubt cycles: 10 + 5 findings, 12 fixed, 3 accepted. 99 tests. For 6a.8: text figures need kind and basis.
  Checkpoint 6a-C review fixes: one `derive_period` (and `Ledger.derive`) works out Q2, Q4 and H2 for both `get_financials` and generation, so the op rule lives once; the result is that period, `three_month` for Q2/Q4 and a new `six_month` for H2 (was labelled 3개월, and a per-share Q4 lost its kind), so H2 vs H2 growth now works. Like with like now means the same number of months, not the same label: quarter on quarter (Q3 → Q4) and H1 → H2 are allowed (ADR 0050 decision 2).

### Task 6a.8: Generate with citations; the graph runs end to end
- [x] Generation in the question's language citing source ids only, figures from `get_financials` for number intents and derived figures from `calculate`; code renders each citation (section path + DART viewer link, ADR 0021, 0042); an unknown id drops its claim
- [x] Near-miss id formats (brackets, spacing, full-width marks, ranges) are repaired to a known id before the unknown-id rule runs; both counts (repaired, dropped) logged on the run's state (RAGFlow needs about seven repair patterns, `research/findings/agentic-rag-references.md`)
- [x] `StateGraph` understand → search (+ financials) → generate, with time and cost caps per question in code (the graph cancels a question at its 60 s cap: a model call's timeout is per httpx phase, not a total, ADR 0046); CLI: `uv run --group embed python -m backend.agent "<question>"`
- [x] Graph tests with fake model calls and a fake search; three development questions answered and read by hand
- Verify: `uv run pytest tests/test_graph.py tests/test_generate.py`
- Files: `backend/agent/generate.py`, `backend/agent/citations.py`, `backend/agent/graph.py`, `backend/agent/__main__.py`, `tests/test_graph.py`, `tests/test_generate.py`
- Skills: `langchain-build-agent` (with the ADR 0014 override), `agent-skills:source-driven-development` (LangGraph), `agent-skills:security-and-hardening` (filing text in prompts)
- Depends on: 6a.4, 6a.7 · Size: M
- Done 2026-11-30: `citations` (7 repair shapes, DART links), `generate` (claims cite ids; numbers not printed come from named `calculate` calls written in as `[[c1]]`; drops kept with reasons), graph with a $0.15 / 60 s budget and a worker-thread hard stop. Hand run: num-001, num-002 right at under $0.002 each; text-001 honestly partial (gold section not retrieved). 106 new tests.
  Checkpoint 6a-C review fixes: any other failure (a database error, a bug) comes back as an `internal_error` result with nothing of the error shown, logged with its type; model-written claims and missing lines with markup (links, images, HTML, URLs, `[1]`-style marks) are dropped, so the page can't show a link the filings never gave. Hand run (8 questions, $0.007): period notes were English in Korean answers, now each has a Korean wording (`Note(en, ko)`); refusals and ask-backs pick 은/는 from the name as read.

### Checkpoint 6a-C: first answers
- [x] All tests pass; the owner reads a handful of CLI answers before verification is added
- Approved 2026-11-30 by the owner, with ADR 0050, after `/review` (2 required and 2 consider findings fixed, quarter-on-quarter growth allowed) and a hand run of 8 questions (English notes and the 은(는) particle fixed).

### Task 6a.9: Verify node and the outcome
- [x] ADR before the code: the claim check and the number check below, with the tolerance; doubt review findings in it
- [x] Each claim checked the ALCE way (structured call): its cited ids together must support it (recall), and each id must be needed (precision); at most 3 ids per claim; an unneeded id is dropped, not the claim (`research/findings/agentic-rag-references.md`)
- [x] Each number compared on value, unit, sign and period against the structured financials, with a tolerance written in the ADR before the first run; each derived figure recomputed with `calculate`; unit errors and sign errors recorded as their own classes
- [x] Answer (all supported), partial (supported claims plus what's missing) or refuse (nothing supported); every drop (cutoff, verification) recorded with its reason on the run's state
- [x] Tests cover the three outcomes, a wrong number, a wrong unit, a flipped sign, an unneeded citation dropped while its claim stays, and a two-company question with one company missing (partial)
- Watch (6a.2b review): a percentage may be printed as a fraction (`nt-nn4`: answer 23.18 %, filing 0.2318); decide whether the number check treats them as equal
- Verify: `uv run pytest tests/test_verify.py`
- Files: `docs/adr/*` (new), `docs/DECISIONS.md`, `backend/agent/verify.py`, `backend/agent/prompts/verify.md`, `backend/agent/graph.py`, `tests/test_verify.py`
- Skills: `langchain-build-agent` (with the ADR 0014 override), `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (answer/partial/refuse and number-check logic), `agent-skills:security-and-hardening` (filing text in prompts)
- Depends on: checkpoint 6a-C · Size: M
- Done 2026-12-01: ADR 0051 (proposed). `verify` after generate: numbers checked in code against cited figures and calculations (rounding capped at 0.5 % / 0.05 %p; period, kind, sign per amount), calculations rerun, one Haiku call for support and unneeded ids, uncovered companies stated; drops by stage. 70 tests. Doubt review: 12 found, 10 taken. Hand run of 13 dev questions: two false drops fixed (month ranges, calculation shown without basis).

### Task 6a.10: Conversation memory and ask-back
- [x] The checkpointer from 6a.0 with a `thread_id` (Postgres: tables by a migration the owner approves, RLS on, pgTAP test); follow-ups ("그 전 해는?") become standalone through understand
- [x] Ask-back pauses the graph with a LangGraph `interrupt` and resumes from the same point with the user's choice
- [x] Tests replay the development set's follow-up turns and its clarify question with fake model calls
- Watch (6a.9): the graph state now also holds `evidence` (a `Registry` and a `Ledger`, plain classes) and `drops`; check the checkpointer serialises them on a resume, or keep them out of the checkpointed state
- Verify: `uv run pytest tests/test_memory.py` (and `supabase test db` if a migration lands)
- Files: `backend/memory/checkpointer.py`, `backend/agent/graph.py`, `tests/test_memory.py`, `supabase/migrations/*` (if Postgres)
- Skills: `langchain-build-agent` (with the ADR 0014 override), `agent-skills:source-driven-development` (checkpointer, `interrupt`), `supabase`, `supabase-postgres-best-practices` (if Postgres)
- Depends on: 6a.9 · Size: M
- Done 2026-12-01: threads via `answer_question(..., thread_id=)` and `deps.memory` (in memory; serializer allows only `Turn`); the latest 6 turns kept; ask-back pauses on `interrupt` and the next message resumes it. Watch item: `Evidence` won't serialise, so a turn's working objects sit in `UntrackedValue` channels; a checkpoint holds question, turns, pending ask. Surprise: English ask-backs listed Korean names, so "LG Chem" was never in the thread; options add the English name. 22 tests.

### Task 6a.11: Page in citations where reliable (ADR 0025)
- [x] Threshold for per-page page breaks set by checking sample filings on both sides of it against DART's viewer
- [x] Per-filing flag by migration: dropped by the owner (2026-12-01, ADR 0052). No filing qualifies, so no migration, backfill or flag; citations show no page
- Verify: `supabase test db`; `uv run pytest tests/test_citations.py`
- Files: `supabase/migrations/*`, `supabase/tests/*`, `backend/ingest/store.py`, `backend/agent/citations.py`, `tests/test_citations.py`
- Skills: `supabase`, `supabase-postgres-best-practices`, `agent-skills:doubt-driven-development` (schema change)
- Depends on: 6a.8 · Size: S
- Done 2026-12-01: DART's viewer shows no pages, and in 4 filings' PDFs our page N was never printed page N (0 of 98 matched passages); the gap grows through each document, even in the densest-break filing (162 breaks, 229 printed pages). The owner chose no page in citations (ADR 0052): no migration, a test guards it. Finding: `research/findings/page-numbers.md`.

### Checkpoint 6a-D: the pipeline complete
- [x] All tests pass; answer, partial, refuse and ask-back each shown on development questions; the owner approves before the answer-level eval (approved by the owner 2026-12-01)
- [x] ADR 0051 (verify) accepted or changed by the owner (accepted 2026-12-01); the generate carry list in `.ade/state.md` fixed or moved to a task
- `/review` 2026-12-01: verify ignored a direction word after the amount ("42조원 감소" kept for a rise) and English periods after it; fixed in ADR 0053 (proposed, the owner accepts it with this checkpoint), with tests for 4 checks no test guarded and the graph docstring corrected.
- Carry list fixed 2026-12-01 (ADR 0053 accepted): code rewrites raw 원/백만원 amounts, says a doubled comparison once, orders citation marks, signs a change by its periods (`trend`: 2024 − 2025 = +2.87조 had been dropped as a rise); prompt rules for uncited amounts and margin vs profit. Hand run: 7 of 7 right.

### Task 6a.12: AI judge
- [x] Own judge prompt on the judge model: claim supported by its passage (A2) and text-answer correctness against the gold answer; structured verdicts with reasons, under the run spend cap
- Doubt review (2026-12-01), 10 found. Taken: score generate's claims before verify (survivors alone leave no unsupported class), seeded random draw skipping English duplicates, batch 2 decides after any prompt change, kappa interval from resampling answers, minority-class floor (5), as-of date in the correctness input, incomplete runs flagged. A fact-check of batch 1 against the raw filings (2026-12-01) found only 2 unsupported claims and no unneeded citations in batch 1, so each answer gets a swapped-source and an extra-source control claim with a known answer, unmarked on the sheet. Batch 1 (agent-scored at the owner's choice; the human check stays at step 9): support pass, correctness inconclusive, real-claim support unreadable; the rounding rule was clarified after it. Rule set before batch 2's results: batch 2 decides where each family has 5+ in its rarer class, else batches 1+2 pooled. Left to 6a.14: refusals counted wrong in correctness, unscored items in the headline, number questions judged and auto-checked apart.
- [x] Checked on more than 10 hand-scored answers before use (scored by blind agents instead, ADR 0054; the count fixed before scoring), reporting Cohen's kappa beside percent agreement, for support (recall-type) and needed-citation (precision-type) verdicts apart; expect the second to agree less (ALCE: kappa 0.70 vs 0.53, `research/findings/agentic-rag-references.md`); Ragas or DeepEval only if they beat it (SPEC §3)
- Verify: `uv run pytest tests/test_judge.py`
- Files: `evals/judge.py`, `evals/prompts/judge.md`, `tests/test_judge.py`
- Skills: `claude-api`, `agent-skills:doubt-driven-development` (eval and scoring design)
- Depends on: checkpoint 6a-D · Size: S
- Done 2026-12-01: `evals.judge` (support and correctness calls on Sonnet, agreement report, collect/check) and ADR 0054. Scored by blind Opus agents at the owner's choice, not by hand; human check at step 9. Pooled 24 answers: support kappa 0.92, correctness 0.80, both past the bar; on real claims alone 0.49 (2–3 failures per side). Cross-model review skipped (owner).

### Task 6a.13: Score cutoff rule, fixed before any probe run
- [x] ADR: how the final reranker cutoff and its refusal side are set (one value or per language, task 5.4's English finding), on the probes' tuning half plus the development set's answerable side, judged on the judging half only (no tuning on what A3 is scored on, ADR 0041 finding 3); the evidence-check rule 6b uses; doubt review findings in it
- Watch (6a.2a review): the probe halves share names (현대 in `e1-t`/`e3-j`, LG in `e1-j`/`e3-t`), so probe-driven fixes must be general rules, never name-specific entries; read the judging half's ask-back rate as optimistic
- Recheck (6a.8 hand run): `text-001` came back partial because only 2 passages cleared the provisional cutoff and the gold section (II. 사업의 내용 > 5. 위험관리 및 파생거래) never reached generation; see whether it was below the cutoff (the new rule may fix it) or never retrieved (then it's 6b's evidence check and section tools)
- Verify: docs lint; `uv run pytest tests/test_cutoff.py`
- Files: `docs/adr/*` (new), `docs/DECISIONS.md`, `evals/rerank_eval.py`, `tests/test_cutoff.py`
- Skills: `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (the cutoff feeds refuse)
- Depends on: 6a.12, 6a.2a · Size: S
- Done 2026-12-01: ADR 0055 (95% of answerable searches less 0.001, lowered if it alone empties over 5% of answerable questions; English by the reranked text's language, the lowest of three values; refusal side read only); `evals.rerank_eval` applies it, `evals.run --set probe --half`. Doubt review: 12 + 7 findings, all taken. text-001's gold passage sat 0.0013 under the old cutoff, not a search miss.

### Task 6a.14: Answer-level eval runner
- [x] `evals.answer` on the development set and the probes (follow-ups replay their turns; an ask-back is scored as clarify against `clarify_options`): outcome vs. expected, number check against `figures` after unit normalisation (A5), citations in stored chunks (A1, unmatched figures apart), gap statement against `missing` on partials, judge scores, cost, latency, fallback and reranker-fallback counts, drops by stage and class from `Result.drops` (ADR 0051), run record
- [x] An oracle-evidence run: the same questions answered from their gold sources' chunks and figures instead of search, so each miss is split into search vs. generation or verification, including the cause of each false refusal (A4) (FinanceBench: 50% with retrieval vs. 85% with the gold evidence, `research/findings/agentic-rag-references.md`)
- [x] The confidently-wrong rate (an answer given with a wrong figure or unsupported claim) reported as its own headline number, apart from refusals and partials
- [x] Rates with Wilson intervals by outcome and type, paired comparison between two answer runs, results saved under the run spend cap with progress logged; the cutoff set by 6a.13's rule
- Note (6a.9): `backend/agent/verify.py` already reads amounts with units (`read_amounts`) and matches them within display rounding (`matches`); reuse them for A5 where gold `figures` fit, rather than a second parser
- Verify: `uv run pytest tests/test_answer_eval.py`; a 10-question run, whose measured cost per question resets the caps in `backend/llm/settings.py` (ADR 0044's estimates; no question can run in 6a.1)
- Files: `evals/answer.py`, `evals/scoring.py`, `evals/compare.py`, `tests/test_answer_eval.py`, `backend/search/rerank.py`
- Skills: `agent-skills:api-and-interface-design` (result format), `agent-skills:doubt-driven-development` (outcome scoring), `agent-skills:observability-and-instrumentation` (unattended runs)
- Depends on: 6a.13 · Size: M
- Done 2026-12-01: cutoffs 0.6666 ko / 0.649 en (ADR 0055 Outcome; text-001 kept); `evals.answer` (+ `--oracle`, `split`), `compare --metric`. 10 questions: $0.0016 a question + $0.0065 judge, so caps reset to $0.04 / $3 (ADR 0044 Outcome). Doubt review: 18 found, 12 fixed (errors count as misses, provider stop ends a run, A5 false matches), 6 written down as limits. Oracle: text-001 is generate's over-listed gaps, not search.

### Checkpoint 6a-E: answer eval works
- [x] A small answer run read with the owner (outcomes, number checks, judge verdicts look right) before the full runs
- Approved 2026-12-01 on run 191422: the checks read right (3 misses all real; judge caught text-001's wrong "not found"). Fixed: un-001's refusal came in English (the model's reason in the wrong language now gets the default). For checkpoint 6a's full run: generate's over-listed gaps (text-001), a verify drop making my-004 partial, table-cell citations missing the report name (rq-002).

### Task 6a.15: XBRL notes facts, stage A
- [x] `get_facts(company, period, query, basis)` prototype reading the cached XBRL ZIPs, cited through 6a.5's map (no migration)
- [x] The pipeline scored with and without it on the notes set (6a.2b) and the locked set's notes questions; the paired outcomes go to the owner for the stage B call at checkpoint 6a (ADR 0037); no gain → dropped and noted for the write-up
- Watch (6a.2b review): `nt-nn10`'s value is 1 (백만원), easy to match by chance, so it shouldn't decide the call; the +2-of-10 rule is a low bar (2 wins, 0 losses happens by luck about 1 time in 4): fine for go/no-go, not proof the feature works
- Verify: `uv run pytest tests/test_facts.py`; paired runs saved in `evals/results/`
- Files: `backend/agent/facts.py`, `backend/agent/graph.py`, `tests/test_facts.py`
- Skills: `agent-skills:source-driven-development` (XBRL formats), `agent-skills:doubt-driven-development` (scoring), `agent-skills:api-and-interface-design` (tool shape)
- Depends on: checkpoint 6a-E, 6a.2b · Size: M
- Done 2026-12-01: `backend/agent/facts.py`, wired into search for figure questions and `evals.answer --facts`. Two paired runs: only nt-nn4 won both times (cell-cited); cmp-005 turned confidently wrong in both facts runs; no loose citations; stage B rule not met (`evals/results/README.md`). Doubt review: 2 cycles, ~15 findings, most fixed, the rest limits; cross-model skipped by the owner.

### Task 6a.16: Langfuse traces
- [x] A trace per question: every node, model call, cost, latency and the run record; nothing the 6a.0 ADR excludes (no keys); traces checked for cache hits on the fixed prompt parts
- Verify: `uv run pytest tests/test_tracing.py`
- Files: `backend/tracing.py` (beside both layers: `backend/llm/call.py` traces each call), `backend/agent/graph.py`, `backend/agent/__main__.py`, `tests/conftest.py`, `tests/test_tracing.py`
- Skills: `langfuse`, `agent-skills:observability-and-instrumentation`, `agent-skills:source-driven-development` (Langfuse), `agent-skills:security-and-hardening` (trace contents)
- Depends on: checkpoint 6a-E · Size: S
- Done 2026-12-02: `answer-question` root, a span per node, a `call-<role>` generation per model call (errors by type name only); the suite forces tracing off. 21 tests. Real traces: 9 units a question; the next question reads every fixed prompt part from cache (understand: 2,989 cached, 32 not).
  Surprise: the Anthropic SDK emits its own span per request, which Langfuse exported by default (each call's cost twice, plus account ids); only our observations are exported now.

### Task 6a.17: A5 scorer reads figures written in English (checkpoint 6a fix)
- [x] English answers' won amounts without a scale word or with KRW after them, shares with share-class words, and headcounts named in English count as gold figures; English questions only, so Korean scoring is unchanged; verify's reader untouched
- Verify: `uv run pytest tests/test_answer_eval.py`; old and new scorer agree on every Korean answer in the checkpoint runs
- Files: `evals/answer.py`, `tests/test_answer_eval.py`
- Skills: `agent-skills:doubt-driven-development` (number-check logic), `agent-skills:test-driven-development`
- Done 2026-12-02: rescored A5 0.51 → 0.54 (normal run), 0.59 → 0.63 (oracle); only my-001-en, ev-001-en, ev-003-en, pr-c1-t move. Doubt review: 2 cycles, ~30 findings, the realistic ones fixed (shares after verbs, month-like verbs, a per-share tag leaking to the next amount); limits kept: scaled share counts, counts after the noun, year-like counts, bold numbers. Verify's own reader also misses bare "N won" in English claims (not changed here).

### Task 6a.18: "Asked but not found" apart from caveats (checkpoint 6a fix)
- [x] Generate's structured output splits its gap list in two: `missing` (a part of the question that the evidence doesn't answer; makes the answer partial) and `notes` (a caveat shown to the reader; never changes the outcome); prompt, schema, rule, rendering and tests updated
- [x] Verify's own drops still add the "some statements could not be confirmed" missing line; code-known gaps (periods, figures not found, skipped searches) stay missing
- [x] Doubt review on the rule change, findings in the done note (cross-model step only if the owner wants one)
- Verify: `uv run pytest tests/test_generate.py tests/test_verify.py tests/test_graph.py`; answer and oracle runs against 2026-12-02's (`evals.compare --metric outcome|correct|number`)
- Files: `backend/agent/generate.py`, `backend/agent/verify.py`, `backend/agent/prompts/generate.md`, `backend/agent/graph.py`, `evals/answer.py`, tests
- Skills: `agent-skills:incremental-implementation`, `agent-skills:test-driven-development`, `agent-skills:doubt-driven-development` (answer/partial/refuse logic)
- Depends on: 6a.17 · Size: S
- Done 2026-12-02: `Draft.notes` → `Answer.caveats`, shown under 참고:/Note:, never the outcome (ADR 0056). Doubt review, 12 found; fixed: a note stands only beside kept claims and states no amount they don't, a prompt test for asked-but-missing reasons, labelled notes, dropped notes recorded, lines folded, cap after filtering; `gap_in_notes` counts gaps filed as notes. Limits: uncited notes without amounts, note language. Scores with 6a.19. Cross-model offered to the owner.

### Task 6a.19: Number answers lead with the asked figure; verify reads English won (checkpoint 6a fix)
- [x] Generate prompt rule: the asked figure first, in the asked unit and period, before any background figure
- [x] Verify's number reader reads English won amounts with no scale word or with KRW after them ("995 won", "53,453,142,300 KRW", "1.8 trillion KRW"), sharing task 6a.17's pattern with `evals/answer.py` rather than a copy; tests
- Verify: `uv run pytest tests/test_verify.py tests/test_answer_eval.py`; the same eval runs as 6a.18
- Files: `backend/agent/prompts/generate.md`, `backend/agent/verify.py`, `evals/answer.py`, tests
- Skills: `agent-skills:incremental-implementation`, `agent-skills:test-driven-development`, `agent-skills:doubt-driven-development` (number-check logic)
- Depends on: 6a.18 · Size: S
- Done 2026-12-02: `read_english_won` in verify, imported by the A5 scorer (same scores on 286 saved answers). Doubt review, 8 found; fixed: per-share wordings, Unicode minus, exchange rates, notes within rounding. 6a.18+19 runs: outcome 0.59 → 0.66 (paired +0.07, above 0), expected answers → partial 40 → 31, A4 0.145 → 0.128, A5 0.54 → 0.57; oracle A5 0.63 → 0.59, latency p50 8.8 → 10.1 s (`evals/results/README.md`).

### Task 6a.20: Answer targets confirmed: A5 on asked figures, A6 basis where gold states one (checkpoint 6a decision)
- [x] `evals/context_figures.json`: the gold figures each question didn't ask for, under a rule written in the file, held-out questions labelled now; locked question files unchanged (owner's choice); change log row in `evals/README.md`
- [x] A5 scores the asked figures; `numbers_all` (every gold figure) reported beside it; the file is validated on load (every id a question, every label a gold figure, one figure stays asked)
- [x] A6 basis scored where gold states one; `basis_strict` reported beside it
- [x] `evals.answer rescore` and `evals.understand rescore` recompute saved runs from their recorded misses and resolved basis; tests
- [x] ADR 0057 (amends 0034), SPEC §2 targets: A1–A6 kept, A8 gated from step 7, A9 pipeline p95 ≤ $0.01, held-out reported
- Verify: `uv run pytest tests/test_answer_eval.py tests/test_understand.py`; rescored runs in `evals/results/`
- Files: `evals/context_figures.json`, `evals/answer.py`, `evals/understand.py`, `evals/README.md`, `SPEC.md`, ADR 0057, tests
- Skills: `agent-skills:incremental-implementation`, `agent-skills:test-driven-development`, `agent-skills:doubt-driven-development` (eval and scoring design), `agent-skills:documentation-and-adrs`
- Depends on: 6a.19 · Size: S
- Done 2026-12-02: A5 on asked figures 0.62 (all figures 0.57), oracle 0.65 (0.59), on the 6a.18–19 runs' development and probe questions; A6 basis 0.99 (strict 0.90). Doubt review of the labels, 12 found; fixed: ev-006, pr-k2-t, qu-002, rq-007 and text-002 reverted to asked, the rule narrowed, held-out labelled. Kept as a trade-off: a computed percentage is easier to match by chance than its inputs.

### Task 6a.21: XBRL facts stage B not taken (checkpoint 6a decision)
- [x] ADR 0037 Outcome and status: stage B not taken (owner, 2026-12-02); no `xbrl_facts` table or ingest
- [x] DART XBRL libraries checked first (`research/findings/xbrl-libraries.md`): none lowers stage B's cost
- [x] `backend/agent/facts.py` kept, wired to nothing, to reproduce stage A (`evals.answer --facts`); its tests stay (deleting them would trip the floor guard)
- Verify: `uv run python scripts/docs_lint.py`
- Files: ADR 0037, `docs/DECISIONS.md`, `tasks/plan.md`, `backend/agent/facts.py`, `backend/agent/graph.py` (comments), the findings note
- Skills: `agent-skills:documentation-and-adrs`
- Depends on: 6a.15 · Size: XS
- Done 2026-12-02: the rule fixed in advance was not met (one win, cmp-005 turned confidently wrong); dart-fss reads statements only, Arelle is heavy. Revisit only if 6b's notes-set misses trace to search.

### Task 6a.22: Every claim names its company and period (checkpoint 6a fix)
- [x] Generate prompt rule: every claim names its company and period, even the short first claim, so it stands alone; test
- [x] The answer runs again, normal and oracle, scored under ADR 0057
- Verify: `uv run pytest tests/test_generate.py`; the runs in `evals/results/README.md`
- Files: `backend/agent/prompts/generate.md`, `tests/test_generate.py`, `evals/results/README.md`
- Skills: `agent-skills:incremental-implementation`, `agent-skills:test-driven-development`
- Depends on: 6a.20 · Size: XS
- Done 2026-12-02: my-013 and pr-c2-t no longer flagged. Normal run: outcome 0.66 → 0.73 (paired +0.063, above 0), expected answers → partial 31 → 23, A5 0.62 → 0.66, A4 0.128 unchanged; confidently wrong 12 → 15 in the normal run and 13 → 8 in the oracle run, with several new flags the judge's own rounding errors.

### Checkpoint 6a
- [x] All tests, lint and `scripts/check.sh task` pass (`scripts/check.sh full` too, 2026-12-02)
- [x] Full answer-level run on the development set and the probes saved (task 6a.22's runs); A1–A7 and A9 confirmed or moved (ADR 0034 amendment, the owner's OK: ADR 0057), A8's full-answer latency reported; stage B decided (not taken, task 6a.21)
- [ ] `/review` run; `/code-simplify` on flagged files if needed (full test suite afterwards)
  - `/review` done 2026-12-02: 8 required fixed (English names like "Samsung SDI" no longer read as 삼성전자; a future event month refuses; a bare "12년" far from the corpus asks back; △, (30)조원 and 적자/손실 after an amount checked; 천억 and bare "trillion" read; a difference across unlike periods refused; failures logged with their message; the held-out set needs `--held-out-run`). 1,901 tests.
  - Consider items done too (owner, 2026-12-02): comparison words (많/적/높/낮, more/less) carry a gap's direction; H1 returns the half alone; a claim keeps its other passage after an unneeded one goes; claims one line, citation text inert; 지난/직전 분기, 최근 N개 분기 and 전분기 대비 read; refusals name periods as asked; judge `collect` won't overwrite hand scores and searches the snapshot only; compare warns on mixed A5 definitions; understand errors count as misses. `/code-simplify` skipped (owner). 1,922 tests.
- [ ] The owner approves; `step6a/pipeline` merged to `main`
- Skills: `/review` (`agent-skills:code-review-and-quality`), `/code-simplify` (`agent-skills:code-simplification`)

---

Later build steps (6b–10): tasks are added here from `tasks/plan.md` when each step starts.
