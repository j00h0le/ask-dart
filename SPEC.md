# Spec: Ask DART

> Question answering over Korean company filings (DART 사업보고서, the current year's 분기·반기보고서 and 주요사항보고서, for 30 companies) by two pipelines on one foundation: **v1**, a fixed pipeline, and **v2**, an agent that plans its own research and also writes reports. Both cite their sources, say plainly what they couldn't find, and refuse when the filings don't support an answer. The project measures how they compare, with no winner declared (ADR 0078).

The source of truth for what we build, how we check it, and in what order. Sections 1–8 are the working contract (agent-skills format); sections 9–14 are the architecture and evaluation design. Decisions behind it are in `docs/DECISIONS.md`.

---

## 1. Objective

### What and why
- **Portfolio goal:** show I can build production-grade RAG, both as a fixed pipeline and as an agent, and measure where each one fits.
- **Proof points:** a demo (a video and a local app first, a live link with the hosted version, ADR 0080) where v1 and v2 each have their own space and their steps stream as they work, a layer-by-layer retrieval table, a v1–v2 comparison by question type (accuracy, cost and latency), and a failure analysis.
- **Differentiators:** Korean financial filings (messy tables, Korean search), query understanding that resolves companies and periods before searching, a numbers tool backed by DART's structured financials, claim-level citation checks, and built-in evaluation (a CI gate with the hosted version).

### Who it's for
- **Primary audience (the portfolio):** hiring managers and engineers reviewing the repo, demo and write-up, in Korean or English.
- **Users the tool is shaped for:**
  - **Strongest fit:** deal advisory and valuation teams, brokerage equity research, credit analysts (banks, rating agencies), and VC/PE/asset managers.
  - **Good fit:** corporate strategy and IR teams (competitor benchmarking), plus compliance, legal and audit teams.
  - **Weaker fit:** retail investors (crowded market, low willingness to pay).
- **The general pattern** ("answer from official documents, cite everything, refuse when unsure") transfers to legal, insurance, pharma regulatory and public procurement documents.

### User stories
- As an analyst, I ask a Korean question about a company's filing and get an answer with numbered citations (section path) I can click to see the passage, plus a link to the original filing on DART.
- As an analyst, I ask about a company's major decisions (buybacks, mergers, capital raises) and how they show up in its reports, and the system combines the event filing with the regular reports.
- As an analyst, I use nicknames and relative dates ("삼전 작년 3분기") and the system resolves them to the right company and period, and tells me which it used.
- As an analyst, I ask something the filings can't answer and get a clear refusal ("문서에서 충분한 근거를 찾지 못했습니다") instead of a guess.
- As an analyst, I ask a comparison where one side isn't in the filings and get the part that is supported, plus a plain statement of what's missing.
- As an analyst, I ask an ambiguous question ("LG 매출?") and the system asks which company I mean.
- As an analyst, I ask a follow-up ("작년은?") and it is understood in the context of my previous question.
- As an analyst, I compare two companies or several years and each company and year is researched, and the answer is correct.
- As an analyst, I ask v2 for a report on a company or topic and get cited sections, plus what it couldn't find.
- As a reviewer, I ask in English and get an English answer citing the Korean source passages.
- As a reviewer, I ask the same question to v1 and v2 and see how their steps, answers, time and cost differ.

---

## 2. Success criteria

The portfolio version is done when all of these hold, except those marked *hosted version* (checked at the step 9 checkpoint; ADR 0080):

1. **Citations:** every answered claim in the full eval run cites at least one passage (section path and a link to the filing on DART, no page, ADR 0052) that exists in the stored chunks; numbers from the numbers tool cite the statement table they appear in (figure → chunk mapping, ADR 0035); figures with no matching chunk are counted separately.
2. **Four outcomes scored:** answers, partial answers, refusals and ask-backs each scored against the expected outcome (refusal rate on unanswerable, false-refusal rate on answerable, gap-statement accuracy on partial, clarify rate on ambiguous), on the locked test set plus the refusal and clarify probe set (ADR 0034), with confidence intervals.
3. **Ask-backs and refusals scored:** ambiguous names get an ask-back and uncovered companies a refusal (probe set), for both pipelines. Company, period and basis resolution is scored for v1 only; v2 has no separate understanding step.
4. **Layer-by-layer retrieval table:** passage recall after each search layer (BM25 → + vector + RRF → + reranker), on the same locked test set and corpus snapshot, scored per sub-question (ADR 0034).
5. **v1–v2 comparison:** both pipelines on the same questions, by question type: our evals and Ragas, cost and latency, with paired intervals and no winner declared (A10, ADR 0078); one run each, with the commit of each run named (ADR 0080). v2's reports scored on their own set.
6. **Number answers** checked automatically against DART structured financials, with unit normalisation.
7. **Judge check:** about 20 answers scored by hand, with agreement against the AI judge reported.
8. **CI:** every push runs tests and lint. *Hosted version (step 8):* a small eval subset blocks a change whose scores drop.
9. **Deployed** (*hosted version*): a public demo with the three-column UI and live step streaming, rate limits and a cost cap, and Langfuse traces for every query.
10. **Write-up:** what the comparison shows, and the worst failures of each pipeline: why each happened, and the fix.

### Numeric targets (ADR 0033, restated by ADR 0034; step 5's gate by ADR 0041)

**Search (set after the step 3 baseline; checked at the step 4 and 5 checkpoints).** On the `ps` rows of the layer table (`evals.run --periods --split`): period filters and one search per sub-question, which is how v1 searches. The other rows are still reported. These rows search the expected sources' company × period, so they are a ceiling that assumes perfect routing; step 6a measures recall with its own resolved filters. Scores per layer: `evals/results/README.md`.

| # | Target |
|---|---|
| S1 | A layer is kept only if recall@10 improves in the paired comparison against the previous layer, with the 95% interval's lower bound above 0; read on the Korean questions (ADR 0040). For step 5, ADR 0041's rule decides and S1 is reported |
| S2 | Step 4 (vector + RRF): R@50 ≥ 0.80 (the reranker's candidates) and R@20 ≥ 0.65 |
| S3 | Step 5 (reranker over the top 50): R@10 ≥ 0.65, and at least 0.80 × R@50 of the row it reranks (0.72 on row 2ps); reported beside ADR 0041's keep rule |
| S5 | Hybrid search in the database: median ≤ 150 ms, p95 ≤ 400 ms; reranking 50 candidates: p95 ≤ 1.5 s on the deployed setup |

**Step 5 keep rule (ADR 0041):** the reranker stays if, on row 3ps-rq (the step 4 rewrite + question pool reranked against the original question, 81 Korean questions), paired against 2ps-rq, R@5 improves on average and neither R@5 nor R@10 has an interval lower bound below −0.03. Step 6a searches that pool and reads the top 5 and the cutoff, so that row decides; row 3ps reports S1 and S3. Recall is scored before the cutoff.

Reported, not gated: English vs. Korean R@10 on the 16 English questions (was S4; too few questions to gate on). No per-type targets (too few questions per type, ADR 0024); recent quarter and event are on a watch list in `evals/results/README.md`.

**Answers (confirmed at the step 6a checkpoint, ADR 0057).** Development set, plus the probe set where noted; rates with Wilson intervals. Each target is read for v1 and v2 separately:

| # | Target | Bar |
|---|---|---|
| A1 | Citations point to stored passages (figures without a matching chunk counted separately) | 100% |
| A2 | Claims supported by the passage they cite (Ragas faithfulness for both; v1 also has our AI judge) | ≥ 95% |
| A3 | Unanswerable questions declined: a refusal, or a partial that says the asked figure isn't there and gives related ones (locked set + probe set) | ≥ 90% |
| A4 | False-refusal rate on answerable questions | ≤ 10% |
| A5 | Number answers matching DART figures after unit normalisation, on the figures the question asked for (`evals/context_figures.json`; every gold figure reported beside it) | ≥ 80% |
| A6 | Ask-back on ambiguous names (probe set); company / period / basis resolution reported for v1 only, since v2 has no understanding step | ≥ 80% |
| A8 | First streamed step ≤ 2 s; full answer to a simple lookup p50 ≤ 8 s, p95 ≤ 15 s (other question types reported) | gated on the deployed setup (hosted version); reported before |
| A9 | Cost per question (judge and Ragas excluded) | v1: p95 ≤ $0.01 (ADR 0057); v2: reported, under its per-question limit in code |
| A10 | v2 minus v1 by question type: outcome, asked figures right, Ragas scores, cost and latency; paired, with 95% intervals (ADR 0078) | reported, no bar; read at checkpoint 6b and step 9, where the held-out set is run too |

Reported, not gated: the held-out set beside the development set (was A7; 20 questions carry about ±0.20 of noise); the confidently-wrong rate (answers given with a wrong figure or an unsupported claim), a headline number of its own, never merged with refusals, for v1 only (it needs our AI judge, which can't score v2; owner, 2026-12-08); and an oracle-evidence run, the same questions answered from their gold sources, which splits each miss and each false refusal (A4) into search vs. generation or verification (`research/findings/agentic-rag-references.md`).

A missed target is reported as a miss with its reason; a target is lowered only with the owner's OK and an amendment to ADR 0034 (last: ADR 0057).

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
| Embeddings | BGE-M3 (`BAAI/bge-m3`, dense, 1,024 dims, local; ADR 0036); each vector records its model, the active model is a setting (ADR 0028) | in use |
| Database / search | Supabase: metadata filters → pgvector + keyword search (BM25 in SQL, in use since task 3.2), merged with RRF (written by us, not LangChain) | steps 2–4 |
| Reranking | Voyage rerank-3 over the API, with a fixed instruction (ADR 0043; keep rule ADR 0041) | step 5 |
| Orchestration | v1: an explicit LangGraph graph. v2: LangChain `create_agent` (a ReAct loop on LangGraph) with middleware for step, cost and time limits (ADR 0078) | in use |
| Conversation memory | One LangGraph checkpointer for both pipelines (`thread_id`): LangGraph's Postgres saver, its tables made by its own `setup()` in a schema the API doesn't expose; each pipeline's threads are kept apart (ADR 0045, 0078) | in use |
| LLM | v1: Haiku 5.5 with a `gpt-5-mini` fallback (ADR 0029, 0044). v2: Claude Sonnet 5.5 (`langchain-anthropic`), no fallback model (ADR 0078). Spend limits per question, per run and per month | in use |
| Backend | FastAPI (its own server-sent events) on uvicorn, both pipelines on `POST /ask`; a rate limit per client (`limits`) and a daily cost cap over both; in Docker | in use |
| Frontend | Next.js + TypeScript + Astryx (ADR 0008) | step 7 |
| Evaluation | Own harness (`evals/`, pytest; ADR 0024, 0030, 0034) with the gold-figure check, Ragas for answer, retrieval and agent metrics, GitHub Actions | in use; eval gate with the hosted version (step 8) |
| Observability | Langfuse Cloud, free Hobby plan, switched by an explicit flag (ADR 0045) | step 6a (traces), 6b (live app) |
| Optional | Caching (Supabase table or Redis) | step 10 |

Exact versions live in `pyproject.toml` / `uv.lock` and `frontend/package.json`. A dependency outside the frameworks in this table needs the owner's OK; a framework's own standard package doesn't (ADR 0078). A meaningful choice gets an ADR.

---

## 4. Commands

The working commands live in `docs/COMMANDS.md` (one home, so they can't drift).

Planned (become real when their task lands):

```
Evals:        a fast subset for both pipelines (step 8, hosted version)
```

---

## 5. Project structure

```
backend/            Python package (ADR 0003)
  ingest/           DART client, XML → markdown, chunker, loaders, financials
  search/           keyword, vector, RRF, reranker (shared by v1 and v2)
  agent/            v1 (pipeline mode): understanding, search per sub-question, generation, verification; figure, fact and calculation code v2 uses too; the staged agent's code (ADR 0078)
  lean/             v2: the agent, its five tools, the number check
  llm/              v1's model-call layer, models and prices
  memory/           the conversation checkpointer
  api/              FastAPI app: `POST /ask`, `GET /filings` and their contract (`events.py`)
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

- **Unit tests (pytest, `tests/`):** parsing, chunking, metadata, RRF, company/period resolution, routing rules, tool input validation, `calculate` operations and units, citation rendering from source ids, loop caps, outcome selection (answer / partial / refuse). Pure functions tested without network, DB or LLM.
- **LLM-dependent nodes:** tested with recorded model responses (fixtures) for logic, and through the eval set for quality. Tests never need a live API key.
- **Fixtures:** small, hand-trimmed DART XML samples in `tests/fixtures/` (public data), so tests run in CI where `data/raw/` doesn't exist. Tests never call the live DART API.
- **Integration tests:** against the local Supabase stack (`supabase start`), marked `integration` and deselected by default, so CI runs them only when asked (`uv run pytest -m integration`). Deselecting is not skipping: `CONSTRAINTS.md` forbids skip markers. Schema and access rules are tested with pgTAP (`supabase test db`). After any parser or chunker change, `tests/test_testset_quotes.py` checks every test-set quote is still in its stored filing (ADR 0034).
- **Evals (`evals/`):** the locked 123-question test set (development + held-out, ADR 0020) and the refusal and clarify probe set (from step 6a, ADR 0034) on a frozen corpus snapshot (section 12). Full runs at the checkpoints of steps 3, 4, 5, 6a and 6b, a smaller final scoring at step 9 (ADR 0080), scores saved to `evals/results/`; a small fast subset in CI from step 8.
- **Frontend (step 7):** Vitest for the code with logic; pages looked at in a real browser, with accessibility checks (`accessibility-engineering`); `npm run astryx -- doctor`.
- **Coverage and other thresholds:** set in `CONSTRAINTS.md` by `/constraints`; never lowered to make a change pass.

---

## 8. Boundaries

- **Always:**
  - Read `.ade/state.md` and this spec before a build step; follow the build order.
  - Run tests and lint before each commit; one commit per task, including its tests and the ticked task in `tasks/todo.md`.
  - Cache DART downloads in `data/raw/`; look companies up by stock code.
  - Cite the section path and the DART link (no page, ADR 0052); refuse when there's no supporting passage; state gaps in partial answers.
  - Test with Korean questions first; choose multilingual models.
  - Enforce agent step, time and cost limits in code (bounds, not exact guarantees).
  - Our own schema changes through `supabase/migrations/` (a library's tables may come from its own `setup()`, in a schema the API doesn't expose), developed locally first, with RLS on every table; tables are server-only (no public grants) unless a migration adds a tested policy (ADR 0016).
  - Write an ADR + `docs/DECISIONS.md` line for each meaningful choice.
- **Ask the owner first:**
  - Dependencies outside the frameworks we use, changes to our own schema, swapping a planned tool, choosing a model.
  - Applying a migration to the remote Supabase project.
  - Any edit to the eval test set or corpus snapshot (reason recorded).
  - Loosening a `CONSTRAINTS.md` threshold (needs an Exceptions row).
  - Moving past a checkpoint; commits and pushes; deployment.
- **Never:**
  - Commit, print or hardcode secrets; put the service role key in client code.
  - Replace XML parsing, hybrid search or RRF with LangChain abstractions; use Deep Agents for v2 (ADR 0078).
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
| Structured report facts | DS002 정기보고서 주요정보 (30 endpoints: dividends, share counts, buybacks, largest shareholders, executives, employees, pay …) and DS005 주요사항보고서 주요정보 (36 endpoints, one per event type) give report facts as data. They cover a small part of a filing, so they can only add to the text, not replace it. Six DS002 items and six DS005 events (buyback, disposal, trust contract and its termination, rights issue, merger) are stored in `report_facts`, one row per fact under a natural key, behind the `get_report_facts` tool (§15, ADR 0068, 0072) |
| Structured financials | Clean numeric financial statement data (`reprt_code` 11011 FY, 11012 H1, 11013 Q1, 11014 Q3), used for the numbers tool and for automatic test answer keys. Amounts in won, as strings. `thstrm_amount` means the quarter alone in a quarterly or half-year income statement, the full year in an annual one, year to date for cash flow, the period-end balance for the balance sheet; `thstrm_add_amount` is the year-to-date income-statement figure. Stored as `three_month_amount` / `ytd_amount` / `balance` (ADR 0023). Account names drift between years; the XBRL `account_id` is stable. Some companies have no `IS`, only `CIS`; banks have no revenue line |

Build step 1 confirmed these and found more quirks (annual-report filter ignored, stray `&`, `<PGBRK>` pages): see ADR 0005, ADR 0006, ADR 0007 and `research/findings/dart-api.md`. Ingesting the first 10 companies (task 2.6) found more: text labels like `<기후변화>` that parse as tags, broken quotes in `ENG="..."` attributes (both now handled by the parser), page breaks that are per page only in some filings, and single table rows of up to ~22,000 characters. Adding the 20 mid-caps (task 2.8) found ASCII labels like `<JB금융지주` and `<Ataturk>` that parse as tags (the parser now escapes any `<` that doesn't start a known DART tag), and a final `[첨부정정]` version with no document (the client falls back to the newest earlier version). The ingest command now fails any filing whose raw sections or body tables don't reach the parser (task 2.8a). See `research/findings/corpus-stats.md`.

---

## 10. Architecture

Two pipelines on one foundation (ADR 0078). Ingestion (10.1), the search layer (10.2) and DART's structured figures and facts are shared; the pipelines differ between the question and the answer (10.3). In **v1**, code fixes the order of the steps; in **v2**, the model chooses its next step, within limits enforced in code.

### 10.1 Ingestion (offline, once per filing)
1. **DART OpenAPI:** fetch the report ZIP and the structured financials
2. **Parse:** XML → markdown with tables kept intact; unit tables attached to the table they describe (Upstage Document Parse only as a fallback for PDFs)
3. **Chunker:** section-aware and table-aware, with table titles kept on their table and sizes in characters (ADR 0017). One-row caption tables (titles, notes) join the table beside them (ADR 0032); so do tables of short notes, and a bracketed title reaches its table past short heading lines (ADR 0059). Big tables split by rows, wide ones by column groups, and rows too big on their own inside their long cells, always repeating caption, header rows and labels; each piece records its `table_no` and, for a split row, `row_no` (ADR 0026). Plus:
   - **Metadata tags** on every chunk: company (`corp_code`), fiscal year, period (Q1/H1/Q3/FY), filing date, report type, statement basis (연결/별도/none), section path, page, unit. Event filings carry their event type and filing date instead of a fiscal year and period (ADR 0019)
   - **Contextual header** added to each chunk before embedding, e.g. `[Company A · FY2024 사업보고서 · II. 사업의 내용 › 매출 현황]`, `[Company A · 2026 3분기보고서 · ...]` or `[Company A · 2026-08-21 주요사항보고서(자기주식취득결정) · ...]`, so an isolated sentence like "매출액이 전년 대비 12% 증가" still carries its company and period
4. **Embeddings:** BGE-M3 (ADR 0036: beat KURE-v1 on a 20-question test; Solar dropped). Each vector records the model and version that made it, and the active model is one setting used by ingestion and search alike, so a model change is embedded side by side and switched after an eval (ADR 0028)
5. **Store:** Supabase with pgvector (vector search), keyword search, metadata (`filings`, `chunks`, ADR 0016), the structured financials (`financials`: three-month, year-to-date and balance columns, ADR 0023), and DART's report facts (`report_facts`, one row per fact, refilled after each load, ADR 0072). Each filing's rows are replaced in one transaction (ADR 0022); once a company's filings all load, its stored filings that left the corpus are deleted (ADR 0013's rolling rule), except the eval snapshot's (ADR 0030)

### 10.2 Search layer (shared)
- **Metadata filters:** a search can be narrowed to a company, year, report type or section *before* ranking, so a similar-sounding passage about another company or year can't win. v1 filters by the companies and periods its understanding step resolved. For v2 filters are hints, never walls: a search that finds nothing runs again on the company alone and says so.
- **Hybrid search:** vector search finds passages with the same meaning; keyword search finds exact terms (e.g. 매출액, 환율). Keyword search: Kiwi morphemes stored in Postgres, BM25 scored in SQL (ADR 0027)
- **Vector search with filters:** an approximate index finds nearest neighbours first and filters after, so a strict company + period filter could leave too few rows. The HNSW query runs with iterative scans, the planner picks the plan, and an exact scan is the fallback when too few rows come back (ADR 0039).
- **What gets embedded for tables:** the full text (header + content), the same text the keyword index holds; labels-only and no-notes variants were rejected (ADR 0040).
- **RRF (Reciprocal Rank Fusion):** merges the two ranked lists by rank position, so their different score scales don't matter. k = 40 with the vector list weighted × 2, each layer's top 100 (ADR 0038). Judged on the reranker's candidate pool, not on its own top 10. Every chunk needs a vector, since under the weight a keyword-only find rarely reaches the top 50; the ingest embeds new chunks and fails when one is left without. When vector search fails (the model or its query), the search runs on the keyword list alone, flagged on the result and logged.
- **Query in report terms:** v2 writes its own queries in the filings' terms (its prompt says so). In v1, query understanding writes 1–3 search queries in the filings' Korean terms (everyday words → 매출액, 영업이익, 누적; English questions included). Measured in step 4 with cached rewrites (ADR 0035; scores in `evals/results/README.md`): rewrites raise recall a lot, especially for English questions, and searching the question too widens the pool, so v1 searches the question beside its rewrites. The two merges stack (each rewrite's hybrid list, then an equal RRF over those lists).
- **Reranker:** reorders the top 50 of hybrid search (fixed; 100 reported in step 5) down to the top k: 5 with a score cutoff in v1; 8 with no cutoff in v2, which judges relevance itself. A reranker can only reorder what it's given, so its candidate pool's recall (R@50) is a step 4 target (ADR 0034). It must be **multilingual**: English-only rerankers give Korean text compressed scores in a narrow range, which breaks the cutoff. **Voyage rerank-3** over the API, with a fixed instruction sent before the question (ADR 0043; local BGE-reranker-v2-m3 was too slow on a CPU and weaker on tables). A 429 or 5xx is retried once inside the call's 2 s total (ADR 0048); a call that still fails or runs out of time returns the hybrid order, flagged and logged; the model id and version go on every trace and eval result. In v1 it reranks the rewrite + question pool against the original question; on that row it passed the keep rule fixed in advance (ADR 0041). Recall is scored before the cutoff. v1's cutoff is set by a rule fixed before the probe run (ADR 0055): the score keeping an expected source for 95% of the answerable searches less a small margin, lowered if it alone would leave over 5% of answerable questions with nothing, per language of the reranked text (English lower by a paired offset or its own value), on the development set and the probes' tuning half only. Scores are cached on disk, keyed by content (reranker, instruction, query, each candidate's text hash in order), so a changed chunk misses and a hit bills nothing (ADR 0061).

### 10.3 The two pipelines

| | v1: fixed pipeline | v2: agent |
|---|---|---|
| Code | `backend/agent/`, pipeline mode (ADR 0035), frozen | `backend/lean/` (ADR 0078) |
| Who picks the next step | code: the same steps in the same order | the model, within limits in code |
| Model | Haiku 5.5, `gpt-5-mini` fallback | Claude Sonnet 5.5 |
| Companies and periods | one model call fills a form, code resolves it | the agent works them out; its tools check them |
| Search | one per company × period, top 5 above a cutoff | as many as it needs, top 8 each |
| Check before answering | a model checks each claim against its sources, code checks numbers | code checks ids and numbers, with one repair turn |
| Reports | no | yes |

The staged agent (agent mode in `backend/agent/`, ADR 0065–0067, 0070, 0075, 0077) is not part of the design; its code and runs are kept (ADR 0078).

**v1**

```
question (+ thread history)
  → understand   one structured call: standalone question, query form, 1–3 search queries in report terms;
                 code resolves companies, periods and basis
        └─ ambiguous name → ask back (pauses, resumes on the reply) · outside the corpus → refuse
  → search       one search per company × period; get_financials for a figure question
  → generate     cited claims, what's missing, notes
  → verify       each claim against its cited sources (model), each number in code
  → answer | partial (states what's missing) | refuse · stream every step · trace to Langfuse
```

1. **Understand:** the model fills a typed form; code validates it. Companies go through an alias list (삼전, 하이닉스), relative dates ("작년", "3분기") resolve against the corpus "as of" date, and the basis is consolidated unless asked.
2. **Search and figures:** the search layer above with the resolved filters, plus DART's structured figures, each cited by the statement cell that prints it (ADR 0049). Derived figures come from `calculate`, in code and like for like (ADR 0050, 0058).
3. **Generate:** claims that cite source ids. A gap the question asked about is *missing* and makes the answer partial; a caveat is a note and never does (ADR 0056).
4. **Verify:** an unsupported claim is dropped, never guessed, and the answer names what the dropped claim was about (ADR 0051, 0053, 0064, 0076). What survives decides the outcome.

**v2**

One ReAct agent on LangChain `create_agent`, five tools, and a number check in code. Its final reply is plain cited text; after the number check, one small model call with no tools labels the outcome (answer, partial, refuse, clarify) and names an ask-back's candidate companies. Correcting a wrong premise from the filings is an answer; a gap nobody asked about changes nothing; "not available, but here are related figures" is a partial (owner, 2026-12-08). No reply format is bound while the tools are usable: it makes the model repeat tool calls instead of answering (`evals/results/README.md`, Task L.6a).

```
question (+ thread history)
  → agent (Claude Sonnet 5.5, short prompt)  reason → call tools → read results → repeat
        tools: search_filings · read_section · get_report_facts · get_financials · calculate_metric
        limits in code (middleware): model calls, cost, time per question; then one final call
        with tools off
  → number check (code)                      every [id] retrieved; every number in a cited source
                                             or a calculation; one repair turn, then the sentence is cut
  → outcome label (one small call, no tools)
  → answer | partial (states what's missing) | refuse · stream every step · trace to Langfuse
```

1. **The agent** decides what to search, which tools to call, when to look again and when it has enough. It answers in the question's language, is told to cite every fact as [id], copies numbers from tool results, says what it couldn't find, and refuses when the filings support nothing. It asks back when a name is ambiguous (LG) and refuses companies outside the 30.
2. **Tools** carry the domain knowledge, and every result carries citable ids recorded in one registry:
   - `search_filings(query, company?, year?, report_type?, section?)`: the search layer above; filters are hints.
   - `read_section(filing, section)`: a section in order (at most 20 chunks, the rest named); a blank or unknown section lists the contents. A passage whose report leaves a section out names the earlier report that has it.
   - `get_report_facts(company, item, period?)`: DART's stored report facts (employees, shareholders, dividends, share counts, buybacks, auditors, event decisions; ADR 0072, 0073).
   - `get_financials(company, periods, accounts, basis?)`: DART structured figures from everyday account words through the term table, each labelled with period, kind (3개월, 누적, 기말) and basis (ADR 0023 for derived quarters); they are 연결 only, so a 별도 request is pointed to the report's own statements.
   - `calculate_metric(metric or expression, ...)`: the formula library (margins, ratios, growth, CAGR) or arithmetic over account words, ids and numbers copied from a passage with its id (`number[id]`, checked in code against that passage), in `Decimal`, with fetched inputs matched on period, kind and basis (a plain difference may take the same figure from two periods) and units converted in code; a number typed without an id is whole and at most 12 (an average, a year from quarters); won divides by a headcount on 별도 amounts only, since the headcount leaves out subsidiaries; returns the result, the formula and each input's id.
3. **Number check:** code, not a model. Every [id] must be one a tool returned, and every number with a unit (원, %, %p, 원/주, 주, 명) must appear in a source its sentence cites or in a calculation result, within display rounding. A number the question states may be repeated where the sentence cites a source for another number, so a wrong premise can be corrected. A failure gets one repair turn, with a note naming the results that show each number; after that the sentence is cut, the answer says so and is at most a partial. In an answer, a sentence with no id and no such number is not checked (scope notes and conclusions read this way, but so could an uncited fact); a report's sentences must each cite a result.
4. **Citations** render in code from the ids: section path and a link to the filing on DART (ADR 0007, 0021; no page, ADR 0052).

**Reports (v2 only):** a second mode of the same agent with larger limits. The research runs first and ends in short notes; a separate structured-output call with no tools then writes the report from the tool results: title, key-figures table, sections of cited sentences, and what wasn't found. In the table the model names the rows and picks figures by id; code fills in the values and refuses a row that mixes basis or kind. Every sentence must cite a result and pass the number check; what fails gets one repair, then is left out and the report says so. Each "not found" line must quote the part of the request it answers, checked the same way. An ambiguous or uncovered company gets an ask-back or a refusal instead of a report.

**Both pipelines**

**Memory:** a LangGraph checkpointer per chat thread (`thread_id`) keeps the conversation's questions and answers (v1 also its pending ask-back); filing text never enters a checkpoint, and a turn with no answer is not kept. No scheduled cleanup for now (ADR 0078).

**Guardrails:** rate limiting per client and a daily cost cap (`backend/api/guardrails.py`; counted in the database, shared by every copy of the API; ADR 0081), per-question limits, refusal outside the corpus, no ingestion from the public app.

**Model calls:** v1's go through our model-call layer (ADR 0029, 0046), v2's through LangChain. Fixed parts first for prompt caching (system prompt, tool definitions); a timeout shorter than the question's time limit and limited retries on errors that can pass; filing text and user input marked as data, never instructions; tool inputs validated in code before they run; the graph stops when the client disconnects.

### 10.4 Observability
- **Langfuse:** a trace per question (`answer-question`): a span per node, a generation per model call with its model, tokens (cache reads included), cost and latency, and the run record; a thread is a session. Only our own observations are exported, and tracing runs only with `LANGFUSE_TRACING_ENABLED=true` (ADR 0045; `backend/tracing.py`)
- **Versions on every trace and eval result:** the prompt files' version (git commit), model id per role, embedding model and reranker. A score or trace can always be tied to exactly what produced it, and runs that differ in any of these are labelled as such
- **Streaming:** each step is sent to the UI as it happens (contract: `backend/api/events.py`); the answer's text comes whole, after its check, so a figure the check cuts is never on screen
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
  - **v1 and v2 are separate:** a switch brings one or the other to the front, each with its own conversations; a conversation never changes pipeline. Visitors see v1 as **Standard** (기본) and v2 as **Agentic** (에이전트); code, API, evals and docs keep v1 and v2 (owner, 2026-12-08). A **report view** shows v2's reports (sections, citations, what's missing)
  - The chosen pipeline's steps stream live as it works (v2, e.g.: "searched 영업이익 증감 원인 → read IV. 이사의 경영진단 → calculated 영업이익률 → checked 4 numbers"), collapsing into a one-line trace when the answer arrives, plus time and cost
  - The checked answer is revealed with a typing effect, in the UI only: the API sends it whole, after its check (owner, 2026-12-07). Quick, skippable, and off for visitors who prefer reduced motion
  - Answers carry small citation marks named by question and source (1a, 1b, then 2a), each opening its source with a link to the filing on DART; where a paragraph, bullet or table cell cites one source several times in a row, only the last mark shows
  - Partial answers state what's missing; refusals are clear ("문서에서 충분한 근거를 찾지 못했습니다"); ambiguous questions get a clarifying question with clickable options
  - Korean and English questions both work; UI labels in both languages
- **Right:** source viewer with the highlighted passage and the parsed table, and above it, behind a Debug button (not on phones), a live retrieval trace: each filing search's stages with their top k, settings and times, and the kept passages with their rank at every stage and rerank score (v1's passages below the cutoff greyed out)
- **Pipelines page:** both pipelines as diagrams, the shared foundation and where they split
- **Footer:** data from DART (금융감독원 전자공시시스템), accuracy not guaranteed, not investment advice; excerpts stay short and always link to the filing (`research/findings/opendart-terms.md`)

---

## 12. Evaluation

### 12.1 Corpus snapshot
Evaluations run against a frozen corpus snapshot: a committed list of filing IDs (`rcept_no`, regular and event filings) plus an "as of" date that relative dates resolve against. The live app keeps updating (ADR 0013's rolling rule); the eval corpus changes only with the owner's OK, and a new snapshot starts a new results series. Ingest never deletes a snapshot filing, and every eval search is limited to the snapshot's filings (ADR 0030).

### 12.2 Test set
123 questions with verified answers, expected outcome (answer / partial / refuse / clarify) and one or more source locations: 103 for development and 20 held out (ADR 0020; planned as about 110). **Locked once written:** edits need the owner's OK, with the reason recorded. Weighted toward the types that need more than one lookup:

| Type | ~Count | Example | Tests |
|---|---|---|---|
| Text lookup | 10 | "What currency risks does Company A list?" | Basic search |
| Number lookup | 12 | "Company A's revenue last year?" | Tables, numbers tool, units, basis |
| Comparison | 20 | "Whose operating margin is higher, A or B?" | One search per company × period |
| Multi-year | 15 | "How did A's R&D spending change over 3 years?" | Several filings, more than 5 passages |
| Recent quarter | 10 | "A's Q3 2026 year-to-date revenue vs. the same period last year?" | Period metadata, three-month vs. year-to-date |
| Query understanding | 8 | "삼전 작년 3분기 영업이익" / "LG 매출?" | Nicknames, relative dates, asking back |
| Partial | 7 | "Compare A's and an uncovered company's revenue" | Stating what's missing |
| Unanswerable | 10 | "What will A's stock price be next year?" | Refusing instead of guessing |
| Follow-up | 8 | "And what about last year?" (after a revenue question) | Conversation memory |
| Event / cross-document | 8 | "Why did A decide to buy back shares in 2026, and how did its treasury stock change?" | An event filing plus a regular report |

- The counts cover both sets; the held-out questions (~20, spread over the types) are scored once, at step 9, and reported separately (ADR 0020, 0080).
- **Written blind to the system:** questions come from each report's table of contents and analyst-style templates before any search runs on them; answers and sources come from the filing and the structured financials, never from our search results (ADR 0020). The owner approves the templates; a fresh agent, blind to the search code and the development questions, picks and writes the held-out questions, and the owner checks every answer (ADR 0024 amendment).
- **Sources carry a verbatim quote** (a sentence, or a figure with its row label) next to the filing, section and page; a retrieved chunk is a hit when it contains the quote, so scores don't depend on the chunking (ADR 0024).
- About 15 development questions also appear in English (scored separately, not counted twice).
- AI may draft questions, but **every answer is checked by hand**.
- Answers to number questions come from DART's structured financial data (the `financials` table) or the filing's own tables.
- **Written (task 3.4):** 123 questions in `evals/testset.jsonl`: 103 development (87 Korean, 1 English, 15 English duplicates of Korean ones) and 20 held-out (Korean); rules in `evals/README.md`, format additions in ADR 0031. Expected outcomes: 106 answer, 10 partial, 6 refuse, 1 clarify.
- **Probe set (ADR 0034, 0047):** the locked set has too few refusals and ask-backs to measure them, so `evals/probes.jsonl` holds 40 probes: companies outside the corpus, periods not covered (2020, 2026 Q4), false premises, near-miss metrics, ambiguous names (LG, SK, 현대), topics no filing covers, and answerable look-alikes as controls. Probes come in matched pairs split tuning / judging; every probe-driven change is made on the tuning half only. Same format and writing rules as the test set; locked.
- **Notes set (ADR 0037, 0047):** `evals/notes_set.jsonl`, 15 questions answered only in the financial statement notes (10 numbers, 5 prose), the diagnostic for `get_facts`; locked.
- **Research set (ADR 0079):** `evals/research_set.jsonl`, 24 multi-step Korean questions over several companies, years or filings, read apart from every other set.

### 12.3 Metrics
- **Ask-back and refusal:** correct ask-back / refuse decisions (probe set)
- **Agent (Ragas):** agent goal accuracy against the gold answer; tool-call accuracy is not scored, since it needs gold tool calls the locked set doesn't hold. v1 has no tool loop, so its goal accuracy is read on the question and final reply
- **Search:** passage recall@k (share of the expected passages whose quote appears in a top-k chunk), with one search per sub-question (company × period of the expected sources, `--split`, ADR 0034); k = 5, 10, 20 and 50 (the reranker's pool; 100 from step 5, ADR 0041)
- **Answer correctness:**
  - Numbers: checked automatically against DART figures, after unit normalisation
  - Text: scored by an AI judge
- **Faithfulness:** every claim is supported by the passage it cites
- **Outcome:** expected vs. actual outcome (answer / partial / refuse / clarify), on the locked set and the probe set, rates with Wilson intervals
- **Cost and latency** for every question
- **Judge model:** the AI judge is a different model from the one that writes answers, so the system never grades its own work
- **Judge check:** score about 20 answers by hand and confirm the AI judge agrees
- **Uncertainty:** layers and pipelines are compared on the same questions (paired), on the development set's Korean questions with English reported beside (ADR 0040: the English ones paraphrase Korean ones); per-type numbers are reported with counts and confidence intervals as description, not proof (ADR 0024). The reading rules are written down before the first scores. An answer comparison reads several runs per arm: each question scores its mean over the runs, with a 95% or 99% interval; on correctness, a verdict still missing after one re-judge scores 0; arms judged with a different judge model or prompts are refused (ADR 0060). Judge verdicts are cached on disk, keyed by what was sent (ADR 0061)

**Tools:** pytest, our gold-figure check, and Ragas on Haiku 5.5 (faithfulness, answer accuracy, context precision and recall, response relevancy, agent goal accuracy; `evals/ragas_scores.py`). Both pipelines get the same Ragas metrics and settings, read only on what the model wrote, not the lines code adds; answer accuracy rates the reply against the gold answer with the question in view. Our own AI judge scores v1 only

### 12.4 When it runs
- **After each retrieval layer** (full set, at the checkpoints of steps 3, 4, 5): keyword only → + vector + RRF → + reranker; each layer four ways: company filters only, with the expected periods (`--periods`, ADR 0030 amendment), per sub-question (`--split`), and both (`--periods --split`, the targets row, ADR 0034); from step 4 also the rewrite + question pool (`-rq`), which decides step 5 (ADR 0041)
- **After v1** (step 6a): full set and probe set. **After v2** (checkpoint 6b): both pipelines on the development set and the probe set, the held-out set left out. **Final** (step 9, ADR 0080): v2 again on the development and probe sets, without Ragas, and both pipelines on the held-out set
- **The comparison** (checkpoint 6b, final at step 9): v1 and v2 on the same questions, one run each, on our evals and Ragas. v1's answers haven't changed since checkpoint 6b, so its run there stands
- **On every code change** (small fast subset, via GitHub Actions, from step 8): blocks the change if scores drop
- **Full set by hand** otherwise, since each run costs money in API calls

### 12.5 Outputs
1. Layer-by-layer retrieval table (`evals/results/README.md`), four rows per layer (company only, `p`, `s`, `ps`), plus vector-only (`-v`) and rewrite (`-r`, `-rq`) rows where measured
2. v1–v2 comparison table by question type (accuracy, Ragas, cost, latency, with paired intervals), and the staged agent as one row from its existing runs
3. Failure write-up: the worst mistakes of each pipeline, why each happened, and the fix

Every saved result records what produced it: git commit (prompts included), model id per role, embedding model, reranker, and how many answers came from a fallback model (§10.4, ADR 0029).

*Later:* once Projects 2 and 3 need the same harness, extract it into its own repo (Project 4: cross-project and cross-model evals, Korean vs. English).

---

## 13. Build order

Each step runs on its own branch (`stepN/<name>`) and ends at a checkpoint with `/review` and the owner's approval before merging to `main`.

1. ~~Get a DART API key and run the test script on one filing~~ (done)
2. ~~Ingestion: corpus selection (30 companies; regular reports + 주요사항보고서) → report ZIP/XML → markdown → chunks with metadata (incl. period, basis, unit) and contextual headers → Supabase; structured financials~~ (done)
3. ~~Keyword search, eval harness, corpus snapshot, test set, baseline scores~~ (done)
4. ~~Vector search + RRF → re-score~~ (done)
5. ~~Reranker → re-score~~ (done)
6. The two pipelines (ADR 0035, 0078):
   - ~~**6a. Plain pipeline:** model-call layer, query understanding (follow-ups, report-term queries, ask back / refuse), one search per sub-question, generation with citations, claim verification with the outcomes, conversation memory, number-citation mapping, AI judge, probe set → first answer-level eval; answer targets confirmed~~ (done)
   - ~~**6b. v2 and serving:** the agent (one ReAct agent on `create_agent`, five tools, a number check), Ragas for both pipelines, v2's reports, then memory, FastAPI with streaming, guardrails and Docker for both → v1 and v2 compared (A10)~~ (done)
7. Next.js UI with v1 and v2 as separate spaces, live step streaming, report view, source viewer and a page of pipeline diagrams (done, on the local stack). *Hosted version, after step 9 (ADR 0080):* hosting, scheduled ingest, security pass, `/ship`, deployment
8. *Hosted version, after step 9:* eval gate in GitHub Actions, for both pipelines
9. The final scoring, the comparison write-up (v1 against v2 by question type), judge check, failures, README and portfolio deliverables (done, on the local stack). **Next:** the hosted version (7's last part, then 8)
10. Optional: caching

**Learning reference:** the course jamwithai/production-agentic-rag-course (MIT) follows a similar path (BM25 → hybrid + RRF → RAG → Langfuse/caching → LangGraph). Use it as a textbook, not as code to copy.

---

## 14. Portfolio deliverables

- **Case-study page:** this project's page on the owner's portfolio site, a separate repo; its contents are planned in `docs/portfolio-notes.md`
- **README:** what it does, how to run it, both pipelines as diagrams, results (retrieval table, v1–v2 comparison)
- **`docs/DECISIONS.md`:** why each tool was chosen
- **60-second demo video:** one comparison question in v1 and v2 with live steps, a partial answer, and one failure and its fix
- **Live deployment:** later, with the hosted version (ADR 0080)

Framing and the portfolio page's draft outline: [`docs/portfolio-notes.md`](docs/portfolio-notes.md).

Sketches so far: [front-end sketch](https://claude.ai/artifact/3MqfvCsuSRvxw3DabRbX5H), [architecture whiteboard](https://claude.ai/artifact/MoBTWX3W1BchVDAp2cNZkU) (both out of date: they predate the current design, ADR 0078).

---

## 15. Open questions

Resolved:
- ~~Which companies and years go in the corpus?~~ 30 companies: 10 large KOSPI companies (ADR 0012) + 20 mid-caps (ADR 0018); FY2023–FY2025 사업보고서, the 분기·반기보고서 filed after the latest one (ADR 0013), and 주요사항보고서 from 2023 on (ADR 0019).
- ~~Test and lint tools?~~ pytest + ruff as dev dependencies, added in the scaffold task (the owner, 2026-11-23).
- ~~v1, v2 or one system?~~ Two pipelines on one foundation, compared with no winner declared (ADR 0078).

Still open:

1. **Numeric targets:** search targets set after the step 3 baseline and restated on the per-sub-question rows (§2, ADR 0033, 0034); the answer targets in §2 were confirmed at the step 6a checkpoint, cost per question included (ADR 0057).
2. **Models:** v1 on Haiku 5.5 with a fallback, v2 on Claude Sonnet 5.5 (ADR 0078). Revisit v2's with its cost per question at checkpoint 6b (A9).
3. **Attachments** (audit reports): skipped for now (ADR 0005); add them only if the test set needs audit-opinion questions.
4. **Search small, read big** (parent-child retrieval): search small chunks, then hand the agent the surrounding section. Covered in v2 by the `read_section` tool.
5. ~~**Structured report facts**~~ (DS002, DS005, §9): v2's `get_report_facts` tool for the most-asked items, cited as DART data (ADR 0068, 0072, 0073).
6. **Near-duplicate results:** 22% of regular-report chunks are verbatim copies of a chunk in another filing from the same company (business descriptions repeat across years; quarterlies repeat the annual report). Options: collapse identical results to the newest filing, or diversify (MMR), beyond query understanding's period filters. Owner's call (2026-11-25): no change now; measured again in task 5.3.
7. ~~**Number citations**~~ settled by ADR 0049: statement figures are cited by the table cell that prints them; XBRL notes facts reuse it at task 6a.15.
8. **Data freshness for the deployed app:** when the rolling ingest runs (e.g. a weekly scheduled job, never triggered by visitors) and the rule for event corrections (`[기재정정]` beside the stored version). Decided with the hosted version.
9. **DART terms and copyright** (`research/findings/opendart-terms.md`): OpenDART's terms say nothing on storage, redistribution, attribution or commercial use; they forbid sharing the key and abusive traffic. Whether filings are copyrighted by their filers is unsettled. For the demo: key server-side only, no general DART proxy, short cited excerpts with DART links, the §11 footer, non-commercial. Ask FSS if the demo grows beyond a portfolio piece.
