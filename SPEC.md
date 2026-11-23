# Spec: Ask DART

> Question answering over Korean company filings (DART 사업보고서 plus the current year's 분기·반기보고서), where every answer cites its source page and the system refuses when the filings don't support an answer.

The source of truth for what we build, how we check it, and in what order. Sections 1–8 are the working contract (agent-skills format); sections 9–14 are the architecture and evaluation design. Decisions behind it are in `docs/DECISIONS.md`.

---

## 1. Objective

### What and why
- **Portfolio goal:** prove I can build production-style RAG *and* agentic RAG, and that I know when the agent is worth its cost.
- **Proof points:** a live demo, a measured v1 vs. v2 comparison, layer-by-layer scores, and a failure analysis.
- **Differentiators:** Korean financial filings (messy tables, Korean search), a dedicated numbers tool, built-in evaluation with automatic checks, and a Fast/Agent toggle.

### Who it's for
- **Primary audience (the portfolio):** hiring managers and engineers reviewing the repo, demo and write-up.
- **Users the tool is shaped for:**
  - **Strongest fit:** deal advisory and valuation teams, brokerage equity research, credit analysts (banks, rating agencies), and VC/PE/asset managers.
  - **Good fit:** corporate strategy and IR teams (competitor benchmarking), plus compliance, legal and audit teams.
  - **Weaker fit:** retail investors (crowded market, low willingness to pay).
- **The general pattern** ("answer from official documents, cite everything, refuse when unsure") transfers to legal, insurance, pharma regulatory and public procurement documents.

### User stories
- As an analyst, I ask a Korean question about a company's filing and get an answer with numbered citations (section path + page) I can click to see the passage.
- As an analyst, I ask something the filings can't answer and get a clear refusal ("문서에서 충분한 근거를 찾지 못했습니다") instead of a guess.
- As an analyst, I ask a follow-up ("작년은?") and it is understood in the context of my previous question.
- As an analyst, I compare two companies or several years, and Agent mode splits the question per filing and answers it correctly.
- As a reviewer, I flip the Fast/Agent toggle on the same question and see the difference in answer, trace, time and cost.

---

## 2. Success criteria

The project is done when all of these hold (checked at the step 9 checkpoint):

1. **Citations:** every non-refusal answer in the full eval run cites at least one passage (section path + page in DART XML), and the cited passage exists in the stored chunks.
2. **Refusals:** the test set's unanswerable questions are scored for refusal rate, and answerable ones for false-refusal rate, for both v1 and v2.
3. **Layer-by-layer table:** recall@5 and answer scores recorded in `evals/results/` after each layer (BM25 → + vector + RRF → + reranker → v1 → v2), on the same locked test set.
4. **v1 vs. v2:** a comparison by question type (accuracy, extra cost, extra latency), with v2's result on comparison questions as the headline metric, whether or not v2 wins.
5. **Number answers** are checked automatically against DART structured financials.
6. **Judge check:** about 20 answers scored by hand, with agreement against the AI judge reported.
7. **CI:** every push runs the tests and lint; from step 7, a small eval subset blocks a change whose scores drop.
8. **Deployed:** a public demo with the three-column UI and the Fast/Agent toggle, with Langfuse traces for every query.
9. **Write-up:** the 5 worst failures, why each happened, and the fix.

Numeric targets (e.g. a minimum recall@5) are set after the step 3 baseline exists, not guessed now (see Open questions).

---

## 3. Tech stack

| Layer | Choice | Status |
|---|---|---|
| Language / tooling | Python 3.13, uv (ADR 0001, 0002) | in use |
| DART client | httpx, python-dotenv, lxml (ADR 0004) | in use |
| Data | DART OpenAPI (report XML + structured financials) | in use |
| Parsing | XML → markdown, tables kept (Upstage Document Parse as PDF fallback only) | in use |
| Embeddings | Solar or BGE-M3 (multilingual) | step 4 |
| Database / search | Supabase: metadata filters → pgvector + BM25, merged with RRF (written by us, not LangChain) | steps 2–4 |
| Conversation memory | LangGraph checkpointer (`thread_id`) or a Supabase table | step 6 |
| Reranking | Multilingual cross-encoder (BGE-reranker-v2-m3 or Cohere multilingual) | step 5 |
| Agent orchestration | LangGraph explicit `StateGraph` (v2 only, ADR 0009) | step 8 |
| LLM | Claude / GPT / Solar | step 6 |
| Backend | FastAPI with rate limiting and a `/metrics` endpoint, in Docker | step 6 |
| Frontend | Next.js + TypeScript + Astryx (ADR 0008) | step 6 |
| Evaluation | Ragas / DeepEval, pytest, GitHub Actions | steps 3, 7 |
| Observability | Langfuse | step 6 |
| Optional | Caching (Supabase table or Redis) | step 10 |

Exact versions live in `pyproject.toml` / `uv.lock` (and later `frontend/package.json`). Each new dependency needs the owner's OK and, if it's a meaningful choice, an ADR.

---

## 4. Commands

Working today:

```
Install / sync:   uv sync
Add a dependency: uv add <pkg>          # with the owner's OK
Step 1 script:    uv run python -m backend.ingest.step1_fetch_one [stock_code]   # default 005930
```

Planned (become real when their task lands; the scaffold task and `/constraints` confirm the tools):

```
Tests:        uv run pytest
Lint/format:  uv run ruff check . && uv run ruff format --check .
Ingest:       uv run python -m backend.ingest <stock_code> [...]       # step 2
Evals:        uv run python -m evals.run [--subset fast]                # step 3
Local DB:     supabase start                                            # step 2
API:          uv run fastapi dev backend/api/main.py                    # step 6
Frontend:     cd frontend && npm run dev                                # step 6
Astryx:       cd frontend && npm run astryx -- <search|component|doctor>  # step 6
```

---

## 5. Project structure

```
backend/            Python package (ADR 0003)
  ingest/           DART client, XML → markdown, chunker, loaders
  search/           BM25, vector, RRF, reranker
  memory/           chat history + follow-up rewriting
  agent/            v2 LangGraph graph (step 8)
  api/              FastAPI app (step 6)
tests/              pytest unit/integration tests; tests/fixtures/ holds small XML samples
evals/              test set, scoring scripts; evals/results/ score snapshots
supabase/migrations/  all schema changes
frontend/           Next.js + Astryx (step 6)
data/raw/           cached DART downloads (git-ignored, never re-downloaded)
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

- Type hints on every function; `from __future__ import annotations`; dataclasses for records.
- Module docstring says what the module does and how to run it; comments explain *why* (DART quirks), not *what*.
- Errors carry plain-language messages (see `DartError` and `STATUS_MESSAGES`).
- Paths come from `REPO_ROOT`; secrets only from `.env` via `python-dotenv`.
- Small modules with one job; no LangChain loaders or vector-store abstractions in the retrieval layer.
- Formatting and lint rules are whatever `ruff` enforces once `/constraints` sets it up.

---

## 7. Testing strategy

- **Unit tests (pytest, `tests/`):** parsing, chunking, metadata, RRF, refusal cutoff, follow-up rewriting, graph retry caps. Pure functions tested without network or DB.
- **Fixtures:** small, hand-trimmed DART XML samples in `tests/fixtures/` (public data), so tests run in CI where `data/raw/` doesn't exist. Tests never call the live DART API.
- **Integration tests:** search against the local Supabase stack (`supabase start`), marked so CI can run or skip them explicitly.
- **Evals (`evals/`):** the locked ~80-question test set (section 12). Full run at the checkpoints of steps 3, 4, 5, 6, 8 and 9, scores saved to `evals/results/`; a small fast subset in CI from step 7.
- **Frontend (step 6):** component checks plus accessibility checks (`accessibility-engineering`), and `npm run astryx -- doctor`.
- **Coverage and other thresholds:** set in `CONSTRAINTS.md` by `/constraints`; never lowered to make a change pass.

---

## 8. Boundaries

- **Always:**
  - Read `.ade/state.md` and this spec before a build step; follow the build order.
  - Run tests and lint before each commit; one commit per task, including its tests and the ticked task in `tasks/todo.md`.
  - Cache DART downloads in `data/raw/`; look companies up by stock code.
  - Cite section path + page; refuse when there's no supporting passage.
  - Test with Korean questions; choose multilingual models.
  - Enforce agent retry/loop caps in code.
  - Schema changes through `supabase/migrations/`, developed locally first, with RLS on client-exposed tables.
  - Write an ADR + `docs/DECISIONS.md` line for each meaningful choice.
- **Ask the owner first:**
  - New dependencies, schema changes, swapping a planned tool.
  - Applying a migration to the remote Supabase project.
  - Any edit to the eval test set (reason recorded).
  - Loosening a `CONSTRAINTS.md` threshold (needs an Exceptions row).
  - Moving past a checkpoint; commits and pushes; deployment.
- **Never:**
  - Commit, print or hardcode secrets; put the service role key in client code.
  - Replace XML parsing, hybrid search or RRF with LangChain abstractions; use Deep Agents or `create_agent` for v2.
  - Change the test set to improve scores; skip or delete tests to get to green.
  - Re-download cached filings or burn the 20,000-calls/day limit.
  - Put personal details in the repo.

---

## 9. Data source: DART OpenAPI

| Item | Finding |
|---|---|
| Access | Free API key, issued right after sign-up at opendart.fss.or.kr |
| Limit | 20,000 calls per key per day (resets 00:00 KST); enough for this project |
| Company lookup | Uses DART's 8-digit `corp_code`, not stock codes. Download `corpCode.xml` (ZIP) once to map names and stock codes to it. **Match by stock code, not by name:** unlisted companies can share a listed company's name and get matched by mistake |
| Dates | Tag **fiscal year**, **period** (Q1, H1, Q3, FY) and **filing date** as separate metadata; they don't always line up |
| Report types | Ten disclosure types (`pblntf_ty` A–J). We use type A, regular reports: 사업보고서 (annual), 반기보고서 (half-year), 분기보고서 (quarterly). Corpus = 3 latest annual reports + quarterly/half-year reports filed after the latest annual (ADR 0013). Event, offering, shareholding and exchange filings (B–J) are out of scope |
| Full report text | The original-document endpoint returns a **ZIP of XML files** (not PDF), so sections and tables are already structured |
| ZIP contents | Can contain several files (main report plus attachments such as the audit report); pick the main report automatically |
| Structured financials | Clean numeric financial statement data, used for the numbers tool and for automatic test answer keys |

Build step 1 confirmed these and found more quirks (annual-report filter ignored, stray `&`, `<PGBRK>` pages): see ADR 0005, ADR 0006, ADR 0007 and `research/findings/dart-api.md`.

---

## 10. Architecture

### 10.1 Ingestion (offline, once per filing)
1. **DART OpenAPI:** fetch the report ZIP and the financial data
2. **Parse:** XML → markdown with tables kept intact (Upstage Document Parse only as a fallback for PDFs)
3. **Chunker:** section-aware and table-aware, plus:
   - **Metadata tags** on every chunk: company (`corp_code`), fiscal year, period (Q1/H1/Q3/FY), filing date, report type, section, page
   - **Contextual header** added to each chunk before embedding, e.g. `[Company A · FY2024 사업보고서 · II. 사업의 내용 › 매출 현황]` or `[Company A · 2026 3분기보고서 · ...]`, so an isolated sentence like "매출액이 전년 대비 12% 증가" still carries its company and year
4. **Embeddings:** Solar or BGE-M3
5. **Store:** Supabase with pgvector (vector search), BM25 (keyword search), metadata, and DART financial data

### 10.2 Search layer (shared by v1 and v2)
- **Metadata filter first:** narrow to the right company, year, or section *before* ranking, so a similar-sounding passage about another company or year can't win. Comparison questions depend on this most.
- **Hybrid search:** vector search finds passages with the same meaning; keyword search finds exact terms (e.g. 매출액, 환율)
- **RRF (Reciprocal Rank Fusion):** merges the two ranked lists by rank position, so their different score scales don't matter. Standard and needs no tuning. Built in from the start.
- **Reranker:** narrows the top 20 down to the top 5, with a score cutoff. Use a **multilingual reranker** (e.g. BGE-reranker-v2-m3 or Cohere's multilingual model). English-only rerankers give Korean text compressed scores in a narrow range, which breaks the refusal cutoff. Worth testing both and reporting the difference.

### 10.3 Memory
- **Conversation memory (shared by both modes):** FastAPI keeps each chat's history. Before searching, a follow-up like "what about last year?" is rewritten into a standalone question such as "What was Company A's revenue in FY2023?", so search and filters get the full context. History is stored per chat thread (e.g. a LangGraph checkpointer with a `thread_id`, or a Supabase table).
- **Short-term memory (v2):** LangGraph state holds the plan, sub-questions and retrieved evidence within one question.
- **Long-term user memory:** not needed for this project.

### 10.4 Query modes: one app, two modes

**v1, Fast (linear baseline)**
`Next.js UI → FastAPI (+ chat memory) → metadata filter → hybrid search + RRF → reranker → LLM answer with page citations, or a refusal when scores fall below the cutoff`

**v2, Agent (agentic RAG on LangGraph)**
Takes over everything after FastAPI:
1. **Router:** classifies the question as a simple lookup, a comparison, or out of scope (out of scope → refuse)
2. **Decompose:** splits a comparison into one sub-question per filing (simple lookups skip this step)
3. **Tools:**
   - Text retrieval tool: the v1 search layer, with metadata filters set per sub-question (company and year)
   - Numbers tool: DART structured financial data
4. **Grade passages:** if they're weak, rewrite the query and retry (at most 2 loops; the cap is enforced in code, not left to the model)
5. **Generate:** answer with page citations
6. **Citation check:** any unsupported claim → regenerate or refuse

**Why keep both:**
- **Controlled experiment:** same data and search, so any score difference comes from the agent loop alone
- **v1 becomes the fast lane:** in the final product, the router can send simple lookups down the cheap path
- **Build story:** build v1 → find where it fails (comparisons) → build v2 → prove the improvement with numbers
- **Trade-off:** agentic loops typically cost about 2–4x more in tokens and latency

### 10.5 Observability
- **Langfuse:** traces, cost and latency for every query
- **Ingestion jobs and the deployed app** log progress and errors (`observability-and-instrumentation`)

### 10.6 Deliberately out of scope
- **Per-user access control:** DART filings are public, so result-level permissions aren't needed. (Required if this pattern is applied to private company documents.)

### 10.7 Optional, later
- **Caching:** returns saved answers to repeated questions. It improves speed and cost, not accuracy. Add it last, possibly as a Supabase table rather than a separate Redis service. Watch for stale answers when filings are corrected.

---

## 11. Front end

Three-column web app:
- **Left:** indexed filings with checkboxes, an "Add filing" button, and an eval score card (recall@5, faithfulness)
- **Center:** chat
  - Answers carry numbered citation buttons and source chips (page and section)
  - Each answer shows an agent trace line (e.g. "routed as lookup · 1 search · citations verified"), plus time and cost
  - Unanswerable questions get a clear refusal ("문서에서 충분한 근거를 찾지 못했습니다")
  - The top bar has the **Fast / Agent toggle**, so reviewers can ask the same question both ways
- **Right:** source viewer with the highlighted passage and the parsed table, plus a retrieval trace (top 5 passages with hybrid and rerank scores; passages below the cutoff greyed out)

---

## 12. Evaluation

### 12.1 Test set
About 80 questions with verified answers and their source locations. **Locked once written:** edits need the owner's OK, with the reason recorded.

| Type | Example | Tests |
|---|---|---|
| Text lookup | "What currency risks does Company A list?" | Basic search |
| Number lookup | "Company A's revenue last year?" | Reading tables |
| Comparison | "Whose operating margin is higher, A or B?" | Multi-step reasoning (where v2 should win) |
| Multi-year | "How did A's R&D spending change over 3 years?" | Pulling from several filings |
| Recent quarter | "A's Q3 2026 year-to-date revenue vs. the same period last year?" | Quarterly reports, period metadata, three-month vs. year-to-date figures |
| Unanswerable | "What will A's stock price be next year?" | Refusing instead of guessing |
| Follow-up | "And what about last year?" (after a revenue question) | Conversation memory and follow-up rewriting |

- AI may draft questions, but **every answer is checked by hand**
- Answers to number questions come automatically from DART's structured financial data

### 12.2 Metrics
- **Search:** recall@5 (did the correct passage reach the top 5?)
- **Answer correctness:**
  - Numbers: checked automatically against DART figures
  - Text: scored by an AI judge
- **Faithfulness:** every claim is supported by the passage it cites
- **Behavior:** refuses unanswerable questions and doesn't refuse answerable ones
- **Cost and latency** for every question
- **Judge check:** score about 20 answers by hand and confirm the AI judge agrees

**Tools:** Ragas / DeepEval, pytest

### 12.3 When it runs
- **After each new layer** (full set, at the checkpoints of steps 3, 4, 5, 6 and 8): keyword only → + vector + RRF → + reranker → v1 → v2
- **On every code change** (small fast subset, via GitHub Actions, from step 7): blocks the change if scores drop
- **Full set by hand** occasionally, since each run costs money in API calls

### 12.4 Outputs
1. Layer-by-layer improvement table
2. v1 vs. v2 comparison by question type (accuracy and extra cost)
3. Failure write-up: the 5 worst mistakes, why each happened, and the fix

*Later:* once Projects 2 and 3 need the same harness, extract it into its own repo (Project 4: cross-project and cross-model evals, Korean vs. English).

---

## 13. Build order

Each step runs on its own branch (`stepN/<name>`) and ends at a checkpoint with `/review` and the owner's approval before merging to `main`.

1. ~~Get a DART API key and run the test script on one filing~~ (done)
2. Ingestion: company ID mapping → report ZIP/XML → markdown → chunks with metadata tags and contextual headers
3. Keyword search (BM25), then a first test set and baseline scores
4. Vector search + RRF → re-score
5. Reranker → re-score
6. v1 answer generation with citations and refusals; conversation memory with follow-up rewriting; Next.js UI; deployment
7. Automatic checks in GitHub Actions (eval gate)
8. v2 LangGraph agent + numbers tool + Fast/Agent toggle
9. Full v1 vs. v2 evaluation; failure write-up
10. Optional: caching

**Learning reference:** the course jamwithai/production-agentic-rag-course (MIT) follows a similar path (BM25 → hybrid + RRF → RAG → Langfuse/caching → LangGraph). Use it as a textbook, not as code to copy.

---

## 14. Portfolio deliverables

- **Portfolio card:** project name, one-line description, stack and framework badges, headline metric (e.g. v2 vs. v1 accuracy on comparison questions), links to demo, repo and write-up
- **README:** what it does, how to run it, results
- **`docs/DECISIONS.md`:** why each tool was chosen
- **60-second demo video:** shows the Fast/Agent toggle and one failure and its fix
- **Live deployment**

Sketches so far: [front-end sketch](https://claude.ai/artifact/3MqfvCsuSRvxw3DabRbX5H), [architecture whiteboard](https://claude.ai/artifact/MoBTWX3W1BchVDAp2cNZkU).

---

## 15. Open questions

Resolved:
- ~~Which companies and years go in the corpus?~~ 10 large KOSPI companies, FY2023–FY2025 사업보고서 (ADR 0012), plus the 분기·반기보고서 filed after the latest annual report (ADR 0013).
- ~~Test and lint tools?~~ pytest + ruff as dev dependencies, added in the scaffold task (the owner, 2026-11-23).

Still open:

3. **Numeric targets** (e.g. minimum recall@5, maximum false-refusal rate): set after the step 3 baseline.
4. **Attachments** (audit reports): skipped for now (ADR 0005); add them only if the test set needs audit-opinion questions.
