# Project 1 — Ask DART

> Question answering over Korean company filings (DART 사업보고서), where every answer cites its source page and the system refuses when the filings don't support an answer.

---

## 1. Why this project

- **Portfolio goal:** prove I can build production-style RAG *and* agentic RAG, and that I know when the agent is worth its cost.
- **Proof points:** a live demo, a measured v1 vs. v2 comparison, layer-by-layer scores, and a failure analysis.
- **Differentiators:** Korean financial filings (messy tables, Korean search), a dedicated numbers tool, built-in evaluation with automatic checks, and a Fast/Agent toggle.

### Who benefits from this kind of tool
- **Strongest fit:** deal advisory and valuation teams, brokerage equity research, credit analysts (banks, rating agencies), and VC/PE/asset managers.
- **Good fit:** corporate strategy and IR teams (competitor benchmarking), plus compliance, legal and audit teams.
- **Weaker fit:** retail investors (crowded market, low willingness to pay).
- **The general pattern** ("answer from official documents, cite everything, refuse when unsure") transfers to legal, insurance, pharma regulatory and public procurement documents.

---

## 2. Data source: DART OpenAPI (preliminary check done)

| Item | Finding |
|---|---|
| Access | Free API key, issued right after sign-up at opendart.fss.or.kr |
| Limit | 20,000 calls per key per day (resets 00:00 KST); enough for this project |
| Company lookup | Uses DART's 8-digit `corp_code`, not stock codes. Download `corpCode.xml` (ZIP) once to map names and stock codes to it. **Match by stock code, not by name:** unlisted companies can share a listed company's name and get matched by mistake |
| Dates | Tag **fiscal year** and **filing date** as separate metadata; they don't always line up |
| Full report text | The original-document endpoint returns a **ZIP of XML files** (not PDF), so sections and tables are already structured |
| ZIP contents | Can contain several files (main report plus attachments such as the audit report); pick the main report automatically |
| Structured financials | Clean numeric financial statement data, used for the numbers tool and for automatic test answer keys |

**Still to do:** get an API key and run a small test script that fetches one company's latest 사업보고서 and converts it into readable sections.

---

## 3. Architecture

### 3.1 Ingestion (offline, once per filing)
1. **DART OpenAPI:** fetch the report ZIP and the financial data
2. **Parse:** XML → markdown with tables kept intact (Upstage Document Parse only as a fallback for PDFs)
3. **Chunker:** section-aware and table-aware, plus:
   - **Metadata tags** on every chunk: company (`corp_code`), fiscal year, report type, section, page
   - **Contextual header** added to each chunk before embedding, e.g. `[Company A · FY2024 사업보고서 · II. 사업의 내용 › 매출 현황]`, so an isolated sentence like "매출액이 전년 대비 12% 증가" still carries its company and year
4. **Embeddings:** Solar or BGE-M3
5. **Store:** Supabase with pgvector (vector search), BM25 (keyword search), metadata, and DART financial data

