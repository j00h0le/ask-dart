# ADR 0061: Agent roles, caps and the 6b spending plan

Date: 2026-12-02 · Status: accepted (owner, 2026-12-02; task 6b.2); amended by 0070, 0071; its roles and caps are the staged agent's (ADR 0078) · Amends ADR 0044 (roles, caps, A9 for the agent, the monthly limits during step 6b), ADR 0048 decision 4 (pacing), SPEC §10.3

## Context
- 6b adds five model roles to ADR 0044's three: the research loop (the only one that calls tools), the router's unclear cases, the planner, the evidence grader and the best-effort write-up.
- Loops run in parallel (LangGraph `Send`), so spend, time, the database and Voyage are shared across threads.
- Checked against current docs (2026-12-02):
  - **Anthropic:** Haiku 5.5 supports strict tools and parallel tool use with `tool_choice` `auto`.
  - **OpenAI Responses:** function tools with `strict`, `parallel_tool_calls`, and results as `function_call_output` with the `call_id`. Reasoning items must go back with tool outputs, which under `store=False` needs `include: ["reasoning.encrypted_content"]` (https://developers.openai.com/api/docs/guides/function-calling).
  - **LangGraph:** `Send(node, state)` from a conditional edge. `recursion_limit` is a top-level config key and raises `GraphRecursionError`. Parallel sync branches run in a thread pool capped by `max_concurrency` (1.2.24, `pregel/_executor.py`; https://docs.langchain.com/oss/python/langgraph/graph-api).
  - **Voyage:** rerank-3 allows 2M tokens and 2,000 requests a minute at our tier (https://docs.voyageai.com/docs/rate-limits). Its 200M free tokens are once per account, then $0.05 per million (https://docs.voyageai.com/docs/pricing). A search is about 35,000 tokens.
- Priced against ADR 0060's reads, step 6b needs well over the monthly limits (`research/findings/6b-spending-plan.md`). The owner chose to raise them for this step rather than cut the reads (2026-12-02).

## Decision
1. **Roles.** Every role's primary is Claude Haiku 5.5 and its fallback is OpenAI `gpt-5-mini` (ADR 0044 decisions 1 and 3); ids and prices stay in `backend/llm/settings.py`.

   | Role | Effort | `max_tokens` | Deadline (primary, retries included) |
   |---|---|---|---|
   | Research loop, one turn | medium | 3,000 | 20 s |
   | Router, unclear cases only | low | 1,000 | 8 s |
   | Planner | medium | 3,000 | 15 s |
   | Evidence grader | low | 1,500 | 10 s |
   | Best-effort write-up | medium | 8,000 | 25 s |

   A stronger loop model (Sonnet 5.5) is a later upgrade measured under ADR 0060, not a default.
2. **Tool-calling fallback switches a whole loop.** Tool histories can't move between providers mid-loop. A loop whose primary fails restarts its sub-question on `gpt-5-mini`, with `include: ["reasoning.encrypted_content"]`. Calls identical to ones the loop already made are answered from an in-process cache. The restart's time and cost count against the loop and the question.
3. **Concurrency: the sync clients stay.**
   - LangGraph runs loops in threads (`max_concurrency` 6). The budget, counters and pacing are shared under locks.
   - Search takes a connection per branch from a psycopg pool. BGE-M3's `encode` runs under one lock.
   - Pacing and caches are per process, so eval runs go one process at a time.
   - A cancelled question sets a flag every call checks before it starts. A call in flight runs at most to its deadline.
   - An async rewrite was not chosen: it rebuilds the call layer to shorten only that tail.
4. **Caps, all in code, each a stop saved as partial.** These are safety stops; A8's latency targets are separate.
   - **Turns:** 6 tool turns per loop and 4 tool calls per turn.
   - **Loops and searches:** 6 loops per question. A loop makes at most 4 searches, evidence retries included (retries ≤ 2 per sub-question), so a question makes at most 24.
   - **Ask-back:** 1 `ask_user` per question.
   - **Time:** 150 s per question on the simple route and 180 s on the complex route.
     - 70 s is kept back for best-effort, generate and verify at their primary deadlines; understand, router and planner come before.
     - The loops get the rest, and a loop out of time goes to best-effort.
     - A loop's fallback deadline is the smaller of the loop's time left and the question's time left minus the reserve. The fallbacks of best-effort, generate and verify get only the question's time left. So the cap holds, and a fallback past it ends the question as partial.
   - **Spend:** $0.08 per question in model calls, and 1,000,000 Voyage tokens.
   - **`recursion_limit`:** set from the worst case these counters allow, plus a margin. Task 6b.8 works it out from the built graph with a test that drives every counter to its maximum. A `GraphRecursionError` ends as best-effort and partial, never as a crash.
   - Eval runs keep `--max-spend`.
5. **A shared budget that reserves before it calls.**
   - Before each call the budget reserves the most it could cost on the model actually called: the whole prompt at the cache-write price, at the long-prompt rate when the prompt passes the provider's threshold (Haiku: 100k tokens), plus the role's `max_tokens` at the output price. After the call, the actual cost replaces the reservation.
   - A call that doesn't fit waits for calls in flight to settle. It stops the question only if it still doesn't fit when nothing else is in flight.
   - So parallel loops never jointly pass the cap (review 6a-A). The wait rule keeps a generous reservation from stopping a normal question.
6. **Voyage in the budget and the record:** each rerank's tokens are counted per question and per run, and shown in the run record beside list-price dollars.
7. **Voyage pacing in process** (amends ADR 0048 decision 4): one token bucket shared by every thread, at 1.6M tokens and 1,600 requests a minute (80% of the limit). A search waits for room. ADR 0048's single retry stays for the 429s and 5xx errors that still come through. Waits count against the question's time.
8. **Caches,** keyed by content so a changed chunk or answer misses:
   rerank results by model, instruction, query and the ordered candidate ids with text hashes; judge verdicts by judge model and prompt hash, question id, answer text and cited passages. Both are on disk. Agent queries vary between runs, so the rerank cache mainly saves pipeline-mode and repeated runs. The plan doesn't count on it.
9. **A9 for the agent** (the owner confirms with this ADR):
   - pipeline mode stays at p95 ≤ $0.01 (ADR 0057);
   - the agent's simple route at **p95 ≤ $0.02**, and its complex route at **p95 ≤ $0.05**, each read per route;
   - ADR 0060's cost guard reads the same per-route figures. An arm with no router (the binding read without it, simplification round 2) is read on the full agent's route labels for the same questions.
10. **Limits for step 6b** (amends ADR 0044 decision 6 for this step only; the owner sets them in the consoles):
    - **Anthropic $25 in December and $65 in January; Voyage up to $30 over the step; OpenAI $3 a month, unchanged.**
    - These are above the $50 and $20 first put to the owner: the cycle-2 review found runs the first pricing missed, and agent searches undercounted.
    - Step 7 returns to ADR 0044's limits unless a new ADR says otherwise.
11. **Spending plan:** `research/findings/6b-spending-plan.md` prices every planned run.
    - **The owner reads both consoles before 6b.3.** If December's remaining Anthropic credit is below the plan's December total, the order of work is re-planned before anything runs.
    - **Re-priced three times:** after 6b.8 (simple route), after a 10-question complex-route probe before checkpoint 6b-B, and after 6b.11.
    - **Stop rule:** the work stops for the owner as soon as the re-priced runs left for a month pass what's left of its limit, or the Voyage runs left pass what's left of the step's $30. Cuts then follow the plan's fixed order, and A10's 5 runs are never cut.
    - Each eval run's `--max-spend` is 1.5 times that run's own price in the plan.

## Alternatives
- **Cut ADR 0060's reads to fit $25 and $2:** offered to the owner, not chosen.
- **Sonnet 5.5 for the research loop:** about 20 times Haiku's price. It stays an upgrade to be measured.
- **Fallback per turn, with translated history:** the two providers' tool histories don't map one to one.
- **Async clients:** a larger change for a shorter cancellation tail.
- **Reserve at the cache-read price:** cheaper reservations, but a cache miss or a long prompt costs more than reserved, so parallel loops could pass the cap.
- **A higher Voyage tier:** needs $100 of paid usage; pacing suffices for one user and eval runs.

## Consequences
- 6b.4 builds tool calling, the reservation, the cancel flag and the OpenAI `include`. 6b.5 builds pacing, the rerank cache, the connection pool and the embed lock. The judge cache goes with 6b.7. 6b.8 sets `recursion_limit` from its test.
- Step 6b costs about $69 at Anthropic and $22–32 at Voyage over two months, against the $30 a month ADR 0044 planned. ADR 0060's conditional runs come on top, inside January's margin or by the cut order.
- **Doubt review** (three fresh-context cycles, 22 findings taken, 2 rejected as misreads): Voyage priced, since its free tokens are a one-time allowance. Runs the first pricing missed were added, and the agent's cost and searches raised; the owner then chose higher limits over cutting ADR 0060's reads. Reservations now price a cache miss and long prompts, search caps nest inside the loop caps, and time is kept back for best-effort, generate and verify. `recursion_limit` is derived in code, and the OpenAI fallback carries reasoning items. Also added: a connection pool, an embed lock, and a stop rule on the month's projected total.
