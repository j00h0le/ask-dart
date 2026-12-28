# Ask DART

Ask a question about a Korean listed company, in Korean or English, and get an answer drawn from its official filings, with every claim linked to the passage it came from. Ask DART covers 30 companies: their DART 사업보고서 (annual reports), the current year's 분기·반기보고서 (quarterly and half-year reports) and 주요사항보고서 (major-event reports).

**Try it: [askdart.jooholee.dev](https://askdart.jooholee.dev).** After a quiet spell the first visit takes about 20 seconds to wake it.

> 삼성전자와 SK하이닉스의 2025년 영업이익을 비교해줘
> *Compare Samsung Electronics' and SK hynix's 2025 operating profit.*

Two ways of answering are built on one foundation and compared, with no winner declared:

- **v1, a fixed pipeline:** the same four steps every time, at about a twentieth of v2's cost.
- **v2, an agent:** a model that plans its own research with five tools, and also writes reports. It got more answers right on every question set.

Both cite their sources, say what they couldn't find, and refuse when the filings don't support an answer. Both are measured on a locked test set written before the system was built.

![v2 answering why Kakao lost over ₩1 trillion in 2023 and how it returned to profit in 2025: every claim cited, the retrieval trace and one cited source table open on the right](docs/images/ask-dart-v2-answer.jpg)

A personal portfolio project. Data comes from DART (금융감독원 전자공시시스템) through the OpenDART API; nothing here is investment advice.

## How it works

**The foundation, shared by both.** Filings are fetched once, turned into searchable passages, and searched in three layers, each measured on its own ([results](evals/results/README.md#layer-by-layer-development-set-korean-questions-with-sources-recallk)):

```mermaid
flowchart LR
  A["DART OpenAPI<br/>filings as XML"] --> B["Markdown<br/>tables kept, units attached"]
  B --> C["Passages by section<br/>company, period, section"]
  C --> D[("Postgres<br/>pgvector + keyword index<br/>+ financial figures")]
  D --> E["Keyword search<br/>+ vector search"]
  E --> F["Merged (RRF)"]
  F --> G["Reranker<br/>top 50 → best few"]
```

**v1, the fixed pipeline** (LangGraph, Claude Haiku 5.5). It always takes the same steps:

```mermaid
flowchart LR
  Q["Question"] --> U["Understand<br/>which companies, which years"]
  U --> S["Search<br/>once per company × year<br/>+ the financial tables"]
  S --> W["Write<br/>every claim cited"]
  W --> V["Check<br/>claims and numbers<br/>against the sources"]
  V --> R["Answer, partial answer,<br/>refusal or a question back"]
```

**v2, the agent** (LangChain `create_agent`, Claude Sonnet 5.5). It decides what to look up next until it has enough, within step, time and cost limits set in code:

```mermaid
flowchart LR
  Q["Question"] --> M{"Model:<br/>enough to answer?"}
  M -- "no: pick a tool" --> T["search_filings · read_section<br/>get_report_facts · get_financials<br/>calculate_metric"]
  T --> M
  M -- yes --> W["Answer or report<br/>every fact cited"]
  W --> C["Code check<br/>each cited id was retrieved,<br/>each number traces to a source"]
  C --> R["Answer, partial answer,<br/>refusal or a question back"]
```

Both stream every step to the web UI: covered filings on the left, the chat with live steps in the middle, and the source passage and search trace on the right. A page in the app draws both pipelines.

## Results

The final scores (build step 9), on the 143 development and probe questions, one run each. Targets are in [SPEC §2](SPEC.md); every number here comes from [`evals/results/`](evals/results/README.md#final-scoring-v1-and-v2-task-93-adr-0080), their one home.

| Pipeline | Outcome right | Declines the unanswerable | False refusals | Asked figures right | Time (p50) | Cost per question (p50) |
|---|---|---|---|---|---|---|
| v1 (fixed pipeline) | 0.77 | 19/19 | 0.09 | 0.78 | 11.0 s | $0.0013 |
| v2 (agent) | 0.94 | 19/19 | 0.01 | 0.91 | 7.8 s | $0.028 |

- **Outcome right:** the pipeline chose correctly between answering, answering in part, refusing and asking which company was meant. **Declines the unanswerable:** it refused, or answered in part and said what's missing.
- **On 20 held-out questions,** run once at the end: outcome right 14 → 20 and asked figures 11 → 16 of 18 (v1 → v2).
- **On 24 multi-step research questions:** outcome right 5 → 22.
- **Where it gets mixed:** on the 15 held-out questions both answered, the AI judge (Ragas) scores v1 higher on answer accuracy and faithfulness. A check by hand found that judge stricter than a person for both alike.

**The write-up, [`docs/COMPARISON.md`](docs/COMPARISON.md),** reads these by question type, shows how each pipeline fails, and lists the limits: one run each, different models, and v2's last fixes made on the same 143 questions.

**Search, layer by layer.** Passage recall: the share of expected passages found in the top 10 or 50 results, on 81 Korean development questions, searching once per company × period the way v1 does. These are ceilings, since the company and period are taken from the expected answer.

| Layer | R@10 | R@50 |
|---|---|---|
| Keyword (BM25), company + period filters | 0.37 | 0.65 |
| + vector (BGE-M3) merged by RRF | 0.61 | 0.90 |
| + LLM-written queries in the filings' terms, question searched too | 0.76 | 0.97 |
| + reranker over the top 50 (Voyage rerank-3, [ADR 0041](docs/adr/0041-reranker-one-model-keep-rule.md)) | 0.91 | 0.97 |

## How it's built

- **Ingestion:** DART XML → markdown with tables kept on a grid and units attached → section-aware chunks with a contextual header ([ADR 0017](docs/adr/0017-chunking-rules.md), [0026](docs/adr/0026-splitting-oversized-table-rows.md), [0032](docs/adr/0032-caption-only-tables-join-their-table.md)). 486 filings, 151k chunks.
- **Search:** metadata filters → Korean keyword search (Kiwi morphemes + BM25 in SQL) and vector search (BGE-M3), merged with RRF → multilingual reranker; written by hand, no vector-store framework ([ADR 0027](docs/adr/0027-korean-keyword-search-bm25-in-postgres.md)).
- **v1:** a LangGraph graph in a fixed order ([ADR 0035](docs/adr/0035-agent-built-in-two-steps-and-leaner-graph.md)).
- **v2:** one ReAct agent on LangChain `create_agent`, limits as middleware, then a code check on every citation id and every number with a unit ([ADR 0078](docs/adr/0078-two-pipelines-on-one-foundation.md)).
- **Serving:** FastAPI streaming each step (`POST /ask`), with a rate limit and a daily cost cap; a Next.js UI built with Astryx.
- **Evaluation:** a test set written blind to the system, scored by code on outcomes and figures, plus Ragas; runs compared question by question with bootstrap intervals ([ADR 0024](docs/adr/0024-test-set-sources-and-reading-results.md), [0034](docs/adr/0034-eval-per-sub-question-and-restated-targets.md)).

Every decision has a one-page record: [`docs/DECISIONS.md`](docs/DECISIONS.md). The full design is in [`SPEC.md`](SPEC.md).

## Run it

Everything runs on your own machine. You need Python 3.13 with [uv](https://docs.astral.sh/uv/), Node 24, Docker, and the [Supabase CLI](https://supabase.com/docs/guides/local-development/cli/getting-started).

**1. Keys.** Copy `.env.example` to `.env` and fill in:
- `DART_API_KEY` (free, from [OpenDART](https://opendart.fss.or.kr)) to download filings
- `ANTHROPIC_API_KEY` for both pipelines, `VOYAGE_API_KEY` for the reranker, `OPENAI_API_KEY` for v1's fallback model and Ragas
- `SUPABASE_DB_URL`: the local database, `postgresql://postgres:postgres@127.0.0.1:54322/postgres`

**2. Database and filings.** Start the local Supabase stack and create the tables (on a fresh stack: `db reset` wipes what's there):

```bash
uv sync --group embed
```

```bash
supabase start && supabase db reset
```

Then download and index all 30 companies. This takes hours on a fresh database, most of it computing BGE-M3 vectors on your machine; downloads are cached in `data/raw/`.

```bash
uv run --group embed python -m backend.ingest
```

**3. The API** (serves on port 8000; the first question waits for BGE-M3 to load):

```bash
uv run --group embed uvicorn backend.api.app:app
```

Try it from another terminal (v2 by default; add `"pipeline": "v1"` for v1):

```bash
curl -N localhost:8000/ask -H 'content-type: application/json' -d '{"question": "삼성전자 2025년 매출액은?"}'
```

**4. The web UI,** at http://localhost:3000, with the API running:

```bash
cd frontend && npm ci && npm run dev
```

**Tests and evals.** `uv run pytest` and `cd frontend && npm test` run the tests. `uv run python -m evals.run --periods --split` scores search alone, free. The answer-level evals call the models and cost money; they and every other command (Docker, backups, single questions) are in [`docs/COMMANDS.md`](docs/COMMANDS.md).

## Status

| Step | What | State |
|---|---|---|
| 1–2 | DART client; ingestion of 486 filings (180 regular, 306 major-event): sections, tables with units, periods, 151k chunks, structured financials | done |
| 3–5 | Keyword search, eval harness, locked test set of 123 questions; vector search + RRF; reranker | done |
| 6a | v1, the fixed pipeline, with claim and number checks and an answer-level eval | done |
| 6b | v2, the agent, with reports; the API for both; v1 and v2 compared | done |
| 7 | Web UI with v1 and v2 as separate spaces, live steps, sources and a page on how they work, on the local stack | done |
| 9 | Final scoring, the comparison write-up, demo video | done |
| 7, hosted | Deployed on Vercel, with Neon for the database ([ADR 0081](docs/adr/0081-hosting-on-vercel-with-neon.md)) | done |
| Later | A CI eval gate and a scheduled ingest ([ADR 0080](docs/adr/0080-portfolio-first-on-the-local-stack.md)) | open |
