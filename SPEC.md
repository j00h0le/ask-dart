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
- As an analyst, I ask a Korean question about a company's filing and get an answer with numbered citations (section path) I can click to see the passage, plus a link to the original filing on DART.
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

1. **Citations:** every answered claim in the full eval run cites at least one passage (section path and a link to the filing on DART, no page, ADR 0052) that exists in the stored chunks; numbers from the numbers tool cite the statement table they appear in (figure → chunk mapping, ADR 0035); figures with no matching chunk are counted separately.
2. **Four outcomes scored:** answers, partial answers, refusals and ask-backs each scored against the expected outcome (refusal rate on unanswerable, false-refusal rate on answerable, gap-statement accuracy on partial, clarify rate on ambiguous), on the locked test set plus the refusal and clarify probe set (ADR 0034), with confidence intervals.
3. **Query understanding scored:** company, period and statement-basis resolution accuracy reported on the test set.
4. **Layer-by-layer retrieval table:** passage recall after each search layer (BM25 → + vector + RRF → + reranker), on the same locked test set and corpus snapshot, scored per sub-question (ADR 0034).
5. **Ablation table:** full system vs. the plain pipeline of step 6a (ADR 0035) and vs. the system with one component switched off (planner/router, evidence check + retry, numbers tool, section tools, `calculate`, `get_table`, ask-back from the loop, claim verification; ADR 0042), by question type: accuracy, cost, latency.
6. **Number answers** checked automatically against DART structured financials, with unit normalisation.
7. **Judge check:** about 20 answers scored by hand, with agreement against the AI judge reported.
8. **CI:** every push runs tests and lint; from step 8, a small eval subset blocks a change whose scores drop.
9. **Deployed:** a public demo with the three-column UI and live step streaming, rate limits and a cost cap, and Langfuse traces for every query.
10. **Write-up:** the 5 worst failures, why each happened, and the fix.

### Numeric targets (ADR 0033, restated by ADR 0034; step 5's gate by ADR 0041)

**Search (set after the step 3 baseline; checked at the step 4 and 5 checkpoints).** On the `ps` rows of the layer table (`evals.run --periods --split`): period filters and one search per sub-question, which is how the agent searches. The other rows are still reported. These rows search the expected sources' company × period, so they are a ceiling that assumes perfect routing; step 6a measures recall with its own resolved filters. Scores per layer: `evals/results/README.md`.

