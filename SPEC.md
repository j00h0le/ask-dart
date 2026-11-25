# Spec: Ask DART

> An agentic question-answering system over Korean company filings (DART 사업보고서, the current year's 분기·반기보고서 and 주요사항보고서, for 30 companies). It plans its own research, cites every claim, says plainly what it couldn't find, and refuses when the filings don't support an answer.

The source of truth for what we build, how we check it, and in what order. Sections 1–8 are the working contract (agent-skills format); sections 9–14 are the architecture and evaluation design. Decisions behind it are in `docs/DECISIONS.md`.

---

## 1. Objective

### What and why
- **Portfolio goal:** show I can build a production-grade agentic RAG system: one product that decides how much work each question needs, uses tools, checks its own evidence, and proves each part's value with measurements.
- **Proof points:** a live demo where the agent's steps stream as it works, a layer-by-layer retrieval table, an ablation table (what each agent component adds in accuracy, cost and latency), and a failure analysis.
- **Differentiators:** Korean financial filings (messy tables, Korean search), query understanding that resolves companies and periods before searching, a numbers tool backed by DART's structured financials, claim-level citation checks, and built-in evaluation with a CI gate.

### Who it's for
- **Primary audience (the portfolio):** hiring managers and engineers reviewing the repo, demo and write-up, in Korean or English.
- **Users the tool is shaped for:**
  - **Strongest fit:** deal advisory and valuation teams, brokerage equity research, credit analysts (banks, rating agencies), and VC/PE/asset managers.
  - **Good fit:** corporate strategy and IR teams (competitor benchmarking), plus compliance, legal and audit teams.
  - **Weaker fit:** retail investors (crowded market, low willingness to pay).
- **The general pattern** ("answer from official documents, cite everything, refuse when unsure") transfers to legal, insurance, pharma regulatory and public procurement documents.

### User stories
- As an analyst, I ask a Korean question about a company's filing and get an answer with numbered citations (section path, plus the page where the filing's pages are reliable) I can click to see the passage, plus a link to the original filing on DART.
- As an analyst, I ask about a company's major decisions (buybacks, mergers, capital raises) and how they show up in its reports, and the system combines the event filing with the regular reports.
- As an analyst, I use nicknames and relative dates ("삼전 작년 3분기") and the system resolves them to the right company and period, and tells me which it used.
- As an analyst, I ask something the filings can't answer and get a clear refusal ("문서에서 충분한 근거를 찾지 못했습니다") instead of a guess.
- As an analyst, I ask a comparison where one side isn't in the filings and get the part that is supported, plus a plain statement of what's missing.
- As an analyst, I ask an ambiguous question ("LG 매출?") and the system asks which company I mean.
- As an analyst, I ask a follow-up ("작년은?") and it is understood in the context of my previous question.
- As an analyst, I compare two companies or several years and the system plans sub-questions, researches each, and answers correctly.
- As a reviewer, I ask in English and get an English answer citing the Korean source passages.
- As a reviewer, I watch the agent's steps (understood as…, searched…, checked…) appear live, with time and cost per answer.

---

## 2. Success criteria

The project is done when all of these hold (checked at the step 9 checkpoint):

