# Ask DART

Question answering over Korean company filings for 30 companies (DART 사업보고서, the current year's 분기·반기보고서, and 주요사항보고서 major-event reports). Two pipelines on one foundation (ADR 0078): **v1**, a fixed pipeline, and **v2**, an agent that plans its own research and also writes reports. Both cite their sources, state what they couldn't find, and refuse when the filings don't support an answer. A portfolio project to prove production-grade RAG, showing how the two compare, with no winner declared.

Personal project, built with ADE on top of addyosmani/agent-skills (ADR 0010).

## Who you're working with

- The project owner, working solo.
- Explain in plain language: no jargon, or a short definition when a term is needed.
- Before a hard-to-reverse choice (deleting data, a schema change to our own tables, swapping a planned tool, a dependency outside the frameworks we use), explain the options in a few lines and ask. A framework's own standard package (e.g. `langgraph-checkpoint-postgres`, FastAPI, Ragas) needs no separate ask.
- At the end of each build step, summarize what was built, how to run it, and what's next.

## Simple, and the framework's way (owner, 2026-12-07)

This rule comes before every other rule in this file, `SPEC.md`, the ADRs and `CONSTRAINTS.md`:
- Prefer the standard way of the frameworks and services we use (LangChain and LangGraph, Supabase, FastAPI, Ragas, Langfuse, Next.js and Astryx) and the simplest thing that works, over our own rules and hand-built code.
- When a project rule stands in the way of that, the framework's way wins: say so, follow the framework, and update or drop the rule in the same change.
- Still the owner's to change: secrets handling, the locked test set and held-out set, citations, and the owner's commands, checkpoints and commits.

## Where things are

- `.ade/state.md`: current phase, next step, open questions. Read it first in every session. It holds **current status only**: replace its lines when a step ends, never append handoffs. Keep it under 25 lines.
- `.ade/project.yaml`: type, stack, add-ons, plugins, project-only skills.
- `SPEC.md`: the source of truth for architecture, evaluation and build order. Read it before starting any build step.
- `tasks/plan.md`: phases (= build steps) and checkpoints. `tasks/todo.md`: tasks with acceptance boxes, open steps only; a step's tasks move to `tasks/done.md` at its checkpoint. **`todo.md` is the only place work gets ticked.**
- `CONSTRAINTS.md`: the quality bar. **Read it before writing code. Do not weaken it to make a change pass.**
- `docs/adr/`: one decision record per choice. `docs/DECISIONS.md`: one-line index of the ADRs (a portfolio deliverable). Add both whenever a meaningful technology or design choice is made.
- `research/findings/`: short notes on what we discovered (APIs, data quirks, spikes).
- `evals/`: test set, scoring scripts, and `evals/results/` score snapshots.

### One home per fact (keeps the docs from drifting; ADR 0010 amendment, 2026-11-28)

Drift comes from the same fact written in several places. Each kind of fact has one home; everywhere else links to it instead of copying it.

| Fact | Its one home | Elsewhere |
|---|---|---|
| Scores, latency, sizes, counts measured by a run | `evals/results/README.md` (its layer table is generated from the runs by `evals.report`; findings notes for spikes) | link; `README.md`'s results table and `docs/COMPARISON.md` (the v1–v2 write-up) are the only copies, refreshed only at checkpoints (the UI's pipelines page repeats its v1 and v2 rows, held to it by a test) |
| Targets (S1–S5, A1–A10) | `SPEC.md` §2 | name the target (S3), don't restate it |
| A decision and why | its ADR | SPEC states the current design in the present tense and cites the ADR: no history, no measurements |
| Status and next step | `.ade/state.md` (≤ 25 lines) | `README.md`'s step table changes only at checkpoints |
| Commands | `docs/COMMANDS.md`; install, tests, lint and checks in `CLAUDE.md` §Commands | `SPEC.md` §4 points here |
| Tasks and what each one found | `tasks/todo.md` done notes (≤ 3 lines: what landed, the key number, any surprise) | |

ADRs are short. A changed decision gets a new ADR, and the old one's status line says "amended / superseded by NNNN". Every ADR has a line in `docs/DECISIONS.md` (`scripts/docs_lint.py` checks that, the 25-line limit of `.ade/state.md`, and broken links).

## Workflow

