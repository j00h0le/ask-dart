# Ask DART

Question answering over Korean company filings for 30 companies (DART 사업보고서, the current year's 분기·반기보고서, and 주요사항보고서 major-event reports). One agentic RAG system: it plans its own research, cites every claim, states what it couldn't find, and refuses when the filings don't support an answer. A portfolio project to prove production-grade agentic RAG, with each component's value measured.

Personal project, built with ADE on top of addyosmani/agent-skills (ADR 0010).

## Who you're working with

- The project owner, working solo.
- Explain in plain language: no jargon, or a short definition when a term is needed.
- Before any large or hard-to-reverse choice (new dependency, schema change, swapping a planned tool), explain the options in a few lines and ask.
- At the end of each build step, summarize what was built, how to run it, and what's next.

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
| Scores, latency, sizes, counts measured by a run | `evals/results/README.md` (its layer table is generated from the runs by `evals.report`; findings notes for spikes) | link; `README.md`'s results table is the one copy, refreshed only at checkpoints |
| Targets (S1–S5, A1–A10) | `SPEC.md` §2 | name the target (S3), don't restate it |
| A decision and why | its ADR | SPEC states the current design in the present tense and cites the ADR: no history, no measurements |
| Status and next step | `.ade/state.md` (≤ 25 lines) | `README.md`'s step table changes only at checkpoints |
| Commands | `CLAUDE.md` §Commands | `SPEC.md` §4 points here |
| Tasks and what each one found | `tasks/todo.md` done notes (≤ 3 lines: what landed, the key number, any surprise) | |

Writing limits: an ADR is Context / Decision / Alternatives / Consequences, about 60 lines at most, with results linked, not tabled. A changed decision gets a new ADR; the old one changes only its status line ("amended / superseded by NNNN") and its `docs/DECISIONS.md` line, never its body; the one addition allowed is the result of a test the ADR fixed in advance, appended under `## Outcome`. A `DECISIONS.md` line is one sentence of what was chosen, with no results. `scripts/docs_lint.py` enforces these rules in `scripts/check.sh task` and CI.

## Workflow

**Build (agent-skills):** `/spec` → `/agent-skills:plan` (always the namespaced form: a bare `/plan` is Claude Code's built-in plan mode, and the prompt hook blocks it) → `/build` task by task → `/review` at each checkpoint (then `/code-simplify` if it flagged complexity) → `/ship` before each deployment or public demo. From build step 7 (once there is a UI), `/test` comes before `/review` at each checkpoint: real browser checks of the changed flows (`browser-testing-with-devtools`). Research was done before this repo existed; the spec is its result.

**Hooks wire the skills in:** Claude Code picks skills from their descriptions only, and the plugin leaves its session-start router off on Claude Code. So `scripts/skill_reminder.sh` (a `UserPromptSubmit` hook) reminds Claude which skills to load when a message starts with `/build`, `/agent-skills:plan` or `continue`. It also blocks a message that starts with a bare `/plan`, pointing to `/agent-skills:plan`. The post-edit hook runs the fast check.

The user drives: never move past a checkpoint without the owner's approval. Commands marked as the owner's (`/constraints`, `/review`, `/code-simplify`, `/ship`) are the owner's to start: when one is due, say so and suggest it, don't skip it.

**Branches:** each build step runs on its own branch (`stepN/<name>`) and merges to `main` at its checkpoint, after the owner's review. Commit or push only when the owner asks.

**Every task ends with one commit** (not smaller per-slice commits; the owner's choice, ADR 0010) that contains the change, its tests, the ticked task in `tasks/todo.md` (acceptance boxes + a 1–3 line done note), `.ade/state.md` updated if the next step changed, and any doc the change made stale (the docs-freshness sweep below). No separate bookkeeping commits.

### What every plan includes

When `/agent-skills:plan` writes or extends `tasks/plan.md`, include these as tasks, in this order:
- **Scaffold first**, so build, test and lint commands exist. (Backend scaffold exists: uv project; the frontend scaffold comes in build step 7.)
- **"User runs `/constraints`"** right after the scaffold. When it's done, check that its fast check runs as a post-edit hook in `.claude/settings.json` and its task check at the end of every `/build` task. Add whichever is missing.
- **CI** right after that: a GitHub Actions workflow running the full check on every push (`agent-skills:ci-cd-and-automation`). Build step 8 later adds the eval gate to this same workflow.
- **A checkpoint at the end of every build step.** After steps 3, 4, 5, 6a, 6b, 7 and 9 it includes the full eval run on the corpus snapshot, with scores saved to `evals/results/` (layer-by-layer and, in step 9, ablation tables).
- **`/review`** at every checkpoint, before the owner's own review.
- **`/code-simplify`** right after that `/review`, on the files it flagged, when it found unnecessary complexity. Run the full test suite afterwards.
- **Security pass** (`agent-skills:security-and-hardening`) before the first checkpoint with a public endpoint, deployment, or user-entered data (step 7).
- **`/ship`** before every deployment or public demo.
- **A `Skills:` line on every task** in `tasks/todo.md`, naming each skill from "Skill moments" below that applies (or "none beyond the `/build` pair"). A skill named anywhere in this file for a kind of work goes on the task that does that work.
- **A `Tier:` line on every task** (1, 2 or 3; "Process tiers" below), next to its `Skills:` line.

### Process tiers (ADR 0062)

Each task carries a `Tier:` line beside its `Skills:` line; it sets how much review the task gets.

- **Tier 1, full rigor:** anything a score or stored fact rests on, or hard to undo: the high-stakes
  list under Skill moments, the locked sets and the corpus. Doubt review required (at most 3 cycles,
  cross-model offered); an ADR as usual.
- **Tier 2, light:** a normal feature or interface that tests pin down (tools, endpoints, streaming,
  caching, most UI). At most one doubt cycle, only where something is unclear; an ADR only if a
  future reader would ask why, about 10–20 lines.
- **Tier 3, routine:** plumbing, renames, logging, prompt wording that changes no rule, small fixes.
  No doubt review, no ADR.
- **Every tier:**
  - failing test first;
  - `scripts/check.sh task` and `CONSTRAINTS.md`;
  - the docs-freshness sweep;
  - one commit per task;
  - the eval lock;
  - the owner's commands and checkpoints.
- When unsure, the higher tier. Claude may raise a tier (say why in the done note); only the owner
  lowers one. A Tier 1 subject inside a lower-tier task is done at Tier 1.

### Skill moments

These skills load only when the work looks like their description, so use them explicitly at these moments.

**Before starting any task** (via `/build`, "continue", or any other wording): load every skill on its `Skills:` line in `tasks/todo.md`, plus the `/build` pair (`agent-skills:incremental-implementation` and `agent-skills:test-driven-development`). If the task has no `Skills:` line, check this list and add one first. Read its `Tier:` line too, and apply that tier's review (Process tiers).

- **SPEC.md changes, or a decision a future reader would question:** write a short ADR and add it to `docs/DECISIONS.md` (`agent-skills:documentation-and-adrs`).
- **Using a framework, SDK or API you haven't verified this session** (DART, Supabase, LangGraph, rerankers, Ragas): check it against current docs (`agent-skills:source-driven-development`).
- **Anything that runs unattended or in front of an audience** (ingestion jobs, the deployed app): add logging and error reporting (`agent-skills:observability-and-instrumentation`).
- **Docs-freshness sweep, without being asked** (end of every task, every checkpoint, and before the last message of any session that changed files): for each fact the work changed, update its one home (table above), plus `.ade/state.md` and `tasks/todo.md`; then grep the repo for the old value or name (`rg "<old value>"`) and replace any copy with a link. Fix them in the same commit, or list them for the owner if no commit is due. Say in the end-of-turn summary what changed. The owner shouldn't have to ask.
- **End of every task** (however it was started): run `scripts/check.sh task` (tests, coverage, security, and the floor guard on the diff: weakened thresholds, skipped tests, new suppressions, stubs). It must pass before the commit. Never lower the bar to make a change pass. Replacing a test assertion with an equal or stricter one in the same commit is fine: say so in the commit message. Real loosening needs an Exceptions row and the owner's OK.
- **CI workflow changes** (task 0.3, the eval gate in step 8): `agent-skills:ci-cd-and-automation`.
- **Database work** (migrations, queries, indexes, RLS): `supabase` and `supabase-postgres-best-practices`.
- **An interface other code depends on** (search functions the agent calls, agent tools, FastAPI endpoints, the test set format): `agent-skills:api-and-interface-design`.
- **A high-stakes or hard-to-undo decision** (Tier 1; Tier 2 tasks get at most one cycle, Tier 3 none) (choosing a model, a schema change or migration, eval and scoring design, answer/partial/refuse and number-check logic, agent caps, security, anything that deletes data): before it stands, a fresh-context reviewer tries to disprove it (`agent-skills:doubt-driven-development`). Note what it found in the ADR or done note.
- **A failing test or unexpected error you can't fix at a glance:** `agent-skills:debugging-and-error-recovery`.
- **Agent work:** `langchain-build-agent`, with this project's override (see Rules).
- **Frontend work:** `astryx`; accessibility checks with `accessibility-engineering`.
- **Langfuse work** (tracing setup, reading traces, the Langfuse SDK): `langfuse`. Only for Langfuse itself: the eval harness, judge, test sets and prompt files stay ours (`evals/`, prompts in the repo), not Langfuse datasets, experiments or prompt management; use its CLI for reads only.

`/ship` runs the plugin's reviewer agents: `agent-skills:code-reviewer`, `agent-skills:security-auditor` and `agent-skills:test-engineer`.

## Architecture in one screen

- **Ingestion (offline):** DART OpenAPI (regular reports + 주요사항보고서, ADR 0018, 0019) → report ZIP (XML) + structured financials → XML to markdown (tables kept, units attached) → section-aware chunks with metadata (company, fiscal year, period or event type, filing date, report type, statement basis, section, page, unit) and a contextual header → embeddings (BGE-M3, ADR 0036; each vector records its model, ADR 0028) → Supabase (pgvector + keyword search + metadata + financials).
- **Search (the agent's main tool):** one search per sub-question: metadata filter → hybrid search (vector + keyword) merged with RRF → multilingual reranker (top 50 → top k, score cutoff).
- **Agent (one system, LangGraph, ADR 0014, 0035):** query understanding in one call (follow-ups made standalone, typed form, 1–3 search queries in report terms; code resolves companies, periods, basis; ask back or refuse) → route simple | complex (plan sub-questions; figures batched) → bounded research loop with tools (`search_filings`, `get_financials`, `list_filings`, `list_sections`, `read_section`) → evidence check, rules first, retry ≤2 (in code) → generate with citations, in the question's language → claim verification → answer | partial | refuse. Built as a plain pipeline first (6a, the baseline), then the agent (6b), which must beat it. Every step streams to the UI. Model calls: prompts laid out for caching, structured outputs, timeouts, limited retries and a fallback model per role (ADR 0029), untrusted text marked as data; versions recorded on every trace and eval result.
- **Frontend:** Next.js + Astryx, three columns (covered filings / chat with live agent steps / source viewer + retrieval trace).
- **Eval:** locked test set of 123 questions (103 development incl. 15 English duplicates + 20 held-out, written blind to the system; `evals/README.md`) plus a refusal/clarify probe set (step 6a) on a frozen corpus snapshot, retrieval scored per sub-question (ADR 0034), Ragas/DeepEval + pytest, layer-by-layer and ablation tables, CI gate, Langfuse traces (ADR 0015, 0020).

## Build order (follow it; don't skip ahead)

1. ~~DART key + test script: one company's latest 사업보고서 → readable sections~~ (done)
2. ~~Ingestion: corpus selection (30 companies, regular + event filings) → ZIP/XML → markdown → chunks with metadata + contextual headers → Supabase; structured financials~~ (done)
3. ~~Keyword search + eval harness + corpus snapshot + test set + baseline scores~~ (done)
4. ~~Vector search + RRF → re-score~~ (done)
5. ~~Reranker → re-score~~ (done)
6. The agent, in two steps (ADR 0035):
   - ~~6a. Plain pipeline: query understanding, one search per sub-question, generation, claim verification (answer / partial / refuse), conversation memory, probe set → first answer-level eval~~ (done)
   - 6b. The agent: router + planner, research loops with tools, evidence check + retry; FastAPI with streaming and guardrails → must beat 6a
7. Next.js UI with live agent steps; security pass; `/ship`; deployment
8. GitHub Actions eval gate
9. Ablations + judge check + failure write-up + portfolio deliverables
10. Optional: caching

## Rules

- **Secrets:** API keys live only in `.env` (git-ignored). Never hardcode, print or commit them. Keep `.env.example` with empty values.
- **Write the retrieval layer ourselves.** Don't replace the XML parsing, Supabase hybrid search or RRF with LangChain loaders or vector-store abstractions. LangGraph is for agent orchestration only.
- **The agent is an explicit LangGraph `StateGraph`** (understand → route/plan → research loop → evidence check, retry ≤2 → generate → verify; 6a runs understand → search → generate → verify). Don't use Deep Agents or `create_agent` for it, whatever `langchain-build-agent` recommends (ADR 0014).
- **Agent limits live in code:** step, retry, time and cost caps are enforced in the graph, never only in prompts.
- **Database access is server-only (ADR 0016):** RLS on, no policies, no grants for `anon`/`authenticated`; the backend connects directly with psycopg (ADR 0022). Browser access to a table needs its own migration with a policy, a grant and a pgTAP test.
- **Citations are mandatory:** an unsupported claim is dropped, never guessed; partial answers say what's missing, and nothing supported means a refusal. Citation format: section path plus a link to the filing in DART's viewer (ADR 0007, 0021); no page (ADR 0052).
- **Korean first:** test with Korean questions (English answered too); choose multilingual models (embeddings, reranker).
- **DART limits:** 20,000 calls per key per day. Cache downloads in `data/raw/`; never re-download.
- **The eval test set is locked.** Don't change it to make scores look better; fix the system instead and log notable failures for the write-up. Any edit to the test set or corpus snapshot needs the owner's OK, with the reason recorded.
- **Keep commits small,** with clear messages.
- **The repo is public-ready:** planning files stay in it (ADR 0010); personal details never go in it.

## Commands

Stack: Python 3.13 (uv), FastAPI, Supabase (pgvector + keyword search), LangGraph, Next.js + Astryx.

- Install / sync: `uv sync`
- Add a dependency (with the owner's OK): `uv add <pkg>`
- Step 1 script: `uv run python -m backend.ingest.step1_fetch_one [stock_code]` (default 005930)
- Ingest (local stack up, `SUPABASE_DB_URL` in `.env`): `uv run --group embed python -m backend.ingest [stock_code ...] [--device mps]` (default: every corpus company; chunks with keyword tokens + structured financials, keyword statistics refreshed at the end; once all of a company's filings load, its filings that left the corpus are deleted, except eval snapshot filings; then the companies' new or changed chunks are embedded and the run exits 1 if any is left without a vector; `--no-embed` skips that, then run the embed command; `--rechunk` instead re-chunks every stored filing from its cached ZIP in `data/raw/`, with no DART calls and no stock codes, keeps filings and financials, embeds the changed chunks and exits 1 if the stored receipts or financial lines change; back up first)
- Embed (local stack up; needs the `embed` dependency group, which pulls in torch): `uv run --group embed python -m backend.ingest.embed [stock_code ...] [--device mps]` (default: every stored chunk; fills missing or stale vectors for the active model in `backend/search/embed.py`, resumes after a stop; a re-ingest keeps vectors of unchanged chunks; `--variant labels` fills task 4.8's table variant, copying vectors whose text is unchanged)
- Report facts (task 6b.10d, ADR 0072; local stack up): `uv run python -m backend.ingest.report_facts [stock_code ...]` (default: every stored company; refills the stored filings' DART DS002/DS005 facts from `data/raw/report_facts/`, asking DART only for answers not cached yet or naming another version of a stored report; the ingest command does this for the companies it loaded)
- Refresh DART's company names in the resolver's alias list (after a corpus change; nicknames and groups are kept by hand in `backend/agent/aliases.json`): `uv run python -m backend.agent.resolve [data/raw/corpCode.zip]`
- Tests: `uv run pytest` (integration tests deselected) · `uv run pytest -m integration` (local stack) · Lint: `uv run ruff check .` · Format: `uv run ruff format --check .`
- Local database: `supabase start` (Docker running) · apply migrations: `supabase db reset` · DB tests: `supabase test db` · advisors: `supabase db advisors --local`
- Back up the local database (the vectors take hours to rebuild; do it before `supabase db reset` or a CLI upgrade): `pg_dump "$SUPABASE_DB_URL" -n public -Fc --no-owner -f data/backups/local-$(date +%Y%m%d).dump` (git-ignored, ~0.7 GB, ~70 s) · restore (tested 2026-11-28, all row counts matched): into an empty database that has `create extension vector with schema extensions`, run `pg_restore --no-owner -d <that database's URL> <file>`; 4 errors on Supabase's default-privilege grants are expected and harmless · `psql`/`pg_dump` come from Homebrew `libpq`
- Browse the local data: Supabase Studio at http://127.0.0.1:54323 (while the stack runs)
- Evals (local stack up): `uv run python -m evals.run [--periods] [--split] [--layer vector|hybrid] [--variant full|labels|no-notes] [--rewrites <file> [--with-question]] [--rerank [--rerank-depth 100] [--rerank-retries N]] [--companies <stock codes>]` (development set; `--rewrites` searches the cached report-term queries of `uv run python -m evals.rewrite [--model <id>]`, which needs `ANTHROPIC_API_KEY` and caps spend at $5; `--periods --split` is the targets row; `--layer vector` or `hybrid` needs `uv run --group embed`; `--rerank` (hybrid only) reranks each pool with Voyage rerank-3 and needs `VOYAGE_API_KEY` (a failed call is retried 3 times in the eval, on top of the request path's one retry, ADR 0048; with `--split` the run also saves and prints the provisional score cutoff report, task 5.4); `--resolved [<understand result>]` (hybrid only, no `--periods`/`--split`/`--rewrites`) searches the way the search node does, with a cached `evals.understand` run's own filters and queries (default: the latest one), task 6a.4; `--set probe [--half tuning|judging]` runs the probe set (with `--resolved`, no-source questions the understand node proceeded on are searched too); `--companies` scores only questions whose sources are all in those companies; a `hybrid` run where any vector search fell back to keyword only exits 1 and saves nothing; results in `evals/results/`) · `uv run python -m evals.compare A.json B.json [--k 10] [--language ko|en]` (paired comparison; answer runs with several runs per arm, ADR 0060: `--a A1.json ... --b B1.json ... --metric correct [--confidence 0.95|0.99]`) · `uv run python -m evals.report [--check]` (renders the layer table in `evals/results/README.md` from the runs listed in `evals/results/rows.json`; add a row there after a new run) · score cutoff rule (ADR 0055): `uv run python -m evals.rerank_eval <development run> <probe tuning run>`, both from `uv run --group embed python -m evals.run --layer hybrid --rerank --resolved evals/results/2026-11-30T152750_understand_development-probe.json [--set probe --half tuning]` (refuses the judging half and any other understand run; writes `evals/results/*_cutoff.json`); agent mode's own (task 6b.9): `uv run python -m evals.rerank_eval --agent <development run> <probe tuning run>`, both from `uv run --group embed python -m evals.answer --agent --no-judge [--set development | --set probe --half tuning]` (whole sets from one commit, no `--ids`/`--limit`; writes `*_cutoff_agent.json`) · held-out set only at the step 7 and step 9 runs: `--set held_out --held-out-run step7|step9` (refused otherwise; `--set all` leaves it out)
- Answer-level eval (task 6a.14; local stack up, the pipeline's keys; loads BGE-M3 first): `uv run --group embed python -m evals.answer [--set development probe notes] [--half tuning|judging] (the probe set runs its tuning half unless `--half judging` is given, ADR 0060 decision 11) [--ids <id> ...] [--limit N] [--agent] [--oracle] [--facts] [--no-judge] [--max-spend 8]` (outcome, numbers against gold figures, citations in stored chunks, gap statements, judge scores, the confidently-wrong rate, cost, latency, fallbacks and drops; Wilson intervals by set, language, probe half, type and expected outcome; `--oracle` answers each search from the gold sources' chunks; `--facts` also reads XBRL notes facts for figure questions (`backend/agent/facts.py`, task 6a.15, needs the cached ZIPs in `data/raw/xbrl/`), and a fact cited by the notes section alone is counted apart; never the held-out set; `--agent` runs agent mode (task 6b.7: the research loop, task 6b.8, within agent mode's own caps, `graph.MODE_CAPS`) on a connection pool, recorded as the run's `mode`; judge verdicts are cached in `data/cache/judge/` (git-ignored), delete it to judge afresh; results in `evals/results/*_answer_*.json`) · `uv run python -m evals.answer split <run> <oracle run>` (each miss by cause: search, understand, or generation or verification) · `uv run python -m evals.answer rescore <run>` and `uv run python -m evals.understand rescore <run>` (a saved run under today's A5 and A6 rules, from what it recorded, task 6a.20; writes `*_rescored.json`) · two answer runs pair with `evals.compare A.json B.json --metric outcome|correct|number`
- Ask one question end to end (task 6a.8; local stack up, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `VOYAGE_API_KEY`; loads BGE-M3 first): `uv run --group embed python -m backend.agent [--agent] "<question>"` (`--agent`: agent mode, task 6b.7, its research loop's tool calls among the steps (task 6b.8); steps to stderr; the answer with numbered sources, outcome, time and cost to stdout; exits 1 on an error result; rerank scores are cached in `data/cache/rerank/` (git-ignored; the answer eval uses it too and counts hits), delete it to rerank afresh; with `LANGFUSE_TRACING_ENABLED=true` and the `LANGFUSE_*` keys, the question is traced to Langfuse and flushed before exit, task 6a.16)
- Query understanding (task 6a.3; needs `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` for the fallback; no database): `uv run python -m evals.understand [--set development probe] [--ids <id> ...] [--max-spend 2]` (company / period / basis accuracy and ask-back / refuse decisions against gold `query`, Wilson intervals by set, language and probe split; results in `evals/results/*_understand_*.json`; never the held-out set)
- AI judge check (task 6a.12): `uv run --group embed python -m evals.judge collect [--batch N]` (local stack up, the pipeline's keys; answers the 12 check questions and writes `evals/judge_check/batch<N>/sheet.md` and a blank `hand_scores.json`) · once its scores are in: `uv run python -m evals.judge check [--batch N ...] [--max-spend 3]` (`ANTHROPIC_API_KEY`; refuses blank scores; reports each batch, the batches pooled and which one decides; results in `evals/results/*_judge_check_*.json`)
- Quality checks (`CONSTRAINTS.md`): `scripts/check.sh fast <file>` (runs after every edit via hook) · `scripts/check.sh task` (end of every task, < 90 s) · `scripts/check.sh full` (CI)

## Skills

Plugin (pinned, `.claude/settings.json`): `agent-skills@ade` (addyosmani skills, `/spec` `/agent-skills:plan` `/build` `/review` `/code-simplify` `/ship`, reviewer agents). Project skills (`.claude/skills/`, pinned in `skills-lock.json`): `supabase`, `supabase-postgres-best-practices`, `langchain-build-agent`, `astryx`, `accessibility-engineering`, `langfuse`. For the live Supabase project, use the claude.ai Supabase connector. Where any skill conflicts with this file, this file wins.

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
- Scaffold (build step 7): Next.js + TypeScript in `frontend/` (the spec picks Next.js over the add-on's default Vite), then the add-on's Astryx install steps.
<!-- /addon:web-app -->
<!-- ade:addons:end -->