| # | Target |
|---|---|
| S1 | A layer is kept only if recall@10 improves in the paired comparison against the previous layer, with the 95% interval's lower bound above 0; read on the Korean questions (ADR 0040). For step 5, ADR 0041's rule decides and S1 is reported |
| S2 | Step 4 (vector + RRF): R@50 ≥ 0.80 (the reranker's candidates) and R@20 ≥ 0.65 |
| S3 | Step 5 (reranker over the top 50): R@10 ≥ 0.65, and at least 0.80 × R@50 of the row it reranks (0.72 on row 2ps); reported beside ADR 0041's keep rule |
| S5 | Hybrid search in the database: median ≤ 150 ms, p95 ≤ 400 ms; reranking 50 candidates: p95 ≤ 1.5 s on the deployed setup |

**Step 5 keep rule (ADR 0041):** the reranker stays if, on row 3ps-rq (the step 4 rewrite + question pool reranked against the original question, 81 Korean questions), paired against 2ps-rq, R@5 improves on average and neither R@5 nor R@10 has an interval lower bound below −0.03. Step 6a searches that pool and reads the top 5 and the cutoff, so that row decides; row 3ps reports S1 and S3. Recall is scored before the cutoff.

Reported, not gated: English vs. Korean R@10 on the 16 English questions (was S4; too few questions to gate on). No per-type targets (too few questions per type, ADR 0024); recent quarter and event are on a watch list in `evals/results/README.md`.

**Answers (confirmed at the step 6a checkpoint, ADR 0057).** Development set, plus the probe set where noted; rates with Wilson intervals:

| # | Target | Bar |
|---|---|---|
| A1 | Citations point to stored passages (figures without a matching chunk counted separately) | 100% |
| A2 | Claims supported by the passage they cite (AI judge) | ≥ 95% |
| A3 | Refusal rate on unanswerable questions (locked set + probe set) | ≥ 90% |
| A4 | False-refusal rate on answerable questions | ≤ 10% |
| A5 | Number answers matching DART figures after unit normalisation, on the figures the question asked for (`evals/context_figures.json`; every gold figure reported beside it) | ≥ 80% |
| A6 | Query understanding resolved correctly: company / period / basis (where gold states one; strict basis reported); ask-back on ambiguous names (probe set) | ≥ 95% / 90% / 90%; ≥ 80% |
| A8 | Simple route: first streamed step ≤ 2 s; full answer p50 ≤ 8 s, p95 ≤ 15 s (complex route reported) | gated from step 7 on the deployed setup; reported before |
| A9 | Pipeline cost per question (judge excluded) | p95 ≤ $0.01 |
| A10 | Step 6b agent vs. step 6a plain pipeline: answer accuracy on comparison and multi-year questions, paired, 95% interval above 0 (ADR 0035; measure, repeats, baseline and component keep rules: ADR 0060) | checked at 6b |

Reported, not gated: the held-out set beside the development set (was A7; 20 questions carry about ±0.20 of noise); the confidently-wrong rate (answers given with a wrong figure or an unsupported claim), a headline number of its own, never merged with refusals; and an oracle-evidence run, the same questions answered from their gold sources, which splits each miss and each false refusal (A4) into search vs. generation or verification (`research/findings/agentic-rag-references.md`).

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
| Agent orchestration | LangGraph explicit `StateGraph`: a plain pipeline first (step 6a), then the step-capped research loop (step 6b; ADR 0014, 0035) | steps 6a–6b |
| Conversation memory | LangGraph checkpointer (`thread_id`): in memory in 6a, Postgres in a private schema by our migration in 6b (ADR 0045) | steps 6a–6b |
| LLM | Claude Haiku 5.5 for understand, generate and verify, with OpenAI `gpt-5-mini` as fallback; Claude Sonnet 5.5 as the judge, no fallback; spend caps per question, per run and per month (ADR 0029, 0044) | step 6a |
| Backend | FastAPI with streaming, rate limiting, a cost cap and a `/metrics` endpoint, in Docker | step 6b |
| Frontend | Next.js + TypeScript + Astryx (ADR 0008) | step 7 |
| Evaluation | Own harness (`evals/`, pytest; ADR 0024, 0030, 0034), GitHub Actions; Ragas or DeepEval only if they beat a short own judge prompt for the AI-judge metrics (step 6a) | steps 3, 6a, 8 |
| Observability | Langfuse Cloud, free Hobby plan, switched by an explicit flag (ADR 0045) | step 6a (traces), 6b (live app) |
| Optional | Caching (Supabase table or Redis) | step 10 |

Exact versions live in `pyproject.toml` / `uv.lock` (and later `frontend/package.json`). Each new dependency needs the owner's OK and, if it's a meaningful choice, an ADR.

---

## 4. Commands

The working commands live in `docs/COMMANDS.md` (one home, so they can't drift).

Planned (become real when their task lands):

```
Evals:        uv run python -m evals.run [--subset fast] [--ablate <component>]   # fast subset step 8, ablations step 9
API:          uv run fastapi dev backend/api/main.py                    # step 6b
Frontend:     cd frontend && npm run dev                                # step 7
Astryx:       cd frontend && npm run astryx -- <search|component|doctor>  # step 7
```

---

## 5. Project structure

```
backend/            Python package (ADR 0003)
  ingest/           DART client, XML → markdown, chunker, loaders, financials
  search/           keyword, vector, RRF, reranker (the agent's search tool)
  agent/            query understanding (incl. follow-ups), pipeline and verification (6a), router, research loop, tools (6b)
  api/              FastAPI app with streaming (step 6b)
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
- **Evals (`evals/`):** the locked 123-question test set (development + held-out, ADR 0020) and the refusal and clarify probe set (from step 6a, ADR 0034) on a frozen corpus snapshot (section 12). Full runs at the checkpoints of steps 3, 4, 5, 6a, 6b, 7 and 9, scores saved to `evals/results/`; a small fast subset in CI from step 8.
- **Frontend (step 7):** component checks plus accessibility checks (`accessibility-engineering`), and `npm run astryx -- doctor`.
- **Coverage and other thresholds:** set in `CONSTRAINTS.md` by `/constraints`; never lowered to make a change pass.

---

## 8. Boundaries

- **Always:**
  - Read `.ade/state.md` and this spec before a build step; follow the build order.
  - Run tests and lint before each commit; one commit per task, including its tests and the ticked task in `tasks/todo.md`.
  - Cache DART downloads in `data/raw/`; look companies up by stock code.
  - Cite the section path and the DART link (no page, ADR 0052); refuse when there's no supporting passage; state gaps in partial answers.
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
| Structured report facts | Not used yet. DS002 정기보고서 주요정보 (30 endpoints: dividends, share counts, buybacks, largest shareholders, executives, employees, pay …) and DS005 주요사항보고서 주요정보 (36 endpoints, one per event type) give report facts as data. They cover a small part of a filing, so they can only add to the text, not replace it. Six DS002 items and six DS005 events (buyback, disposal, trust contract and its termination, rights issue, merger) are stored in `report_facts`, one row per fact under a natural key, behind the `get_report_facts` tool (§15, ADR 0068, 0072) |
| Structured financials | Clean numeric financial statement data (`reprt_code` 11011 FY, 11012 H1, 11013 Q1, 11014 Q3), used for the numbers tool and for automatic test answer keys. Amounts in won, as strings. `thstrm_amount` means the quarter alone in a quarterly or half-year income statement, the full year in an annual one, year to date for cash flow, the period-end balance for the balance sheet; `thstrm_add_amount` is the year-to-date income-statement figure. Stored as `three_month_amount` / `ytd_amount` / `balance` (ADR 0023). Account names drift between years; the XBRL `account_id` is stable. Some companies have no `IS`, only `CIS`; banks have no revenue line |

Build step 1 confirmed these and found more quirks (annual-report filter ignored, stray `&`, `<PGBRK>` pages): see ADR 0005, ADR 0006, ADR 0007 and `research/findings/dart-api.md`. Ingesting the first 10 companies (task 2.6) found more: text labels like `<기후변화>` that parse as tags, broken quotes in `ENG="..."` attributes (both now handled by the parser), page breaks that are per page only in some filings, and single table rows of up to ~22,000 characters. Adding the 20 mid-caps (task 2.8) found ASCII labels like `<JB금융지주` and `<Ataturk>` that parse as tags (the parser now escapes any `<` that doesn't start a known DART tag), and a final `[첨부정정]` version with no document (the client falls back to the newest earlier version). The ingest command now fails any filing whose raw sections or body tables don't reach the parser (task 2.8a). See `research/findings/corpus-stats.md`.

---

## 10. Architecture

One agentic system (ADR 0014): a fixed shell of steps where reliability matters, around a flexible research loop where the model chooses tools, with every cap enforced in code. The router decides how much work each question gets, so simple lookups stay fast.

### 10.1 Ingestion (offline, once per filing)
1. **DART OpenAPI:** fetch the report ZIP and the structured financials
2. **Parse:** XML → markdown with tables kept intact; unit tables attached to the table they describe (Upstage Document Parse only as a fallback for PDFs)
3. **Chunker:** section-aware and table-aware, with table titles kept on their table and sizes in characters (ADR 0017). One-row caption tables (titles, notes) join the table beside them (ADR 0032); so do tables of short notes, and a bracketed title reaches its table past short heading lines (ADR 0059). Big tables split by rows, wide ones by column groups, and rows too big on their own inside their long cells, always repeating caption, header rows and labels; each piece records its `table_no` and, for a split row, `row_no` (ADR 0026). Plus:
   - **Metadata tags** on every chunk: company (`corp_code`), fiscal year, period (Q1/H1/Q3/FY), filing date, report type, statement basis (연결/별도/none), section path, page, unit. Event filings carry their event type and filing date instead of a fiscal year and period (ADR 0019)
   - **Contextual header** added to each chunk before embedding, e.g. `[Company A · FY2024 사업보고서 · II. 사업의 내용 › 매출 현황]`, `[Company A · 2026 3분기보고서 · ...]` or `[Company A · 2026-08-21 주요사항보고서(자기주식취득결정) · ...]`, so an isolated sentence like "매출액이 전년 대비 12% 증가" still carries its company and period
4. **Embeddings:** BGE-M3 (ADR 0036: beat KURE-v1 on a 20-question test; Solar dropped). Each vector records the model and version that made it, and the active model is one setting used by ingestion and search alike, so a model change is embedded side by side and switched after an eval (ADR 0028)
5. **Store:** Supabase with pgvector (vector search), keyword search, metadata (`filings`, `chunks`, ADR 0016), the structured financials (`financials`: three-month, year-to-date and balance columns, ADR 0023), and DART's report facts (`report_facts`, one row per fact, refilled after each load, ADR 0072). Each filing's rows are replaced in one transaction (ADR 0022); once a company's filings all load, its stored filings that left the corpus are deleted (ADR 0013's rolling rule), except the eval snapshot's (ADR 0030)

### 10.2 Search layer (the agent's main tool)
- **Metadata filter first:** narrow to the right company, period, basis or section *before* ranking, so a similar-sounding passage about another company or year can't win. The agent searches once per sub-question (company × period), each with its own filters.
- **Hybrid search:** vector search finds passages with the same meaning; keyword search finds exact terms (e.g. 매출액, 환율). Keyword search: Kiwi morphemes stored in Postgres, BM25 scored in SQL (ADR 0027)
- **Vector search with filters:** an approximate index finds nearest neighbours first and filters after, so a strict company + period filter could leave too few rows. The HNSW query runs with iterative scans, the planner picks the plan, and an exact scan is the fallback when too few rows come back (ADR 0039).
- **What gets embedded for tables:** the full text (header + content), the same text the keyword index holds; labels-only and no-notes variants were rejected (ADR 0040).
- **RRF (Reciprocal Rank Fusion):** merges the two ranked lists by rank position, so their different score scales don't matter. k = 40 with the vector list weighted × 2, each layer's top 100 (ADR 0038). Judged on the reranker's candidate pool, not on its own top 10. Every chunk needs a vector, since under the weight a keyword-only find rarely reaches the top 50; the ingest embeds new chunks and fails when one is left without. When vector search fails (the model or its query), the search runs on the keyword list alone, flagged on the result and logged.
- **Query in report terms:** query understanding writes 1–3 search queries in the filings' Korean terms (everyday words → 매출액, 영업이익, 누적; English questions included). Measured in step 4 with cached rewrites (ADR 0035; scores in `evals/results/README.md`): rewrites raise recall a lot, especially for English questions, and searching the question too widens the pool, so 6a searches the question beside its rewrites. The two merges stack (each rewrite's hybrid list, then an equal RRF over those lists); the outer merge is read again at checkpoint 6a.
- **Reranker:** reorders the top 50 of hybrid search (fixed; 100 reported in step 5) down to the top k (default 5, set per call), with a score cutoff. A reranker can only reorder what it's given, so its candidate pool's recall (R@50) is a step 4 target (ADR 0034). It must be **multilingual**: English-only rerankers give Korean text compressed scores in a narrow range, which breaks the cutoff. **Voyage rerank-3** over the API, with a fixed instruction sent before the question (ADR 0043; local BGE-reranker-v2-m3 was too slow on a CPU and weaker on tables). A 429 or 5xx is retried once inside the call's 2 s total (ADR 0048); a call that still fails or runs out of time returns the hybrid order, flagged and logged; the model id and version go on every trace and eval result. In step 6a it reranks the rewrite + question pool against the original question; on that row it passed the keep rule fixed in advance (ADR 0041). Recall is scored before the cutoff. The cutoff is set by a rule fixed before the probe run (ADR 0055): the score keeping an expected source for 95% of the answerable searches less a small margin, lowered if it alone would leave over 5% of answerable questions with nothing, per language of the reranked text (English lower by a paired offset or its own value), on the development set and the probes' tuning half only. Scores are cached on disk, keyed by content (reranker, instruction, query, each candidate's text hash in order), so a changed chunk misses and a hit bills nothing (ADR 0061).

### 10.3 The agent pipeline

Built in two steps (ADR 0035): **6a** is a plain pipeline (understand → search per sub-question → generate → verify) and the baseline the agent must beat; **6b** adds the router, planner, research loops and evidence check, each kept only if it beats 6a on the same questions. Both run from one entry point, `answer_question(..., mode="pipeline" | "agent")`. Agent mode replaces the search step with the research step. Each mode keeps its own rerank cutoffs (ADR 0055), and every result and eval run records its mode.

```
question (+ thread history)
  → 1. Understand           one structured call: standalone question (follow-ups),  (fixed)
                            typed query form, 1–3 search queries in report terms;
                            code resolves companies, periods, basis
        └─ ambiguous → ask back (graph pauses, resumes on reply) · unknown company / out of scope → refuse
  → 2. Route                simple | complex                                      (rules only, ADR 0070; 6b)
        complex → plan sub-questions: text per company × period; figures batched in one get_financials call
  → 3. Research loop        one loop per sub-question, run in parallel;           (flexible, bounded; 6b)
        model picks tools; code caps steps, time, cost
        tools: search_filings · get_financials · get_report_facts · list_filings · list_sections
               · read_section · get_table · calculate · ask_user (ADR 0042)
        caps hit → best-effort step: write up what was found, name what's missing
        (6a: one search per sub-question with the rewritten queries, no loop)
  → 4. Evidence check       rules first (a reranked passage above the cutoff, or the figure found);  (cap in code; 6b)
                            LLM grade only when unclear; weak → rewrite + retry, ≤2
  → 5. Generate             answer with numbered citations, in the question's language
  → 6. Verify               each claim vs. its cited sources; numbers checked in code
        → answer | partial (states what's missing) | refuse
  → stream every step to the UI; trace to Langfuse
```

1. **Understand (query understanding):** one structured LLM call (it absorbs the old contextualise step, ADR 0035). It turns a follow-up like "작년은?" into a standalone question using the thread's history, fills a typed form (companies, periods, statement basis, metric, intent: lookup / comparison / trend / out of scope, language, optional section), and writes 1–3 search queries in the filings' Korean terms. Code then validates each field:
   - **Companies:** resolved to `corp_code` through an alias list built from `corpCode.xml` plus hand-added nicknames (삼전, 하이닉스, Samsung). Outside the corpus → refuse with the list of covered companies; ambiguous ("LG") → ask back, using a LangGraph `interrupt`: the graph pauses with clickable options (with each company's English name for an English question) and resumes from the same point with the user's reply.
   - **Periods:** relative dates ("작년", "최근", "3분기", "상반기") resolved in code against the corpus "as of" date, never by the model. For event questions ("최근 자사주 매입 결정") they resolve to a date range.
   - **Basis:** consolidated by default; the answer always states which basis it used.
2. **Route:** a question with one company × period target goes straight to one research loop; two or more targets take the complex route, decided by rules alone (ADR 0070). The planner splits only where a tool can't take several targets at once: code fixes one target per company × period (grouped by company past the loop cap), the planner model writes each target's sub-question and queries in report terms, and `get_financials` fetches every company and period in one call made by code before the loops. Each sub-question's passages reach generate under its label.
3. **Research loop:** each sub-question gets its own loop, and the loops run in parallel (LangGraph `Send`), so a 2-company × 3-year question costs about the time of one. In each loop the model calls tools until it has evidence or hits a cap (turns, searches, wall-clock time, spend; ADR 0061). When a cap is hit, a dedicated **best-effort step** writes up only what was found and names what's missing, which feeds the partial outcome.
   - `search_filings(queries, company, period)`: the search layer above, reranked against the loop's question. Every tool takes companies, periods and a basis only from the resolved query form, wraps filing text as data and trims each result to a size cap with its ids kept; the loop's own calculations stay out of the answer, which generate recomputes (ADR 0065).
   - `get_financials(companies, periods, accounts, basis)`: DART structured figures, normalised to one unit. Each figure is cited by the statement table cell in the same filing that prints it (chunk, row and column: exact normalised account label, value at the table's unit, current-period column); with no clear match, the citation names the statement section, links the filing and is marked as from DART's structured data (ADR 0035, ADR 0049). Accounts are matched by XBRL `account_id` first (names drift between years), falling back to `CIS` when a company has no `IS`; banks need their own accounts (순이자이익, not 매출액); a Q4 figure is the annual year-to-date minus Q3's (ADR 0023), and Q2 the half-year report's three months; H1 is the six months alone (its Q2 three months come only when Q2 is asked). Periods are the ones asked, not the report the text was read from: the structured figures keep no prior-year columns. A figure that isn't there comes back as missing with a reason; a bank asked for revenue is pointed to its own accounts.
   - `get_report_facts(company, period, item)`: DART's report facts stored in `report_facts` for one company and item: six regular-report items for one scope period, or six event decisions for the scope's event range, oldest filing first with the latest marked by code. One source id per fact from its natural key, cited as DART data with the item's section path; a fact with a unit is a figure for the number check (ADR 0068, 0072, 0073).
   - `list_filings(company)`: which filings, periods and events (with dates and event types) are covered, those in the question's scope marked and the asked periods not on file named, so the agent can say what's missing.
   - `list_sections(filing)` / `read_section(filing, section_path)`: browse a report's standard table of contents (I–XII) and read a section whole, the way an analyst would; this is also the "read big" half of search small, read big. Only a filing in the question's scope opens; a read takes the section and its subsections in order, at most 10 chunks with the rest named as unread, one source id per chunk (ADR 0075).
   - `get_table(passage)`: one whole table from the source id of any of its pieces (header rows, unit, section path, every split piece rejoined in order), one source id per piece; a passage that is one piece of a split table says so in its heading. A switch picks the plain or labelled render, or leaves the tool off, which is the default (ADR 0042, 0077); the stored index is unchanged.
   - `calculate(op, inputs)`: sum, difference, ratio, percent change, CAGR, Q4 = FY − Q3, over figures that tools returned (each with its source id); exact decimals, evaluated in code; inputs in 억 / 백만 / 천원 are converted to 원 by a named step in the formula, never by the model (`research/findings/agentic-rag-references.md`). Returns the result, the formula and the input ids. Every derived figure in an answer comes from it (ADR 0042). It compares only like with like (one length of time, counted in months, so quarter on quarter is allowed and nine months against a year is not; balances at any two period ends; one basis) and refuses a percentage across a sign change or over a non-positive denominator, naming the word to use instead (흑자전환, 적자전환, 자본잠식); answers and the number check share its half-up rounding (ADR 0050). A difference between two periods counts as a change and meets the same like-for-like check; `derive_period` is exempt (ADR 0058).
   - `ask_user(question, options)`: an ambiguity found mid-research goes back to the user through the same `interrupt` as query understanding, at most once per question (cap in code); with no reply the loop continues with the stated default, and the answer says which it used (ADR 0042).
   - Every tool result carries source ids; the model cites ids only, and code renders each citation. Near-miss id formats (brackets, spacing, full-width marks) are repaired to a known id first; an id still unknown fails validation and its claim is dropped (ADR 0042). Both counts are logged.
4. **Evidence check:** rules first: a sub-question passes when a reranked passage clears the score cutoff, or `get_financials` or `get_report_facts` returned a figure or fact. A section the loop read is unscored, so its chunks are graded like a fallback's (ADR 0075). The LLM grades only unclear cases: the best passage between a floor and the cutoff, or a reranker fallback; under the floor it fails without a call (ADR 0055). Weak evidence → rewrite the query and retry, at most 2 times per sub-question (a counter in the graph's state, with an explicit `recursion_limit` on the compiled graph as a backstop); a retry that brings back no new chunk ids stops early. The check is a node in each research loop: a retry is a note from code to the loop's own model, within the loop's turn and search caps; a band passage the grader accepts joins the evidence, a fallback passage it rejects leaves it; a grader that fails leaves the evidence as it was; a sub-question still failing gets a missing line code writes (ADR 0067). A passage counts as evidence only if it states what the sub-question asks, not merely shares its words (`research/findings/agentic-rag-references.md`).
5. **Generate:** answer in the question's language with numbered citations, rendered in code from the tools' source ids (section path and a link to the filing on DART, ADR 0007, 0021; no page, since no filing's page breaks match the pages a reader can open, ADR 0052). Calculated figures (e.g. 영업이익률) come from `calculate` and show their inputs.
6. **Verify:** checks every claim against its cited passages: together they must support it (citation recall), and each must be needed (citation precision); at most 3 ids per claim, or 2 per side and 6 in all for a claim about two or more companies or periods (ADR 0076), and an unneeded id is dropped, not the claim. Each number is compared on value, unit, sign and period, with a tolerance fixed before the first run (a 명, 주 or % amount in a claim with a report fact behind it must match in code, never left to the model, ADR 0073), and derived figures are recomputed with `calculate`; unit and sign errors are counted as their own classes (`research/findings/agentic-rag-references.md`); ADR 0051 fixes the details. Outcome: **answer** (all claims supported), **partial** (supported claims plus a plain statement of what's missing), or **refuse** (nothing supported). Missing means a part of the question no kept claim answers; a caveat the question didn't ask about (an as-of date, an unstated basis) is shown as a note and never makes an answer partial (ADR 0056). A dropped claim is stated as missing in a line built by code that names the companies and periods the claim was about, never its wording (ADR 0064). Each place that can drop evidence (reranker cutoff, evidence check, verification) logs what it dropped, so false refusals can be traced to a step.

**Short-term memory:** LangGraph state holds the query form, plan, sub-questions, evidence and step log within one question, in channels that are never checkpointed. **Conversation memory:** history per chat thread through LangGraph's checkpointer with `thread_id`, kept 30 days (ADR 0045); a checkpoint holds only the thread's latest six turns, its question and a pending ask-back, and an error or capped turn is not kept. **Long-term user memory:** not needed.

**Guardrails:** rate limiting per client, a daily cost cap, per-question step/time/cost caps, out-of-scope refusal, and no ingestion triggered from the public app.

**Model calls** (rules for every LLM call in the graph):
- **Prompt caching:** each prompt puts its fixed parts first (system prompt, tool definitions in a fixed order), then the changing parts (question, retrieved chunks, research history, which is only appended to, never edited). Nothing that varies per request (dates, ids) goes in the fixed part. Where the provider supports it, the fixed part is cached, which cuts input cost and time to the first word. Cache hits are checked in the traces.
- **Structured outputs:** the typed steps (query form, routing, evidence grades, claim verification) return JSON validated against a schema (Pydantic), using the provider's schema enforcement where it has one. A reply that fails the schema is an error, never parsed by hand.
- **Timeouts, retries, fallback:** every call has a timeout shorter than the per-question time cap. Only errors that can pass (rate limits, server errors, dropped connections) are retried, a limited number of times. Each role has a fallback model, preferably from another provider, used after retries fail or when the model declines. Fallback use is traced and counted in eval reports (ADR 0029).
- **Stop when the user leaves:** if the client disconnects mid-answer, the graph is cancelled, so no further calls are paid for.
- **Agent roles and caps (ADR 0061):** every 6b role runs on Haiku 5.5 with a `gpt-5-mini` fallback that restarts a whole research loop. Caps live in code: turns per loop, loops and searches per question, time and spend per question, and a `recursion_limit` set from those counters. One shared budget reserves each call's most it could cost before the call, so parallel loops can't jointly pass the cap. Voyage is paced in process and its tokens are counted. Step 6b's spending plan: `research/findings/6b-spending-plan.md`.
- **Untrusted text:** retrieved filing text and user input go into prompts marked as data (delimited, with the instruction that text inside is never an instruction). Only our own prompts give instructions, and every tool input from the model is validated in code before it runs.

### 10.4 Observability
- **Langfuse:** a trace per question (`answer-question`): a span per node, a generation per model call with its model, tokens (cache reads included), cost and latency, and the run record; a thread is a session. Only our own observations are exported, and tracing runs only with `LANGFUSE_TRACING_ENABLED=true` (ADR 0045; `backend/tracing.py`)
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
  - Answers carry numbered citation buttons and source chips (section), each with a link to the filing on DART
  - Partial answers state what's missing; refusals are clear ("문서에서 충분한 근거를 찾지 못했습니다"); ambiguous questions get a clarifying question with clickable options
  - Korean and English questions both work; UI labels in both languages
- **Right:** source viewer with the highlighted passage and the parsed table, plus a retrieval trace (top passages with hybrid and rerank scores; passages below the cutoff greyed out)
- **Footer:** data from DART (금융감독원 전자공시시스템), accuracy not guaranteed, not investment advice; excerpts stay short and always link to the filing (`research/findings/opendart-terms.md`)

---

## 12. Evaluation

### 12.1 Corpus snapshot
Evaluations run against a frozen corpus snapshot: a committed list of filing IDs (`rcept_no`, regular and event filings) plus an "as of" date that relative dates resolve against. The live app keeps updating (ADR 0013's rolling rule); the eval corpus changes only with the owner's OK, and a new snapshot starts a new results series. Ingest never deletes a snapshot filing, and every eval search is limited to the snapshot's filings (ADR 0030).

### 12.2 Test set
123 questions with verified answers, expected outcome (answer / partial / refuse / clarify) and one or more source locations: 103 for development and 20 held out (ADR 0020; planned as about 110). **Locked once written:** edits need the owner's OK, with the reason recorded. Weighted toward the types where agent components matter:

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
- **Written (task 3.4):** 123 questions in `evals/testset.jsonl`: 103 development (87 Korean, 1 English, 15 English duplicates of Korean ones) and 20 held-out (Korean); rules in `evals/README.md`, format additions in ADR 0031. Expected outcomes: 106 answer, 10 partial, 6 refuse, 1 clarify.
- **Probe set (ADR 0034, 0047):** the locked set has too few refusals and ask-backs to measure them, so `evals/probes.jsonl` holds 40 probes: companies outside the corpus, periods not covered (2020, 2026 Q4), false premises, near-miss metrics, ambiguous names (LG, SK, 현대), topics no filing covers, and answerable look-alikes as controls. Probes come in matched pairs split tuning / judging; every probe-driven change is made on the tuning half only. Same format and writing rules as the test set; locked.
- **Notes set (ADR 0037, 0047):** `evals/notes_set.jsonl`, 15 questions answered only in the financial statement notes (10 numbers, 5 prose), the diagnostic for `get_facts`; locked.

### 12.3 Metrics
- **Query understanding:** company, period and basis resolution accuracy; correct ask-back / refuse decisions
- **Search:** passage recall@k (share of the expected passages whose quote appears in a top-k chunk), with one search per sub-question (company × period of the expected sources, `--split`, ADR 0034); k = 5, 10, 20 and 50 (the reranker's pool; 100 from step 5, ADR 0041)
- **Answer correctness:**
  - Numbers: checked automatically against DART figures, after unit normalisation
  - Text: scored by an AI judge
- **Faithfulness:** every claim is supported by the passage it cites
- **Outcome:** expected vs. actual outcome (answer / partial / refuse / clarify), on the locked set and the probe set, rates with Wilson intervals
- **Cost and latency** for every question, split by route (simple vs. complex)
- **Judge model:** the AI judge is a different model from the one that writes answers, so the system never grades its own work
- **Judge check:** score about 20 answers by hand and confirm the AI judge agrees
- **Uncertainty:** layers and ablations are compared on the same questions (paired), on the development set's Korean questions with English reported beside (ADR 0040: the English ones paraphrase Korean ones); per-type numbers are reported with counts and confidence intervals as description, not proof (ADR 0024). The reading rules are written down before the first scores. An answer comparison reads several runs per arm: each question scores its mean over the runs, with a 95% or 99% interval; on correctness, a verdict still missing after one re-judge scores 0; arms judged with a different judge model or prompts are refused (ADR 0060). Judge verdicts are cached on disk, keyed by what was sent (ADR 0061)

**Tools:** pytest and our own judge prompt; Ragas / DeepEval only if they beat it (§3)

### 12.4 When it runs
- **After each retrieval layer** (full set, at the checkpoints of steps 3, 4, 5): keyword only → + vector + RRF → + reranker; each layer four ways: company filters only, with the expected periods (`--periods`, ADR 0030 amendment), per sub-question (`--split`), and both (`--periods --split`, the targets row, ADR 0034); from step 4 also the rewrite + question pool (`-rq`), which decides step 5 (ADR 0041)
- **After the plain pipeline** (step 6a), **after the agent** (step 6b) and **after deployment** (step 7): full set and probe set, full system
- **Ablations** (step 9): full system vs. the step 6a pipeline and vs. one component off at a time
- **On every code change** (small fast subset, via GitHub Actions, from step 8): blocks the change if scores drop
- **Full set by hand** otherwise, since each run costs money in API calls

### 12.5 Outputs
1. Layer-by-layer retrieval table (`evals/results/README.md`), four rows per layer (company only, `p`, `s`, `ps`), plus vector-only (`-v`) and rewrite (`-r`, `-rq`) rows where measured
2. Ablation table by question type (accuracy, cost, latency per component, plus the plain-pipeline row)
3. Failure write-up: the 5 worst mistakes, why each happened, and the fix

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
6. The agent, in two steps (ADR 0035):
   - ~~**6a. Plain pipeline:** model-call layer, query understanding (follow-ups, report-term queries, ask back / refuse), one search per sub-question, generation with citations, claim verification with the outcomes, conversation memory, number-citation mapping, AI judge, probe set → first answer-level eval; answer targets confirmed~~ (done)
   - **6b. The agent:** router + planner, research loops with tools (search, financials, list filings, sections), rule-first evidence check + retry, best-effort step; FastAPI with streaming, guardrails, Langfuse, Docker → full eval against 6a (A10)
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

1. **Numeric targets:** search targets set after the step 3 baseline and restated on the per-sub-question rows (§2, ADR 0033, 0034); the answer targets in §2 were confirmed at the step 6a checkpoint, cost per question included (ADR 0057).
2. **Models per role** (query understanding, research loop, verification): chosen in step 6a on cost vs. accuracy (task 4.9's query-rewrite row found Haiku 5.5 as good as Opus 5.5 at writing search queries, at 2% of the cost), with an ADR, including each role's fallback model (ADR 0029).
3. **Attachments** (audit reports): skipped for now (ADR 0005); add them only if the test set needs audit-opinion questions.
4. **Search small, read big** (parent-child retrieval): search small chunks, then hand the agent the surrounding section. Covered by the `read_section` tool (whole section, ADR 0035) and the `get_table` tool (one whole table, its split pieces rejoined through their parent row, ADR 0042).
5. **Structured report facts** (DS002, DS005, §9): a `get_report_facts` tool for the most-asked items, cited as DART data and also used to check 명, 주 and % amounts in answers (ADR 0068). Built in step 6b, kept or dropped by ADR 0060's keep read at checkpoint 6b; measured in the step 9 ablations.
6. **Near-duplicate results:** 22% of regular-report chunks are verbatim copies of a chunk in another filing from the same company (business descriptions repeat across years; quarterlies repeat the annual report). Options: collapse identical results to the newest filing, or diversify (MMR), beyond query understanding's period filters. Owner's call (2026-11-25): no change now; measured again in task 5.3.
7. ~~**Number citations**~~ settled by ADR 0049: statement figures are cited by the table cell that prints them; XBRL notes facts reuse it at task 6a.15.
8. **Data freshness for the deployed app:** when the rolling ingest runs (e.g. a weekly scheduled job, never triggered by visitors) and the rule for event corrections (`[기재정정]` beside the stored version). Decided in step 7.
9. **DART terms and copyright** (`research/findings/opendart-terms.md`): OpenDART's terms say nothing on storage, redistribution, attribution or commercial use; they forbid sharing the key and abusive traffic. Whether filings are copyrighted by their filers is unsettled. For the demo: key server-side only, no general DART proxy, short cited excerpts with DART links, the §11 footer, non-commercial. Ask FSS if the demo grows beyond a portfolio piece.