1. **Citations:** every answered claim in the full eval run cites at least one passage (section path and a link to the filing on DART, plus the page in DART XML where the filing's page breaks are per page, ADR 0025) that exists in the stored chunks; numbers from the numbers tool cite the report location of that figure.
2. **Three outcomes scored:** answers, partial answers and refusals each scored against the test set's expected outcome (refusal rate on unanswerable, false-refusal rate on answerable, gap-statement accuracy on partial).
3. **Query understanding scored:** company, period and statement-basis resolution accuracy reported on the test set.
4. **Layer-by-layer retrieval table:** passage recall after each search layer (BM25 → + vector + RRF → + reranker), on the same locked test set and corpus snapshot.
5. **Ablation table:** full system vs. the system with one component switched off (planner/router, evidence check + retry, numbers tool, claim verification), by question type: accuracy, cost, latency.
6. **Number answers** checked automatically against DART structured financials, with unit normalisation.
7. **Judge check:** about 20 answers scored by hand, with agreement against the AI judge reported.
8. **CI:** every push runs tests and lint; from step 8, a small eval subset blocks a change whose scores drop.
9. **Deployed:** a public demo with the three-column UI and live step streaming, rate limits and a cost cap, and Langfuse traces for every query.
10. **Write-up:** the 5 worst failures, why each happened, and the fix.

### Numeric targets (ADR 0033)

**Search (set after the step 3 baseline; checked at the step 4 and 5 checkpoints).** On the period-filtered rows of the layer table (`--periods`), which is what the agent searches with; company-only rows are still reported. Step 3 baseline, row 1p: R@10 0.28, R@20 0.41, R@50 0.57.

| # | Target |
|---|---|
| S1 | A layer is kept only if recall@10 improves in the paired comparison against the previous layer, with the 95% interval's lower bound above 0 |
| S2 | Step 4 (vector + RRF): R@20 ≥ 0.60 and R@50 ≥ 0.75 |
| S3 | Step 5 (reranker): R@10 ≥ 0.60 |
| S4 | From step 4: R@10 on the 15 English duplicates within 0.15 of the same questions in Korean |
| S5 | Hybrid search in the database: median ≤ 150 ms, p95 ≤ 400 ms; the reranker step: p95 ≤ 1.5 s |

No per-type targets (too few questions per type, ADR 0024); recent quarter and event are on a watch list in `evals/results/README.md`.

**Answers (drafts; confirmed or moved after the step 6 first full run).** Development set:

| # | Target | Draft |
|---|---|---|
| A1 | Citations point to stored passages | 100% |
| A2 | Claims supported by the passage they cite (AI judge) | ≥ 95% |
| A3 | Refusal rate on unanswerable questions | ≥ 90% |
| A4 | False-refusal rate on answerable questions | ≤ 10% |
| A5 | Number answers matching DART figures after unit normalisation | ≥ 80% |
| A6 | Query understanding resolved correctly: company / period / basis | ≥ 95% / 90% / 90% |
| A7 | Held-out set within 0.10 of the development set on A2–A5 | |
| A8 | Simple route: first streamed step ≤ 2 s; full answer p50 ≤ 8 s, p95 ≤ 15 s (complex route reported) | |
| A9 | Cost per question | once the monthly API spending limit is set |

A missed target is reported as a miss with its reason; a target is lowered only with the owner's OK and an ADR 0033 amendment.

---

## 3. Tech stack

| Layer | Choice | Status |
|---|---|---|
| Language / tooling | Python 3.13, uv (ADR 0001, 0002); pytest + ruff | in use / task 0.1 |
| DART client | httpx, python-dotenv, lxml (ADR 0004) | in use |
| Korean words | Kiwi (`kiwipiepy`) morphemes for keyword search, at ingest and query time (ADR 0027) | in use |
| Database client | psycopg 3, direct Postgres connection; one transaction per filing (ADR 0022) | in use |
| Data | DART OpenAPI (regular-report XML + structured financials) | in use |
| Parsing | XML → markdown, tables kept (Upstage Document Parse as PDF fallback only) | in use |
| Embeddings | Solar or BGE-M3 (multilingual); each vector records its model, the active model is a setting (ADR 0028) | step 4 |
| Database / search | Supabase: metadata filters → pgvector + keyword search (BM25 in SQL, in use since task 3.2), merged with RRF (written by us, not LangChain) | steps 2–4 |
| Reranking | Multilingual cross-encoder (BGE-reranker-v2-m3 or Cohere multilingual) | step 5 |
| Agent orchestration | LangGraph explicit `StateGraph` with a step-capped research loop (ADR 0014) | step 6 |
| Conversation memory | LangGraph checkpointer (`thread_id`) or a Supabase table | step 6 |
| LLM | Claude / GPT / Solar, chosen per role (query understanding, research, verification), each with a fallback model (ADR 0029) | step 6 |
| Backend | FastAPI with streaming, rate limiting, a cost cap and a `/metrics` endpoint, in Docker | step 6 |
| Frontend | Next.js + TypeScript + Astryx (ADR 0008) | step 7 |
| Evaluation | Ragas / DeepEval, pytest, GitHub Actions | steps 3, 8 |
| Observability | Langfuse | step 6 |
| Optional | Caching (Supabase table or Redis) | step 10 |

Exact versions live in `pyproject.toml` / `uv.lock` (and later `frontend/package.json`). Each new dependency needs the owner's OK and, if it's a meaningful choice, an ADR.

---

## 4. Commands

Working today:

```
Install / sync:    uv sync
Add a dependency:  uv add <pkg>          # with the owner's OK
Step 1 script:     uv run python -m backend.ingest.step1_fetch_one [stock_code]   # default 005930
Tests:             uv run pytest                     # integration tests deselected by default
Integration tests: uv run pytest -m integration      # needs the local stack
Lint/format:       uv run ruff check . && uv run ruff format --check .
Quality checks:    scripts/check.sh fast <file> | task | full   # CONSTRAINTS.md
Local DB:          supabase start · supabase db reset · supabase test db · supabase db advisors
Ingest:            uv run python -m backend.ingest [stock_code ...]   # default: every corpus company;
                   # filings → chunks (with Kiwi tokens) + structured financials, one transaction per filing;
                   # JSON logs on stderr; then each fully loaded company's filings that left the corpus
                   # are deleted (never an eval snapshot filing, ADR 0030), and the keyword-search
                   # statistics are refreshed
Evals:             uv run python -m evals.run [--periods] [--set held_out]   # saves to evals/results/
                   uv run python -m evals.compare A.json B.json            # paired comparison, B minus A
                   # held_out only at the step 7 and step 9 runs (ADR 0020)
```

Planned (become real when their task lands):

```
Evals:        uv run python -m evals.run [--subset fast] [--ablate <component>]   # fast subset step 8, ablations step 9
API:          uv run fastapi dev backend/api/main.py                    # step 6
Frontend:     cd frontend && npm run dev                                # step 7
Astryx:       cd frontend && npm run astryx -- <search|component|doctor>  # step 7
```

---

## 5. Project structure

```
backend/            Python package (ADR 0003)
  ingest/           DART client, XML → markdown, chunker, loaders, financials
  search/           keyword, vector, RRF, reranker (the agent's search tool)
  memory/           chat history + follow-up rewriting
  agent/            query understanding, router, research loop, tools, verification (step 6)
  api/              FastAPI app with streaming (step 6)
tests/              pytest unit/integration tests; tests/fixtures/ holds small XML samples and recorded DART JSON
evals/              test set, corpus snapshot, scoring scripts; evals/results/ score snapshots
supabase/migrations/  all schema changes
supabase/tests/       pgTAP tests for the schema and access rules (`supabase test db`)
frontend/           Next.js + Astryx (step 7)
data/raw/           cached DART downloads: report ZIPs, list and financials JSON (git-ignored, never re-downloaded)
data/processed/     parsed markdown (git-ignored)
docs/adr/           one decision per file; docs/DECISIONS.md is the index
research/findings/  short notes on APIs, data quirks, spikes
tasks/              plan.md (phases), todo.md (tasks; the only place work gets ticked)
.ade/               state.md (current status), project.yaml
```

---

## 6. Code style

Follow the step 1 code (`backend/ingest/dart_client.py`):

```python
from __future__ import annotations

RAW_DIR = REPO_ROOT / "data" / "raw"


@dataclass(frozen=True)
class Filing:
    rcept_no: str
    report_name: str
    fiscal_year: int
    filing_date: date


class DartClient:
    def latest_annual_report(self, corp_code: str, years_back: int = 3) -> Filing:
        """Newest final 사업보고서. DART ignores pblntf_detail_ty, so filter by name here."""
        ...
```

- Type hints on every function; `from __future__ import annotations`; dataclasses for records (Pydantic models where the LLM fills a schema).
- Module docstring says what the module does and how to run it; comments explain *why* (DART quirks), not *what*.
- Errors carry plain-language messages (see `DartError` and `STATUS_MESSAGES`).
- Paths come from `REPO_ROOT`; secrets only from `.env` via `python-dotenv`.
- Small modules with one job; no LangChain loaders or vector-store abstractions in the retrieval layer.
- Prompts live in their own files next to the agent node that uses them, so they can be reviewed and versioned.
- Formatting and lint rules are whatever `ruff` enforces once `/constraints` sets it up.

---

## 7. Testing strategy

- **Unit tests (pytest, `tests/`):** parsing, chunking, metadata, RRF, company/period resolution, routing rules, tool input validation, loop caps, outcome selection (answer / partial / refuse). Pure functions tested without network, DB or LLM.
- **LLM-dependent nodes:** tested with recorded model responses (fixtures) for logic, and through the eval set for quality. Tests never need a live API key.
- **Fixtures:** small, hand-trimmed DART XML samples in `tests/fixtures/` (public data), so tests run in CI where `data/raw/` doesn't exist. Tests never call the live DART API.
- **Integration tests:** against the local Supabase stack (`supabase start`), marked `integration` and deselected by default, so CI runs them only when asked (`uv run pytest -m integration`). Deselecting is not skipping: `CONSTRAINTS.md` forbids skip markers. Schema and access rules are tested with pgTAP (`supabase test db`).
- **Evals (`evals/`):** the locked ~110-question test set (development + held-out, ADR 0020) on a frozen corpus snapshot (section 12). Full runs at the checkpoints of steps 3, 4, 5, 6, 7 and 9, scores saved to `evals/results/`; a small fast subset in CI from step 8.
- **Frontend (step 7):** component checks plus accessibility checks (`accessibility-engineering`), and `npm run astryx -- doctor`.
- **Coverage and other thresholds:** set in `CONSTRAINTS.md` by `/constraints`; never lowered to make a change pass.

---

## 8. Boundaries

- **Always:**
  - Read `.ade/state.md` and this spec before a build step; follow the build order.
  - Run tests and lint before each commit; one commit per task, including its tests and the ticked task in `tasks/todo.md`.
  - Cache DART downloads in `data/raw/`; look companies up by stock code.
  - Cite the section path and the DART link (page only where reliable, ADR 0025); refuse when there's no supporting passage; state gaps in partial answers.
  - Test with Korean questions first; choose multilingual models.
  - Enforce agent step, retry, time and cost caps in code.
  - Schema changes through `supabase/migrations/`, developed locally first, with RLS on every table; tables are server-only (no public grants) unless a migration adds a tested policy (ADR 0016).
  - Write an ADR + `docs/DECISIONS.md` line for each meaningful choice.
- **Ask the owner first:**
  - New dependencies, schema changes, swapping a planned tool, choosing a model.
  - Applying a migration to the remote Supabase project.
  - Any edit to the eval test set or corpus snapshot (reason recorded).
  - Loosening a `CONSTRAINTS.md` threshold (needs an Exceptions row).
  - Moving past a checkpoint; commits and pushes; deployment.
- **Never:**
  - Commit, print or hardcode secrets; put the service role key in client code.
  - Replace XML parsing, hybrid search or RRF with LangChain abstractions; use Deep Agents or `create_agent` for the agent.
  - Change the test set to improve scores; skip or delete tests to get to green.
  - Re-download cached filings or burn the 20,000-calls/day limit.
  - Let public demo visitors trigger ingestion.
  - Put personal details in the repo.

---

## 9. Data source: DART OpenAPI

| Item | Finding |
|---|---|
| Access | Free API key, issued right after sign-up at opendart.fss.or.kr |
| Limit | 20,000 calls per key per day (resets 00:00 KST); enough for this project |
| Company lookup | Uses DART's 8-digit `corp_code`, not stock codes. Download `corpCode.xml` (ZIP) once to map names and stock codes to it. **Match by stock code, not by name:** unlisted companies can share a listed company's name and get matched by mistake |
| Dates | Tag **fiscal year**, **period** (Q1, H1, Q3, FY) and **filing date** as separate metadata; they don't always line up |
| Report types | Ten disclosure types (`pblntf_ty` A–J). We use type A, regular reports: 사업보고서 (annual), 반기보고서 (half-year), 분기보고서 (quarterly), and type B, 주요사항보고서 (major-event reports, `B001`). Corpus per company = 3 latest annual reports + quarterly/half-year reports filed after the latest annual (ADR 0013) + every final 주요사항보고서 filed since 1 January of the oldest annual report's fiscal year (ADR 0019), for 30 companies (ADR 0018). Offering, shareholding, exchange and other filings (C–J) are out of scope |
| Event filings | One filing per event, named `주요사항보고서(<event>)` (e.g. 자기주식취득결정), sometimes with a `[기재정정]`/`[첨부정정]` prefix (corrections) or `[연장결정]` (an extension, a decision of its own); 306 for the 30 companies since 2023 (0–33 each, 24 event types). Same XML format as regular reports, ~35 KB, one file per ZIP. They have a filing date and event type, not a fiscal period |
| Full report text | The original-document endpoint returns a **ZIP of XML files** (not PDF), so sections and tables are already structured |
| ZIP contents | Can contain several files (main report plus attachments such as the audit report); pick the main report automatically |
| Statement basis | Every report has both 연결 (consolidated, whole group) and 별도 (parent company only) statements; figures can differ by more than half. Tag every chunk with its basis |
| Units | Tables use 원, 천원, 백만원 or 억원, varying by company and table; DART's structured financials use 원. Normalise before comparing |
| Structured report facts | Not used yet. DS002 정기보고서 주요정보 (30 endpoints: dividends, share counts, buybacks, largest shareholders, executives, employees, pay …) and DS005 주요사항보고서 주요정보 (36 endpoints, one per event type) give report facts as data. They cover a small part of a filing, so they can only add to the text, not replace it. Candidates for a step 6 tool (§15) |
| Structured financials | Clean numeric financial statement data (`reprt_code` 11011 FY, 11012 H1, 11013 Q1, 11014 Q3), used for the numbers tool and for automatic test answer keys. Amounts in won, as strings. `thstrm_amount` means the quarter alone in a quarterly or half-year income statement, the full year in an annual one, year to date for cash flow, the period-end balance for the balance sheet; `thstrm_add_amount` is the year-to-date income-statement figure. Stored as `three_month_amount` / `ytd_amount` / `balance` (ADR 0023). Account names drift between years; the XBRL `account_id` is stable. Some companies have no `IS`, only `CIS`; banks have no revenue line |

Build step 1 confirmed these and found more quirks (annual-report filter ignored, stray `&`, `<PGBRK>` pages): see ADR 0005, ADR 0006, ADR 0007 and `research/findings/dart-api.md`. Ingesting the first 10 companies (task 2.6) found more: text labels like `<기후변화>` that parse as tags, broken quotes in `ENG="..."` attributes (both now handled by the parser), page breaks that are per page only in some filings, and single table rows of up to ~22,000 characters. Adding the 20 mid-caps (task 2.8) found ASCII labels like `<JB금융지주` and `<Ataturk>` that parse as tags (the parser now escapes any `<` that doesn't start a known DART tag), and a final `[첨부정정]` version with no document (the client falls back to the newest earlier version). The ingest command now fails any filing whose raw sections or body tables don't reach the parser (task 2.8a). See `research/findings/corpus-stats.md`.

---

## 10. Architecture

One agentic system (ADR 0014): a fixed shell of steps where reliability matters, around a flexible research loop where the model chooses tools, with every cap enforced in code. The router decides how much work each question gets, so simple lookups stay fast.

### 10.1 Ingestion (offline, once per filing)
1. **DART OpenAPI:** fetch the report ZIP and the structured financials
2. **Parse:** XML → markdown with tables kept intact; unit tables attached to the table they describe (Upstage Document Parse only as a fallback for PDFs)
3. **Chunker:** section-aware and table-aware, with table titles kept on their table and sizes in characters (ADR 0017). One-row caption tables (titles, notes) join the table beside them (ADR 0032). Big tables split by rows, wide ones by column groups, and rows too big on their own inside their long cells, always repeating caption, header rows and labels; each piece records its `table_no` and, for a split row, `row_no` (ADR 0026). Plus:
   - **Metadata tags** on every chunk: company (`corp_code`), fiscal year, period (Q1/H1/Q3/FY), filing date, report type, statement basis (연결/별도/none), section path, page, unit. Event filings carry their event type and filing date instead of a fiscal year and period (ADR 0019)
   - **Contextual header** added to each chunk before embedding, e.g. `[Company A · FY2024 사업보고서 · II. 사업의 내용 › 매출 현황]`, `[Company A · 2026 3분기보고서 · ...]` or `[Company A · 2026-08-21 주요사항보고서(자기주식취득결정) · ...]`, so an isolated sentence like "매출액이 전년 대비 12% 증가" still carries its company and period
4. **Embeddings:** Solar or BGE-M3. Each vector records the model and version that made it, and the active model is one setting used by ingestion and search alike, so a model change is embedded side by side and switched after an eval (ADR 0028)
5. **Store:** Supabase with pgvector (vector search), keyword search, metadata (`filings`, `chunks`, ADR 0016), and the structured financials (`financials`: three-month, year-to-date and balance columns, ADR 0023). Each filing's rows are replaced in one transaction (ADR 0022); once a company's filings all load, its stored filings that left the corpus are deleted (ADR 0013's rolling rule), except the eval snapshot's (ADR 0030)

### 10.2 Search layer (the agent's main tool)
- **Metadata filter first:** narrow to the right company, period, basis or section *before* ranking, so a similar-sounding passage about another company or year can't win.
- **Hybrid search:** vector search finds passages with the same meaning; keyword search finds exact terms (e.g. 매출액, 환율). Keyword search: Kiwi morphemes stored in Postgres, BM25 scored in SQL (ADR 0027)
- **RRF (Reciprocal Rank Fusion):** merges the two ranked lists by rank position, so their different score scales don't matter. Standard and needs no tuning.
- **Reranker:** narrows the top 20 down to the top k (default 5, set per call), with a score cutoff. Use a **multilingual reranker** (e.g. BGE-reranker-v2-m3 or Cohere's multilingual model). English-only rerankers give Korean text compressed scores in a narrow range, which breaks the cutoff. Worth testing both and reporting the difference.

### 10.3 The agent pipeline

```
question (+ thread history)
  → 1. Contextualise        follow-up → standalone question                       (fixed)
  → 2. Understand           LLM fills a typed query form; code resolves it        (fixed)
        └─ ambiguous → ask back (graph pauses, resumes on reply) · unknown company / out of scope → refuse
  → 3. Route                simple | complex                                      (rules first, LLM for unclear cases)
        complex → plan sub-questions (one per company × period)
  → 4. Research loop        one loop per sub-question, run in parallel;           (flexible, bounded)
        model picks tools; code caps steps, time, cost
        tools: search_filings · get_financials · list_filings
        caps hit → best-effort step: write up what was found, name what's missing
  → 5. Evidence check       enough per sub-question? if not: rewrite + retry, ≤2  (cap in code)
  → 6. Generate             answer with numbered citations, in the question's language
  → 7. Verify               each claim vs. its passage; numbers recomputed
        → answer | partial (states what's missing) | refuse
  → stream every step to the UI; trace to Langfuse
```

1. **Contextualise:** a follow-up like "작년은?" is rewritten into a standalone question using the thread's history.
2. **Understand (query understanding):** the LLM fills a typed form: companies, periods, statement basis, metric, intent (lookup / comparison / trend / out of scope), language. Code then validates each field:
   - **Companies:** resolved to `corp_code` through an alias list built from `corpCode.xml` plus hand-added nicknames (삼전, 하이닉스, Samsung). Outside the corpus → refuse with the list of covered companies; ambiguous ("LG") → ask back, using a LangGraph `interrupt`: the graph pauses with clickable options and resumes from the same point with the user's reply.
   - **Periods:** relative dates ("작년", "최근", "3분기", "상반기") resolved in code against the corpus "as of" date, never by the model. For event questions ("최근 자사주 매입 결정") they resolve to a date range.
   - **Basis:** consolidated by default; the answer always states which basis it used.
3. **Route:** simple lookups go straight to one research round; comparisons and trends are split into sub-questions, each with its own filters.
4. **Research loop:** each sub-question gets its own loop, and the loops run in parallel (LangGraph `Send`), so a 2-company × 3-year question costs about the time of one. In each loop the model calls tools until it has evidence or hits a cap (max steps, wall-clock time, token cost). When a cap is hit, a dedicated **best-effort step** writes up only what was found and names what's missing, which feeds the partial outcome.
   - `search_filings(query, filters, k)`: the search layer above.
   - `get_financials(company, period, account, basis)`: DART structured figures, normalised to one unit, each returned **with the report location** of that figure so it can be cited. Accounts are matched by XBRL `account_id` first (names drift between years), falling back to `CIS` when a company has no `IS`; banks need their own accounts (순이자이익, not 매출액); a Q4 figure is the annual year-to-date minus Q3's (ADR 0023).
   - `list_filings(company)`: which filings, periods and events (with dates and event types) are covered, so the agent can say what's missing.
5. **Evidence check:** grades evidence per sub-question; weak evidence → rewrite the query and retry, at most 2 times per sub-question (enforced in the graph).
6. **Generate:** answer in the question's language with numbered citations (section path and a link to the filing on DART, ADR 0007, 0021; the page only for filings whose page breaks are per page, ADR 0025). Calculated figures (e.g. 영업이익률) show their inputs.
7. **Verify:** checks every claim against its cited passage and recomputes numbers. Outcome: **answer** (all claims supported), **partial** (supported claims plus a plain statement of what's missing), or **refuse** (nothing supported).

**Short-term memory:** LangGraph state holds the query form, plan, sub-questions, evidence and step log within one question. **Conversation memory:** history per chat thread (LangGraph checkpointer with `thread_id`, or a Supabase table). **Long-term user memory:** not needed.

**Guardrails:** rate limiting per client, a daily cost cap, per-question step/time/cost caps, out-of-scope refusal, and no ingestion triggered from the public app.

**Model calls** (rules for every LLM call in the graph):
- **Prompt caching:** each prompt puts its fixed parts first (system prompt, tool definitions in a fixed order), then the changing parts (question, retrieved chunks, research history, which is only appended to, never edited). Nothing that varies per request (dates, ids) goes in the fixed part. Where the provider supports it, the fixed part is cached, which cuts input cost and time to the first word. Cache hits are checked in the traces.
- **Structured outputs:** the typed steps (query form, routing, evidence grades, claim verification) return JSON validated against a schema (Pydantic), using the provider's schema enforcement where it has one. A reply that fails the schema is an error, never parsed by hand.
- **Timeouts, retries, fallback:** every call has a timeout shorter than the per-question time cap. Only errors that can pass (rate limits, server errors, dropped connections) are retried, a limited number of times. Each role has a fallback model, preferably from another provider, used after retries fail or when the model declines. Fallback use is traced and counted in eval reports (ADR 0029).
- **Stop when the user leaves:** if the client disconnects mid-answer, the graph is cancelled, so no further calls are paid for.
- **Untrusted text:** retrieved filing text and user input go into prompts marked as data (delimited, with the instruction that text inside is never an instruction). Only our own prompts give instructions, and every tool input from the model is validated in code before it runs.

### 10.4 Observability
- **Langfuse:** a trace per question with every node, tool call, cost and latency
- **Versions on every trace and eval result:** the prompt files' version (git commit), model id per role, embedding model and reranker. A score or trace can always be tied to exactly what produced it, and runs that differ in any of these are labelled as such
- **Streaming:** each step is sent to the UI as it happens
- **Ingestion jobs and the deployed app** log progress and errors (`observability-and-instrumentation`)

### 10.5 Deliberately out of scope
- **Per-user access control:** DART filings are public, so result-level permissions aren't needed. (Required if this pattern is applied to private company documents.)
- **Web search fallback:** answers come from the filings only; that's the product's promise.
- **Other DART filing types** (C–J: offerings, shareholdings, exchange and other filings) and audit-report attachments (ADR 0005, 0013, 0019).

### 10.6 Optional, later
- **Caching:** returns saved answers to repeated questions. It improves speed and cost, not accuracy. Add it last, possibly as a Supabase table rather than a separate Redis service. Watch for stale answers when filings are corrected.

---

## 11. Front end

Three-column web app:
- **Left:** the covered filings (company × period, plus event filings by date; read-only on the public demo) and an eval score card (retrieval recall, faithfulness)
- **Center:** chat
  - The agent's steps stream live as it works (e.g. "understood: 삼성전자 · 2025 Q3 · 연결 → planned 2 sub-questions → searched 3× → verified 4 claims"), collapsing into a one-line trace when the answer arrives, plus time and cost
  - Answers carry numbered citation buttons and source chips (section, and page where reliable), each with a link to the filing on DART
  - Partial answers state what's missing; refusals are clear ("문서에서 충분한 근거를 찾지 못했습니다"); ambiguous questions get a clarifying question with clickable options
  - Korean and English questions both work; UI labels in both languages
- **Right:** source viewer with the highlighted passage and the parsed table, plus a retrieval trace (top passages with hybrid and rerank scores; passages below the cutoff greyed out)

---

## 12. Evaluation

### 12.1 Corpus snapshot
Evaluations run against a frozen corpus snapshot: a committed list of filing IDs (`rcept_no`, regular and event filings) plus an "as of" date that relative dates resolve against. The live app keeps updating (ADR 0013's rolling rule); the eval corpus changes only with the owner's OK, and a new snapshot starts a new results series. Ingest never deletes a snapshot filing, and every eval search is limited to the snapshot's filings (ADR 0030).

### 12.2 Test set
About 110 questions with verified answers, expected outcome (answer / partial / refuse / clarify) and one or more source locations: about 90 for development and about 20 held out (ADR 0020). **Locked once written:** edits need the owner's OK, with the reason recorded. Weighted toward the types where agent components matter:

| Type | ~Count | Example | Tests |
|---|---|---|---|
| Text lookup | 10 | "What currency risks does Company A list?" | Basic search |
| Number lookup | 12 | "Company A's revenue last year?" | Tables, numbers tool, units, basis |
| Comparison | 20 | "Whose operating margin is higher, A or B?" | Planning, per-sub-question search |
| Multi-year | 15 | "How did A's R&D spending change over 3 years?" | Several filings, more than 5 passages |
| Recent quarter | 10 | "A's Q3 2026 year-to-date revenue vs. the same period last year?" | Period metadata, three-month vs. year-to-date |
| Query understanding | 8 | "삼전 작년 3분기 영업이익" / "LG 매출?" | Nicknames, relative dates, asking back |
| Partial | 7 | "Compare A's and an uncovered company's revenue" | Stating what's missing |
| Unanswerable | 10 | "What will A's stock price be next year?" | Refusing instead of guessing |
| Follow-up | 8 | "And what about last year?" (after a revenue question) | Conversation memory |
| Event / cross-document | 8 | "Why did A decide to buy back shares in 2026, and how did its treasury stock change?" | An event filing plus a regular report |

- The counts cover both sets; the held-out questions (~20, spread over the types) are scored only at the step 7 and step 9 runs and reported separately (ADR 0020).
- **Written blind to the system:** questions come from each report's table of contents and analyst-style templates before any search runs on them; answers and sources come from the filing and the structured financials, never from our search results (ADR 0020). The owner approves the templates; a fresh agent, blind to the search code and the development questions, picks and writes the held-out questions, and the owner checks every answer (ADR 0024 amendment).
- **Sources carry a verbatim quote** (a sentence, or a figure with its row label) next to the filing, section and page; a retrieved chunk is a hit when it contains the quote, so scores don't depend on the chunking (ADR 0024).
- About 15 development questions also appear in English (scored separately, not counted twice).
- AI may draft questions, but **every answer is checked by hand**.
- Answers to number questions come from DART's structured financial data (the `financials` table) or the filing's own tables.
- **Written (task 3.4):** 123 questions in `evals/testset.jsonl`: 103 development (87 Korean, 1 English, 15 English duplicates of Korean ones) and 20 held-out (Korean); rules in `evals/README.md`, format additions in ADR 0031.

### 12.3 Metrics
- **Query understanding:** company, period and basis resolution accuracy; correct ask-back / refuse decisions
- **Search:** passage recall@k (share of the expected passages whose quote appears in a top-k chunk), per sub-question
- **Answer correctness:**
  - Numbers: checked automatically against DART figures, after unit normalisation
  - Text: scored by an AI judge
- **Faithfulness:** every claim is supported by the passage it cites
- **Outcome:** expected vs. actual outcome (answer / partial / refuse / clarify)
- **Cost and latency** for every question, split by route (simple vs. complex)
- **Judge model:** the AI judge is a different model from the one that writes answers, so the system never grades its own work
- **Judge check:** score about 20 answers by hand and confirm the AI judge agrees
- **Uncertainty:** layers and ablations are compared on the same questions (paired), on the whole development set; per-type numbers are reported with counts and confidence intervals as description, not proof (ADR 0024). The reading rules are written down before the first scores

**Tools:** Ragas / DeepEval, pytest

### 12.4 When it runs
- **After each retrieval layer** (full set, at the checkpoints of steps 3, 4, 5): keyword only → + vector + RRF → + reranker; each layer twice, with company filters only and with the expected periods too (`--periods`, ADR 0030 amendment)
- **After the agent** (step 6) and **after deployment** (step 7): full set, full system
- **Ablations** (step 9): full system vs. one component off at a time
- **On every code change** (small fast subset, via GitHub Actions, from step 8): blocks the change if scores drop
- **Full set by hand** otherwise, since each run costs money in API calls

### 12.5 Outputs
1. Layer-by-layer retrieval table (`evals/results/README.md`), one company-only row and one period-filtered row per layer
2. Ablation table by question type (accuracy, cost, latency per component)
3. Failure write-up: the 5 worst mistakes, why each happened, and the fix

Every saved result records what produced it: git commit (prompts included), model id per role, embedding model, reranker, and how many answers came from a fallback model (§10.4, ADR 0029).

*Later:* once Projects 2 and 3 need the same harness, extract it into its own repo (Project 4: cross-project and cross-model evals, Korean vs. English).

---

## 13. Build order

Each step runs on its own branch (`stepN/<name>`) and ends at a checkpoint with `/review` and the owner's approval before merging to `main`.

1. ~~Get a DART API key and run the test script on one filing~~ (done)
2. ~~Ingestion: corpus selection (30 companies; regular reports + 주요사항보고서) → report ZIP/XML → markdown → chunks with metadata (incl. period, basis, unit) and contextual headers → Supabase; structured financials~~ (done)
3. ~~Keyword search, eval harness, corpus snapshot, test set, baseline scores~~ (done)
4. Vector search + RRF → re-score
5. Reranker → re-score
6. The agent: query understanding, router + planner, research loop with tools (search, financials, list filings), evidence check + retry, generation, claim verification with three outcomes, conversation memory; FastAPI with streaming, guardrails, Langfuse → full eval
7. Next.js UI with live step streaming and source viewer; security pass; `/ship`; deployment → full eval on the deployed system
8. Eval gate in GitHub Actions
9. Ablation runs, judge check, failure write-up, README and portfolio deliverables
10. Optional: caching

**Learning reference:** the course jamwithai/production-agentic-rag-course (MIT) follows a similar path (BM25 → hybrid + RRF → RAG → Langfuse/caching → LangGraph). Use it as a textbook, not as code to copy.

---

## 14. Portfolio deliverables

- **Portfolio card:** project name, one-line description, stack and framework badges, headline metric (e.g. accuracy on comparison questions and what the planner adds), links to demo, repo and write-up
- **README:** what it does, how to run it, results (retrieval table, ablation table)
- **`docs/DECISIONS.md`:** why each tool was chosen
- **60-second demo video:** a comparison question with live agent steps, a partial answer, and one failure and its fix
- **Live deployment**

Sketches so far: [front-end sketch](https://claude.ai/artifact/3MqfvCsuSRvxw3DabRbX5H), [architecture whiteboard](https://claude.ai/artifact/MoBTWX3W1BchVDAp2cNZkU) (both predate the one-system design, ADR 0014).

---

## 15. Open questions

Resolved:
- ~~Which companies and years go in the corpus?~~ 30 companies: 10 large KOSPI companies (ADR 0012) + 20 mid-caps (ADR 0018); FY2023–FY2025 사업보고서, the 분기·반기보고서 filed after the latest one (ADR 0013), and 주요사항보고서 from 2023 on (ADR 0019).
- ~~Test and lint tools?~~ pytest + ruff as dev dependencies, added in the scaffold task (the owner, 2026-11-23).
- ~~v1 Fast vs. v2 Agent?~~ One agentic system with a router; components proven by ablation (ADR 0014, 0015).

Still open:

1. **Numeric targets:** search targets set after the step 3 baseline (§2, ADR 0033); the answer targets in §2 are drafts, confirmed or moved after the step 6 first full run. Cost per question waits on the monthly API spending limit.
2. **Models per role** (query understanding, research loop, verification): chosen in step 6 on cost vs. accuracy, with an ADR, including each role's fallback model (ADR 0029).
3. **Attachments** (audit reports): skipped for now (ADR 0005); add them only if the test set needs audit-opinion questions.
4. **Search small, read big** (parent-child retrieval): search small chunks, then hand the agent the surrounding section. Test against contextual headers alone in step 4 or 5, and adopt only if the eval shows a gain. Task 3.0's split pieces record their parent row, so the test needs no re-chunking.
5. **Structured report facts** (DS002, DS005, §9): a `get_report_facts` tool for the most-asked items, also used to check numbers in answers. Decided in step 6 with an ADR; measured in the step 9 ablations.
6. **Near-duplicate results:** 22% of regular-report chunks are verbatim copies of a chunk in another filing from the same company (business descriptions repeat across years; quarterlies repeat the annual report). Measured in the step 3 baseline (how often the top k repeats one passage); then decide whether to collapse identical results to the newest filing or diversify the results (MMR), beyond the period filters of query understanding. Step 3 baseline: 10% of top-10 slots repeat a listed passage (42% of questions have one); owner's call (2026-11-25): no change now, measure again after step 5, when step 6's period filters are near.