### 3.2 Search layer (shared by v1 and v2)
- **Metadata filter first:** narrow to the right company, year, or section *before* ranking, so a similar-sounding passage about another company or year can't win. Comparison questions depend on this most.
- **Hybrid search:** vector search finds passages with the same meaning; keyword search finds exact terms (e.g. 매출액, 환율)
- **RRF (Reciprocal Rank Fusion):** merges the two ranked lists by rank position, so their different score scales don't matter. Standard and needs no tuning. Built in from the start.
- **Reranker:** narrows the top 20 down to the top 5, with a score cutoff. Use a **multilingual reranker** (e.g. BGE-reranker-v2-m3 or Cohere's multilingual model). English-only rerankers give Korean text compressed scores in a narrow range, which breaks the refusal cutoff. Worth testing both and reporting the difference.

### 3.3 Memory
- **Conversation memory (shared by both modes):** FastAPI keeps each chat's history. Before searching, a follow-up like "what about last year?" is rewritten into a standalone question such as "What was Company A's revenue in FY2023?", so search and filters get the full context. History is stored per chat thread (e.g. a LangGraph checkpointer with a `thread_id`, or a Supabase table).
- **Short-term memory (v2):** LangGraph state holds the plan, sub-questions and retrieved evidence within one question.
- **Long-term user memory:** not needed for this project.

### 3.4 Query modes: one app, two modes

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

### 3.5 Observability
- **Langfuse:** traces, cost and latency for every query

### 3.6 Deliberately out of scope
- **Per-user access control:** DART filings are public, so result-level permissions aren't needed. (Required if this pattern is applied to private company documents.)

### 3.7 Optional, later
- **Caching:** returns saved answers to repeated questions. It improves speed and cost, not accuracy. Add it last, possibly as a Supabase table rather than a separate Redis service. Watch for stale answers when filings are corrected.

---

## 4. Front end (sketch)

Three-column web app:
- **Left:** indexed filings with checkboxes, an "Add filing" button, and an eval score card (recall@5, faithfulness)
- **Center:** chat
  - Answers carry numbered citation buttons and source chips (page and section)
  - Each answer shows an agent trace line (e.g. "routed as lookup · 1 search · citations verified"), plus time and cost
  - Unanswerable questions get a clear refusal ("문서에서 충분한 근거를 찾지 못했습니다")
  - The top bar has the **Fast / Agent toggle**, so reviewers can ask the same question both ways
- **Right:** source viewer with the highlighted passage and the parsed table, plus a retrieval trace (top 5 passages with hybrid and rerank scores; passages below the cutoff greyed out)

---

## 5. Evaluation (built into this project)

### 5.1 Test set
About 80 questions with verified answers and their source locations:

| Type | Example | Tests |
|---|---|---|
| Text lookup | "What currency risks does Company A list?" | Basic search |
| Number lookup | "Company A's revenue last year?" | Reading tables |
| Comparison | "Whose operating margin is higher, A or B?" | Multi-step reasoning (where v2 should win) |
| Multi-year | "How did A's R&D spending change over 3 years?" | Pulling from several filings |
| Unanswerable | "What will A's stock price be next year?" | Refusing instead of guessing |
| Follow-up | "And what about last year?" (after a revenue question) | Conversation memory and follow-up rewriting |

- AI may draft questions, but **every answer is checked by hand**
- Answers to number questions come automatically from DART's structured financial data

### 5.2 Metrics
- **Search:** recall@5 (did the correct passage reach the top 5?)
- **Answer correctness:**
  - Numbers: checked automatically against DART figures
  - Text: scored by an AI judge
- **Faithfulness:** every claim is supported by the passage it cites
- **Behavior:** refuses unanswerable questions and doesn't refuse answerable ones
- **Cost and latency** for every question
- **Judge check:** score about 20 answers by hand and confirm the AI judge agrees

**Tools:** Ragas / DeepEval, pytest

### 5.3 When it runs
- **After each new layer** (full set): keyword only → + vector → + RRF → + reranker → v1 → v2
- **On every code change** (small fast subset, via GitHub Actions): blocks the change if scores drop
- **Full set by hand** occasionally, since each run costs money in API calls

### 5.4 Outputs
1. Layer-by-layer improvement table
2. v1 vs. v2 comparison by question type (accuracy and extra cost)
3. Failure write-up: the 5 worst mistakes, why each happened, and the fix

*Later:* once Projects 2 and 3 need the same harness, extract it into its own repo (Project 4: cross-project and cross-model evals, Korean vs. English).

---

## 6. Tech stack

| Layer | Choice |
|---|---|
| Data | DART OpenAPI (report XML + structured financials) |
| Parsing | XML → markdown (Upstage Document Parse as PDF fallback) |
| Embeddings | Solar or BGE-M3 |
| Database / search | Supabase: metadata filters → pgvector + BM25, merged with RRF |
| Conversation memory | LangGraph checkpointer (`thread_id`) or a Supabase table |
| Reranking | Multilingual cross-encoder (BGE-reranker-v2-m3 or Cohere multilingual) |
| Agent orchestration | LangGraph (v2) |
| LLM | Claude / GPT / Solar |
| Backend | FastAPI with rate limiting and a `/metrics` endpoint, in Docker |
| Frontend | Next.js |
| Evaluation | Ragas / DeepEval, pytest, GitHub Actions |
| Observability | Langfuse |
| Optional | Caching (Supabase table or Redis) |

---

## 7. Build order

1. Get a DART API key and run the test script on one filing
2. Ingestion: company ID mapping → report ZIP/XML → markdown → chunks with metadata tags and contextual headers
3. Keyword search (BM25), then a first test set and baseline scores
4. Vector search + RRF → re-score
5. Reranker → re-score
6. v1 answer generation with citations and refusals; conversation memory with follow-up rewriting; Next.js UI; deployment
7. Automatic checks in GitHub Actions
8. v2 LangGraph agent + numbers tool + Fast/Agent toggle
9. Full v1 vs. v2 evaluation; failure write-up
10. Optional: caching

**Learning reference:** the course jamwithai/production-agentic-rag-course (MIT) follows a similar path (BM25 → hybrid + RRF → RAG → Langfuse/caching → LangGraph). Use it as a textbook, not as code to copy.

---

## 8. Portfolio deliverables

- **Portfolio card:** project name, one-line description, stack and framework badges, headline metric (e.g. v2 vs. v1 accuracy on comparison questions), links to demo, repo and write-up
- **README:** what it does, how to run it, results
- **`DECISIONS.md`:** why each tool was chosen
- **60-second demo video:** shows the Fast/Agent toggle and one failure and its fix
- **Live deployment**

---

## 9. Artifacts so far

- Front-end sketch: https://claude.ai/artifact/3MqfvCsuSRvxw3DabRbX5H
- Architecture whiteboard: https://claude.ai/artifact/MoBTWX3W1BchVDAp2cNZkU