**Build (agent-skills):** `/spec` → `/agent-skills:plan` (always the namespaced form: a bare `/plan` is Claude Code's built-in plan mode, and the prompt hook blocks it) → `/build` task by task → `/review` at each checkpoint (then `/code-simplify` if it flagged complexity) → `/ship` before each deployment or public demo. From build step 7 (once there is a UI), `/test` comes before `/review` at each checkpoint: real browser checks of the changed flows (`browser-testing-with-devtools`). Research was done before this repo existed; the spec is its result.

**Hooks wire the skills in:** Claude Code picks skills from their descriptions only, and the plugin leaves its session-start router off on Claude Code. So `scripts/skill_reminder.sh` (a `UserPromptSubmit` hook) reminds Claude which skills to load when a message starts with `/build`, `/agent-skills:plan` or `continue`. It also blocks a message that starts with a bare `/plan`, pointing to `/agent-skills:plan`. The post-edit hook runs the fast check.

The user drives: never move past a checkpoint without the owner's approval. Commands marked as the owner's (`/constraints`, `/review`, `/code-simplify`, `/ship`) are the owner's to start: when one is due, say so and suggest it, don't skip it.

**Branches:** each build step runs on its own branch (`stepN/<name>`) and merges to `main` at its checkpoint, after the owner's review. Commit or push only when the owner asks.

**Every task ends with one commit** (not smaller per-slice commits; the owner's choice, ADR 0010) that contains the change, its tests, the ticked task in `tasks/todo.md` (acceptance boxes + a done note of 1–2 lines: what landed and the key number; detail goes in the commit message), `.ade/state.md` updated if the next step changed, and any doc the change made stale (the docs-freshness sweep below). No separate bookkeeping commits.

### What every plan includes

When `/agent-skills:plan` writes or extends `tasks/plan.md`, include these as tasks, in this order:
- **Scaffold first**, so build, test and lint commands exist. (Both exist: the uv project, and Next.js in `frontend/`.)
- **"User runs `/constraints`"** right after the scaffold. When it's done, check that its fast check runs as a post-edit hook in `.claude/settings.json` and its task check at the end of every `/build` task. Add whichever is missing.
- **CI** right after that: a GitHub Actions workflow running the full check on every push (`agent-skills:ci-cd-and-automation`). Build step 8 later adds the eval gate to this same workflow.
- **A checkpoint at the end of every build step.** After steps 3, 4, 5, 6a and 6b it includes the full eval run on the corpus snapshot, and after step 9 ADR 0080's smaller one, with scores saved to `evals/results/` (layer-by-layer and, from 6b, the v1–v2 comparison).
- **`/review`** at every checkpoint, before the owner's own review.
- **`/code-simplify`** right after that `/review`, on the files it flagged, when it found unnecessary complexity. Run the full test suite afterwards.
- **Security pass** (`agent-skills:security-and-hardening`) before the first checkpoint with a public endpoint, deployment, or user-entered data (step 7).
- **`/ship`** before every deployment or public demo.
- **Small tasks,** one commit each. Several small tasks may run in one session.

### How much process

- Tests for the risky part (a rule, a score, a migration); what they can't pin is written down as a known limit.
- An ADR only when a future reader would ask why.
- Every task: failing test first, `scripts/check.sh task`, the docs-freshness sweep, one commit, the eval lock, the owner's commands and checkpoints.
- **Doubt cycles run only when the owner asks** (owner, 2026-12-06). Limits and checks are bounds, not exact guarantees: a small overshoot written down as a known limit beats look-ahead arithmetic.

### Skill moments

These skills load only when the work looks like their description, so use them explicitly at these moments.

**Before starting any task** (via `/build`, "continue", or any other wording): load the `/build` pair (`agent-skills:incremental-implementation` and `agent-skills:test-driven-development`), any skill the task names, and any skill below that fits the work.

- **A decision a future reader would question** (SPEC wording that records no new decision needs none): write a short ADR and add it to `docs/DECISIONS.md` (`agent-skills:documentation-and-adrs`).
- **Using a framework, SDK or API you haven't verified this session** (DART, Supabase, LangGraph, rerankers, Ragas): check it against current docs (`agent-skills:source-driven-development`).
- **Anything that runs unattended or in front of an audience** (ingestion jobs, the deployed app): add logging and error reporting (`agent-skills:observability-and-instrumentation`).
- **Docs-freshness sweep, without being asked** (end of every task, every checkpoint, and before the last message of any session that changed files): for each fact the work changed, update its one home (table above), plus `.ade/state.md` and `tasks/todo.md`; then grep the repo for the old value or name (`rg "<old value>"`) and replace any copy with a link. Fix them in the same commit, or list them for the owner if no commit is due. Say in the end-of-turn summary what changed. The owner shouldn't have to ask.
- **End of every task** (however it was started): run `scripts/check.sh task` (tests, coverage, security, and the floor guard on the diff: weakened thresholds, skipped tests, new suppressions, stubs). It must pass before the commit. Never lower the bar to make a change pass. Replacing a test assertion with an equal or stricter one in the same commit is fine: say so in the commit message. Real loosening needs an Exceptions row and the owner's OK.
- **CI workflow changes** (task 0.3, the eval gate in step 8): `agent-skills:ci-cd-and-automation`.
- **Database work** (migrations, queries, indexes, RLS): `supabase` and `supabase-postgres-best-practices`.
- **An interface other code depends on** (search functions the agent calls, agent tools, FastAPI endpoints, the test set format): `agent-skills:api-and-interface-design`.
- **A high-stakes or hard-to-undo decision** (choosing a model, a schema change or migration, eval and scoring design, security, anything that deletes data): say so to the owner, who decides whether a fresh-context reviewer tries to disprove it (`agent-skills:doubt-driven-development`). Note what it found in the done note.
- **A failing test or unexpected error you can't fix at a glance:** `agent-skills:debugging-and-error-recovery`.
- **Agent work:** `langchain-build-agent` (v2 is `create_agent`; no Deep Agents, see Rules).
- **Frontend work:** `astryx`; accessibility checks with `accessibility-engineering`.
- **Langfuse work** (tracing setup, reading traces, datasets, experiments, prompt management, the Langfuse SDK): `langfuse`. The eval harness, judge, test sets and prompts live in the repo today; Langfuse's own features may replace parts of them where that's simpler (the locked sets stay as they are).

`/ship` runs the plugin's reviewer agents: `agent-skills:code-reviewer`, `agent-skills:security-auditor` and `agent-skills:test-engineer`.

## Architecture in one screen

- **Ingestion (offline):** DART OpenAPI (regular reports + 주요사항보고서, ADR 0018, 0019) → report ZIP (XML) + structured financials → XML to markdown (tables kept, units attached) → section-aware chunks with metadata (company, fiscal year, period or event type, filing date, report type, statement basis, section, page, unit) and a contextual header → embeddings (BGE-M3, ADR 0036; each vector records its model, ADR 0028) → Supabase (pgvector + keyword search + metadata + financials).
- **Search (shared):** metadata filters (v1: the resolved company and period; v2: hints, never walls) → hybrid search (vector + keyword) merged with RRF → multilingual reranker (top 50 → v1's top 5 above a cutoff, v2's top 8).
- **v1 (`backend/agent/`, pipeline mode; frozen):** a LangGraph graph in a fixed order on Haiku 5.5: understand → one search per company × period, plus structured figures → generate with citations → verify claims and numbers.
- **v2 (`backend/lean/`):** one ReAct agent, LangChain `create_agent` on LangGraph, Claude Sonnet 5.5 with a short prompt, five tools that carry the domain knowledge (`search_filings`, `read_section`, `get_report_facts`, `get_financials`, `calculate_metric` with the formula library), step, cost and time limits as middleware, then a code check that every [id] was retrieved and every number traces to a cited source or a calculation. Reports are v2 only (L.9).
- **Both:** follow-ups through a LangGraph checkpointer; every step streams to the UI; filing text marked as data; versions recorded on every trace and eval result. The staged agent (agent mode in `backend/agent/`) is out of the story; its code stays, since v1 and v2 use many of the same modules.
- **Frontend:** Next.js + Astryx, three columns (covered filings / chat with live steps / source viewer + retrieval trace), v1 and v2 as separate spaces (a switch brings one to the front; a conversation never changes pipeline), v2's report view, and a page showing both pipelines as diagrams.
- **Eval:** locked test set of 123 questions (103 development incl. 15 English duplicates + 20 held-out, written blind to the system; `evals/README.md`) plus a refusal/clarify probe set (step 6a) on a frozen corpus snapshot, retrieval scored per sub-question (ADR 0034), Ragas/DeepEval + pytest, a layer-by-layer retrieval table and a v1–v2 comparison by question type, CI gate, Langfuse traces (ADR 0015, 0020).

## Build order (follow it; don't skip ahead)

1. ~~DART key + test script: one company's latest 사업보고서 → readable sections~~ (done)
2. ~~Ingestion: corpus selection (30 companies, regular + event filings) → ZIP/XML → markdown → chunks with metadata + contextual headers → Supabase; structured financials~~ (done)
3. ~~Keyword search + eval harness + corpus snapshot + test set + baseline scores~~ (done)
4. ~~Vector search + RRF → re-score~~ (done)
5. ~~Reranker → re-score~~ (done)
6. The two pipelines (ADR 0035, 0078):
   - ~~6a. v1, the plain pipeline: query understanding, one search per sub-question, generation, claim verification (answer / partial / refuse), conversation memory, probe set → first answer-level eval~~ (done)
   - ~~6b. v2 and serving: the agent (one ReAct agent, five tools, a number check), Ragas for both, v2's reports, then memory, FastAPI with streaming and guardrails for both → v1 and v2 compared~~ (done)
7. ~~Next.js UI with v1 and v2 as separate spaces and live steps~~ (done, on the local stack). *Hosted version, after 9:* hosting, scheduled ingest, security pass, `/ship`, deployment
8. *Hosted version, after 9:* GitHub Actions eval gate, for both pipelines
9. ~~On the local stack (ADR 0080): final scoring + the comparison write-up (v1 vs. v2 by question type) + judge check + failures + portfolio deliverables~~ (done). **Next: the hosted version** (7's last part, then 8)
10. Optional: caching

## Rules

- **Secrets:** API keys live only in `.env` (git-ignored). Never hardcode, print or commit them. Keep `.env.example` with empty values.
- **The retrieval layer is ours and stays as built** (XML parsing, hybrid search, RRF, rerank; measured layer by layer). New work uses framework pieces wherever they fit; LangChain and LangGraph are not limited to orchestration.
- **v2 is LangChain `create_agent`** (a ReAct loop on LangGraph) with middleware for its limits; no Deep Agents (more steps and cost, harder to cap and measure; ADR 0078). Prefer a framework's standard piece over hand-built code unless a measured result says otherwise.
- **Agent limits live in code:** step, time and cost limits are enforced in code (middleware), never only in prompts; they are bounds, not exact guarantees.
- **Database access is server-only (ADR 0016):** RLS on, no policies, no grants for `anon`/`authenticated`; the backend connects directly with psycopg (ADR 0022). Browser access to a table needs its own migration with a policy and a grant. A library that manages its own tables (LangGraph's Postgres saver) creates them with its own `setup()`, in a schema the API doesn't expose.
- **Citations are mandatory:** v1 and v2's reports drop a claim with no source; v2's answers are told to cite every fact, and code checks their ids and numbers, not uncited prose (`SPEC.md`, v2's number check). Never guess; partial answers say what's missing, and nothing supported means a refusal. Citation format: section path plus a link to the filing in DART's viewer (ADR 0007, 0021); no page (ADR 0052).
- **Korean first:** test with Korean questions (English answered too); choose multilingual models (embeddings, reranker).
- **DART limits:** 20,000 calls per key per day. Cache downloads in `data/raw/`; never re-download.
- **The eval test set is locked.** Don't change it to make scores look better; fix the system instead and log notable failures for the write-up. Any edit to the test set or corpus snapshot needs the owner's OK, with the reason recorded.
- **Keep commits small,** with clear messages.
- **Read narrowly** (ADR 0074): find code with `rg`, then read the lines you need; don't print whole files or whole docs. Every step re-reads the conversation, so what you print is paid for again and again.
- **The repo is public-ready:** planning files stay in it (ADR 0010); personal details never go in it.

## Commands

The everyday ones; every other command (ingest, embed, evals, judge, backups) is in [docs/COMMANDS.md](docs/COMMANDS.md), its one home. Read only the part you need.

- Install / sync: `uv sync` · tests: `uv run pytest` (`-m integration` with the local stack) · lint: `uv run ruff check .` · format: `uv run ruff format --check .`
- Local database: `supabase start` (Docker running) · back up before `supabase db reset` (command in docs/COMMANDS.md)
- Quality checks (`CONSTRAINTS.md`): `scripts/check.sh fast <file>` (post-edit hook) · `scripts/check.sh task` (end of every task) · `scripts/check.sh full` (CI)

## Skills

Plugin (pinned, `.claude/settings.json`): `agent-skills@ade` (addyosmani skills, `/spec` `/agent-skills:plan` `/build` `/review` `/code-simplify` `/ship`, reviewer agents). Project skills (`.claude/skills/`, pinned in `skills-lock.json`): `supabase`, `supabase-postgres-best-practices`, `langchain-build-agent`, `astryx`, `accessibility-engineering`, `langfuse`. For the live Supabase project, use the claude.ai Supabase connector. Where any skill conflicts with this file, this file wins.

<!-- ade:addons:start -->
<!-- addon:supabase -->
### supabase
- Follow the `supabase` and `supabase-postgres-best-practices` skills for anything touching the database, auth, storage or edge functions.
- Our own schema changes go through migrations in `supabase/migrations/`; a library's own tables may be created by the library (e.g. LangGraph's `setup()`), in a schema the API doesn't expose. Develop against the local stack (`supabase start`) first.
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
- The app is Next.js + TypeScript in `frontend/` (the spec picks Next.js over the add-on's default Vite).
<!-- /addon:web-app -->
<!-- ade:addons:end -->
