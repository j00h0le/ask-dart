# Ask DART

Question answering over Korean company filings (DART 사업보고서 plus the current year's 분기·반기보고서). Every answer cites its source, and the system refuses when the filings don't support an answer. A portfolio project to prove production-style RAG *and* agentic RAG, with measured results.

Personal project, built with ADE on top of addyosmani/agent-skills (ADR 0010).

## Who you're working with

- The project owner, working solo.
- Explain in plain language: no jargon, or a short definition when a term is needed.
- Before any large or hard-to-reverse choice (new dependency, schema change, swapping a planned tool), explain the options in a few lines and ask.
- At the end of each build step, summarize what was built, how to run it, and what's next.

## Where things are

- `.ade/state.md`: current phase, next step, open questions. Read it first in every session. It holds **current status only**: replace its lines when a step ends, never append handoffs. Keep it under ~40 lines.
- `.ade/project.yaml`: type, stack, add-ons, plugins, project-only skills.
- `SPEC.md`: the source of truth for architecture, evaluation and build order. Read it before starting any build step.
- `tasks/plan.md`: phases (= build steps) and checkpoints. `tasks/todo.md`: tasks with acceptance boxes. **`todo.md` is the only place work gets ticked.**
- `CONSTRAINTS.md`: the quality bar (created by `/constraints`).
- `docs/adr/`: one decision record per choice. `docs/DECISIONS.md`: one-line index of the ADRs (a portfolio deliverable). Add both whenever a meaningful technology or design choice is made.
- `research/findings/`: short notes on what we discovered (APIs, data quirks, spikes).
- `evals/`: test set, scoring scripts, and `evals/results/` score snapshots.

## Workflow

**Build (agent-skills):** `/spec` → `/plan` → `/build` task by task → `/review` at each checkpoint (then `/code-simplify` if it flagged complexity) → `/ship` before each deployment or public demo. Research was done before this repo existed; the spec is its result.

The user drives: never move past a checkpoint without the owner's approval. Commands marked as the owner's (`/constraints`, `/review`, `/code-simplify`, `/ship`) are the owner's to start: when one is due, say so and suggest it, don't skip it.

**Branches:** each build step runs on its own branch (`stepN/<name>`) and merges to `main` at its checkpoint, after the owner's review. Commit or push only when the owner asks.

**Every task ends with one commit** that contains the change, its tests, the ticked task in `tasks/todo.md` (acceptance boxes + a 1–3 line done note), and `.ade/state.md` updated if the next step changed. No separate bookkeeping commits.

### What every plan includes

When `/plan` writes or extends `tasks/plan.md`, include these as tasks, in this order:
- **Scaffold first**, so build, test and lint commands exist. (Backend scaffold exists: uv project; the frontend scaffold comes in build step 6.)
- **"User runs `/constraints`"** right after the scaffold. When it's done, check that its fast check runs as a post-edit hook in `.claude/settings.json` and its task check at the end of every `/build` task. Add whichever is missing.
- **CI** right after that: a GitHub Actions workflow running the full check on every push (`agent-skills:ci-cd-and-automation`). Build step 7 later adds the eval gate to this same workflow.
- **A checkpoint at the end of every build step.** After steps 3, 4, 5, 6 and 8 it includes the full eval run, with scores saved to `evals/results/` (layer-by-layer table).
- **`/review`** at every checkpoint, before the owner's own review.
- **`/code-simplify`** right after that `/review`, on the files it flagged, when it found unnecessary complexity. Run the full test suite afterwards.
- **Security pass** (`agent-skills:security-and-hardening`) before the first checkpoint with a public endpoint, deployment, or user-entered data (step 6).
- **`/ship`** before every deployment or public demo.

### Skill moments

These skills load only when the work looks like their description, so use them explicitly at these moments:
- **SPEC.md changes, or a decision a future reader would question:** write a short ADR and add it to `docs/DECISIONS.md` (`agent-skills:documentation-and-adrs`).
- **Using a framework, SDK or API you haven't verified this session** (DART, Supabase, LangGraph, rerankers, Ragas): check it against current docs (`agent-skills:source-driven-development`).
- **Anything that runs unattended or in front of an audience** (ingestion jobs, the deployed app): add logging and error reporting (`agent-skills:observability-and-instrumentation`).
- **End of every `/build` task, once `CONSTRAINTS.md` exists:** run its guard on the diff (weakened thresholds, skipped tests, new suppressions, stubs). Never lower the bar to make a change pass. Replacing a test assertion with an equal or stricter one in the same commit is fine: say so in the commit message. Real loosening needs an Exceptions row and the owner's OK.
- **v2 agent work:** `langchain-build-agent`, with this project's override (see Rules).
- **Frontend work:** `astryx`; accessibility checks with `accessibility-engineering`.

`/ship` runs the plugin's reviewer agents: `agent-skills:code-reviewer`, `agent-skills:security-auditor` and `agent-skills:test-engineer`.

## Architecture in one screen

- **Ingestion (offline):** DART OpenAPI → report ZIP (XML) + structured financials → XML to markdown (tables kept) → section-aware chunks with metadata (company, fiscal year, period, filing date, report type, section, page) and a contextual header → embeddings (Solar or BGE-M3) → Supabase (pgvector + BM25 + metadata + financials).
- **Search (shared):** metadata filter → hybrid search (vector + BM25) merged with RRF → multilingual reranker (top 20 → top 5, score cutoff).
- **Conversation memory (shared):** chat history per thread; follow-ups rewritten into standalone questions before search.
- **v1 Fast:** search → LLM answer with citations, or a refusal below the cutoff.
- **v2 Agent (LangGraph):** router → decompose per filing → tools (filtered search, DART financials) → grade → rewrite and retry (max 2, in code) → generate → citation check → answer or refuse.
- **Frontend:** Next.js + Astryx, three columns (filings / chat with Fast-Agent toggle / source viewer + retrieval trace).
- **Eval:** ~80-question test set, Ragas/DeepEval + pytest, CI gate, Langfuse traces.

## Build order (follow it; don't skip ahead)

1. ~~DART key + test script: one company's latest 사업보고서 → readable sections~~ (done)
2. Ingestion: corp_code mapping → ZIP/XML → markdown → chunks with metadata + contextual headers
3. Keyword search (BM25) + first test set + baseline scores
4. Vector search + RRF → re-score
5. Reranker → re-score
6. v1 answers with citations and refusals; conversation memory; Next.js UI; deployment
7. GitHub Actions eval gate
8. v2 LangGraph agent + numbers tool + Fast/Agent toggle
9. Full v1 vs. v2 evaluation + failure write-up
10. Optional: caching

## Rules

- **Secrets:** API keys live only in `.env` (git-ignored). Never hardcode, print or commit them. Keep `.env.example` with empty values.
- **Write the retrieval layer ourselves.** Don't replace the XML parsing, Supabase hybrid search or RRF with LangChain loaders or vector-store abstractions. LangGraph is for v2 orchestration only.
- **v2 is an explicit LangGraph `StateGraph`** (router → decompose → tools → grade → retry ≤2 → generate → citation check). Don't use Deep Agents or `create_agent` for it, whatever `langchain-build-agent` recommends (ADR 0009).
- **Agent limits live in code:** retry and loop caps are enforced in the graph, never only in prompts.
- **Citations are mandatory:** an answer without supporting passages is a refusal, not a guess. Citation format: section path + page in DART XML (ADR 0007).
- **Korean first:** test with Korean questions; choose multilingual models (embeddings, reranker).
- **DART limits:** 20,000 calls per key per day. Cache downloads in `data/raw/`; never re-download.
- **The eval test set is locked.** Don't change it to make scores look better; fix the system instead and log notable failures for the write-up. Any edit to the test set needs the owner's OK, with the reason recorded.
- **Keep commits small,** with clear messages.
- **The repo is public-ready:** planning files stay in it (ADR 0010); personal details never go in it.

## Commands

Stack: Python 3.13 (uv), FastAPI, Supabase (pgvector + BM25), LangGraph, Next.js + Astryx.

- Install / sync: `uv sync`
- Add a dependency (with the owner's OK): `uv add <pkg>`
- Step 1 script: `uv run python -m backend.ingest.step1_fetch_one [stock_code]` (default 005930)
- Tests, lint and the constraint checks are added by `/constraints`.

## Skills

Plugin (pinned, `.claude/settings.json`): `agent-skills@ade` (addyosmani skills, `/spec` `/plan` `/build` `/review` `/code-simplify` `/ship`, reviewer agents). Project skills (`.claude/skills/`, pinned in `skills-lock.json`): `supabase`, `supabase-postgres-best-practices`, `langchain-build-agent`, `astryx`, `accessibility-engineering`. For the live Supabase project, use the claude.ai Supabase connector. Where any skill conflicts with this file, this file wins.

<!-- ade:addons:start -->
<!-- addon:supabase -->
### supabase
- Follow the `supabase` and `supabase-postgres-best-practices` skills for anything touching the database, auth, storage or edge functions.
- All schema changes go through migrations in `supabase/migrations/`. Develop against the local stack (`supabase start`) first.
- Row Level Security is on for every table that's exposed to clients, with policies written alongside the table. Never ship a table with RLS off.
- Never put the service role key in client code or commit it. Client code uses the publishable (anon) key only.
- To inspect the live project (logs, advisors, tables), use the Supabase connector if this session has it. Read before changing anything, and ask before applying a migration to a remote project.
<!-- /addon:supabase -->
<!-- addon:web-app -->
### web-app (Next.js + Astryx)
- UI uses Astryx (`@astryxdesign/core`, React 19+), not hand-rolled components. Theme with a theme package and CSS custom properties, not by wrapping components.
- Never guess a component's API. Look it up first: `npm run astryx -- search <thing>`, then `npm run astryx -- component <Name> --dense`. Run `npm run astryx -- docs` for guides.
- Never run the unscoped `npx astryx`: it resolves to an unrelated package. Use the project script or `npx @astryxdesign/cli`.
- Override styles with `className`. Don't fork component source.
- After UI changes, run `npm run astryx -- doctor` and fix what it reports.
- Scaffold (build step 6): Next.js + TypeScript in `frontend/` (the spec picks Next.js over the add-on's default Vite), then the add-on's Astryx install steps.
<!-- /addon:web-app -->
<!-- ade:addons:end -->
