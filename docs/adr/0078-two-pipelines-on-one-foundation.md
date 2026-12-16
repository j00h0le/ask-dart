# ADR 0078: Two pipelines on one foundation, compared with no winner; the framework's way first

Date: 2026-12-07 · Status: accepted (owner, 2026-12-06 and 2026-12-07) · Task L.7 · Supersedes ADR 0014, 0062 and 0069 · Amends ADR 0015 (ablations), 0029 (fallbacks), 0035 (6b must beat 6a), 0042 (tool set), 0045 (memory tables, cleanup), 0057 (A9), 0060 (A10, keep rules), 0061 (roles and caps), 0068 (its keep read), 0074 (process) · Amended by ADR 0080 (no v2 ablations)

## Context
- ADR 0014 made one agentic system with a router, and ADR 0035 built it in two steps: a plain pipeline (6a), then a staged agent (6b) that had to beat it or lose its place (A10, ADR 0060).
- The staged agent grew many parts of our own: a router, a planner, parallel loops, an evidence check, and budgets that reserve ahead. The owner then had a simpler agent built beside it. On the figure questions both answered, neither was clearly better, and the simpler one costs more per question (`evals/results/README.md`, Tasks L.6 and L.6c).
- A pass/fail bar asks which system wins. What a reader can use is where each one fits: which questions, at what cost and speed.
- Much of the work went into our own process rules and hand-built pieces where a framework has a standard one.

## Decision

**The two pipelines**
1. **One foundation:** ingestion, chunks, embeddings, hybrid search with RRF, reranking, and DART's structured figures and facts are shared. The pipelines differ between the question and the answer.
2. **v1 is the non-agentic pipeline:** step 6a's, which is pipeline mode in `backend/agent/`. Code fixes the order of its steps. It is frozen as it is.
3. **v2 is the agentic one:** `backend/lean/`, one ReAct agent with five tools, limits in code, and a number check in code. It runs on Claude Sonnet 5.5 with limited retries and no fallback model.
4. **Compared, with no winner declared:** same commit, same questions, our evals and Ragas with the same settings, by question type, with cost and latency. The pipelines also use different models, so the comparison is between two whole systems and doesn't isolate what the agent loop adds.
5. **A10 is a reported comparison, not a bar:** v2 minus v1, paired, with 95% intervals. ADR 0060's pass rule, rounds after a miss and component keep rules no longer apply. Its other reading rules stand: several runs per arm read by `evals.compare`, the probe judging half unread until checkpoint 6b, the held-out set only at steps 7 and 9.
6. **A9:** v1 keeps ADR 0057's bar. v2's cost is reported, under its per-question limit in code.
7. **Reports are v2 only,** scored on their own small set (L.9, L.10).
8. **The staged agent leaves the story.** Its code stays in `backend/agent/`, where v1 and v2 use many of the same modules, and its existing runs are one row in the write-up. ADR 0065, 0066, 0067, 0070, 0075 and 0077 describe it and stay as its record. The lead-following set (ADR 0069) was never written and is dropped.
9. **Step 9 is the comparison write-up,** with a few v2 ablations where they explain a difference, instead of an ablation of every component.

**Why v2 is `create_agent`, not Deep Agents**

10. A question needs few tool calls. Deep Agents adds planning, a file system and subagents on top of `create_agent`; those add steps and cost, and make a run harder to cap and measure. Reports are longer work, so they try LangChain's `TodoListMiddleware` first (L.9).

**The framework's way first** (the first rule in `CLAUDE.md`)

11. The standard way of the frameworks we use, and the simplest thing that works, come before our own rules. A rule in the way is updated or dropped in the same change. Secrets, the locked sets, citations, and the owner's commands, checkpoints and commits stay the owner's to change. It changed:
    - **Memory tables** are made by LangGraph's own `setup()`, in a schema the API doesn't expose, not by our migration; there is no scheduled 30-day cleanup for now.
    - **A framework's own standard package** needs no separate ask.
    - **Langfuse's features** (datasets, experiments, prompts) may replace parts of our harness where simpler; the locked sets stay as they are.
    - **Process tiers** (ADR 0062) and the fresh-session and 600-line task rules (ADR 0074) are dropped. Doubt reviews run only when the owner asks.
    - **The docs lint's format rules and the project coverage ratchet** are dropped (`CONSTRAINTS.md`).

## Alternatives
- **Keep "must beat 6a":** one verdict on few questions, close to run-to-run noise, that says little about where each pipeline fits.
- **Ship only v2:** loses the cheaper pipeline and the comparison.
- **Keep the staged agent as a third pipeline:** three systems to serve, score and explain, with no clear gain over v2.
- **Delete the staged agent:** it shares files with v1 and v2, and its runs are still cited.

## Consequences
- Both pipelines need serving, memory and the same scoring (L.8, L.11–L.14), and the UI keeps v1 and v2 as separate spaces: a switch brings one to the front, and a conversation never changes pipeline.
- No single pass/fail line for the agent. Differences are read with their intervals, and one inside noise is reported as that.
- With no cleanup, saved conversations stay until deleted. Retention has to be settled before public traffic: ADR 0045's privacy notice says how long threads are kept (step 7; settled by ADR 0081).
- With no fallback model, v2 fails when Anthropic is down; v1 still has its fallback.
