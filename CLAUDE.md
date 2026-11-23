# Ask DART — project instructions for Claude Code

## What this project is
Question answering over Korean company filings (DART 사업보고서). Every answer cites its source page, and the system refuses when the filings don't support an answer. It's a portfolio project meant to prove production-style RAG *and* agentic RAG, with measured results.

**Full spec:** `docs/PROJECT_SPEC.md`. Read it before starting any build step. It is the source of truth for architecture, evaluation and build order.

## Who you're working with
- The project owner, working solo.
- Explain decisions in plain language, without jargon or with short definitions.
- Before any large or hard-to-reverse choice (new dependency, schema change, swapping a planned tool), explain the options in a few lines and ask.
- At the end of each build step, summarize what was built, how to run it, and what's next.
- Record every meaningful technology or design choice in `docs/DECISIONS.md`: what was chosen, the alternatives, and why. This file is a portfolio deliverable.

## Architecture in one screen
- **Ingestion (offline):** DART OpenAPI → report ZIP (XML) + structured financials → XML to markdown (tables kept) → section-aware chunks with metadata tags (company, fiscal year, filing date, report type, section, page) and a contextual header → embeddings (Solar or BGE-M3) → Supabase (pgvector + BM25 + metadata + financials).
- **Search layer (shared):** metadata filter → hybrid search (vector + BM25) merged with RRF → multilingual reranker (top 20 → top 5, score cutoff).
- **Conversation memory (shared):** chat history per thread; follow-ups are rewritten into standalone questions before search.
- **v1 Fast mode:** search layer → LLM answer with page citations, or a refusal below the cutoff.
- **v2 Agent mode (LangGraph):** router (lookup / compare / out of scope) → decompose per filing → tools (filtered text search, DART financials) → grade passages → rewrite and retry (max 2, enforced in code) → generate → citation check → answer or refuse.
- **Frontend:** Next.js three-column app (filings / chat with Fast-Agent toggle / source viewer + retrieval trace).
- **Eval (built in):** ~80-question test set, Ragas/DeepEval + pytest, CI gate in GitHub Actions, Langfuse traces.

## Suggested repo layout
```
backend/           # Python, FastAPI
  ingest/          # DART client, XML parsing, chunking, embedding, loading
  search/          # filters, hybrid search, RRF, reranker
  agent/           # LangGraph v2 graph and tools
  memory/          # conversation history + follow-up rewriting
  api/             # FastAPI app, rate limiting, /metrics
frontend/          # Next.js (TypeScript)
evals/             # test set, scoring scripts, results
docs/              # PROJECT_SPEC.md, DECISIONS.md, results write-ups
.github/workflows/ # CI eval gate
```

## Build order (follow it; don't skip ahead)
1. DART API key + test script: fetch one company's latest 사업보고서 and convert it to readable sections
2. Ingestion: corp_code mapping (match by stock code) → ZIP/XML → markdown → chunks with metadata + contextual headers
3. Keyword search (BM25) + first test set + baseline scores
4. Vector search + RRF → re-score
5. Reranker → re-score
6. v1 answers with citations and refusals; conversation memory; Next.js UI; deployment
7. GitHub Actions eval gate
8. v2 LangGraph agent + numbers tool + Fast/Agent toggle
9. Full v1 vs. v2 evaluation + failure write-up
10. Optional: caching

After steps 3, 4, 5, 6 and 8, run the eval and save the scores in `evals/results/` so the layer-by-layer improvement table can be built.

## Rules
- **Secrets:** API keys live only in `.env` (git-ignored). Never hardcode or commit them. Keep a `.env.example` with empty values.
- **Write the retrieval layer ourselves.** Don't replace the custom XML parsing, Supabase hybrid search or RRF with LangChain loaders or vector-store abstractions. Use LangGraph only for the v2 orchestration.
- **Agent limits live in code:** retry and loop caps are enforced in the graph, never only in prompts.
- **Citations are mandatory:** an answer without supporting passages is a refusal, not a guess.
- **Korean first:** test with Korean questions; choose multilingual models (embeddings, reranker).
- **DART limits:** 20,000 calls per key per day. Cache downloaded filings locally and don't re-download.
- **Don't change the test set to make scores look better.** Fix the system instead, and log notable failures for the write-up.
- Keep commits small, with clear messages.

## Installed skills (expected)
- LangChain: `langgraph-fundamentals`, `langgraph-persistence`, `langchain-dependencies`, `ecosystem-primer`
- Supabase: `supabase/agent-skills`
