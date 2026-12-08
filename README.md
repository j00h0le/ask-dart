# Ask DART

Question answering over Korean company filings: DART 사업보고서, the current year's 분기·반기보고서 and 주요사항보고서 for 30 listed companies. Two pipelines are built on one foundation and compared, with no winner declared: **v1**, a fixed pipeline, and **v2**, an agent that plans its own research and also writes reports. Both cite their sources, say what they couldn't find, and refuse when the filings don't support an answer, and both are measured on a locked test set.

A personal portfolio project, built in public steps. Data comes from DART (금융감독원 전자공시시스템) through the OpenDART API; it is not investment advice.

## Status

| Step | What | State |
|---|---|---|
| 1–2 | DART client; ingestion of 486 filings (180 regular, 306 major-event) into Postgres: sections, tables with units, statement basis and periods, 151k chunks, structured financials | done |
| 3 | Korean keyword search (Kiwi morphemes + BM25 in SQL), eval harness, frozen corpus snapshot, locked test set of 123 questions | done |
| 4 | Vector search (BGE-M3) + RRF; table-text and query-rewrite rows measured | done |
| 5 | Reranker (Voyage rerank-3 over the API, ADR 0043; keep rule fixed before any run, ADR 0041); provisional score cutoff | done |
| 6a | v1, the plain pipeline: query understanding, one search per sub-question, generation with citations, claim and number verification (answer / partial / refuse), probe and notes sets, AI judge, answer-level eval | done |
| 6b | v2, the agent: one ReAct agent with five tools and a number check; reports; an API for both; v1 and v2 compared | done |
| 7 | Web UI with v1 and v2 as separate spaces, live steps, sources and a page on how they work, on the local stack | done |
| 9 | Final scoring, the comparison and failure write-up, demo video | next |
| Later | A hosted version: the rest of 7 (deployment) and 8 (CI eval gate) ([ADR 0080](docs/adr/0080-portfolio-first-on-the-local-stack.md)) | after 9 |

## Results so far

Passage recall: the share of expected passages whose verbatim quote appears in the top k results. Measured on 81 Korean development questions, with one search per company × period, the way v1 searches. These are ceilings: the company and period come from the expected sources, while the real system has to resolve them itself (measured in step 6a). Full table and failure analysis in [`evals/results/README.md`](evals/results/README.md).

| Layer | R@10 | R@50 |
|---|---|---|
| Keyword (BM25), company + period filters, per sub-question | 0.37 | 0.65 |
| + vector (BGE-M3) merged by RRF (step 4) | 0.61 | 0.90 |
| + LLM-written queries in the filings' terms (Haiku 5.5), question searched too (step 4, measured ahead of step 6a; the pool step 5 is judged on) | 0.76 | 0.97 |
| + reranker over the top 50 (Voyage rerank-3, step 5; kept: R@5 0.67 → 0.77, [ADR 0041](docs/adr/0041-reranker-one-model-keep-rule.md)) | 0.91 | 0.97 |

Answers (checkpoint 6b): the 143 development and probe questions answered end to end by each pipeline, one run each, scored against the gold outcome and figures; targets in [SPEC §2](SPEC.md), the comparison by question type in [`evals/results/`](evals/results/README.md).

| Pipeline | Outcome right | Refuses when it should | False refusals | Asked figures right | Time (p50) | Cost per question (p50) |
|---|---|---|---|---|---|---|
| v1 (fixed pipeline) | 0.77 | 19/19 | 0.09 | 0.78 | 11.0 s | $0.0013 |
| v2 (agent) | 0.83 | 15/19 | 0.04 | 0.89 | 8.9 s | $0.027 |

Scored before v2's later fixes (task L.17). The other 4 of v2's 19 were partial answers saying the asked figure isn't there, which the scoring has since come to accept ([`evals/results/`](evals/results/README.md), Task L.17).

## How it's built

- **Ingestion:** DART XML → markdown with tables kept on a grid, units attached, section-aware chunks with a contextual header ([ADR 0017](docs/adr/0017-chunking-rules.md), [0026](docs/adr/0026-splitting-oversized-table-rows.md), [0032](docs/adr/0032-caption-only-tables-join-their-table.md)).
- **Search:** metadata filters → keyword + vector search merged with RRF → multilingual reranker; retrieval code written by hand, no vector-store framework ([ADR 0027](docs/adr/0027-korean-keyword-search-bm25-in-postgres.md)).
- **v1:** a LangGraph graph in a fixed order: understand → one search per company × period → generate with citations → verify claims and numbers ([ADR 0035](docs/adr/0035-agent-built-in-two-steps-and-leaner-graph.md)).
- **v2:** one agent on LangChain `create_agent` that chooses its own searches and tools, with step, cost and time limits in code and a code check on every citation id and every number with a unit ([ADR 0078](docs/adr/0078-two-pipelines-on-one-foundation.md)).
- **Evaluation:** a test set written blind to the system, scored by verbatim quotes, compared question by question between runs; targets in [SPEC §2](SPEC.md) ([ADR 0024](docs/adr/0024-test-set-sources-and-reading-results.md), [0034](docs/adr/0034-eval-per-sub-question-and-restated-targets.md)).

Every decision has a one-page record: [`docs/DECISIONS.md`](docs/DECISIONS.md). The full design is in [`SPEC.md`](SPEC.md).

## Run it

Needs Python 3.13 with [uv](https://docs.astral.sh/uv/), Docker and the Supabase CLI, and an OpenDART API key in `.env` (see `.env.example`).

```bash
uv sync
supabase start && supabase db reset
uv sync --group embed
uv run --group embed python -m backend.ingest   # all 30 companies, then embeds new chunks (BGE-M3, local; hours on a fresh database)
uv run python -m evals.run --periods --split
uv run pytest
```
