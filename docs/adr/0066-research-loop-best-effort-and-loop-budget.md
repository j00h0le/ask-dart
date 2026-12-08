# ADR 0066: The research loop is a small graph of its own, with its own budget and a best-effort write-up that names gaps

Date: 2026-12-03 · Status: accepted (owner, 2026-12-03); amended by 0070; the staged agent's record (ADR 0078) · Task 6b.8 · Tier 1 (agent caps) · Builds ADR 0061 decision 4

## Context
- Task 6b.8 builds agent mode's research loop on the simple route: the model calls the research tools (ADR 0065) until it stops or a cap in code is hit, and a cap leads to the best-effort step (SPEC §10.3 step 3, ADR 0014). ADR 0061 fixed the caps and gave best-effort a role (Haiku 5.5, 8,000 tokens, 25 s) but left four things open: where the loop runs, how a loop's time and spend are kept apart from the question's, what best-effort's write-up is for when generate already writes the answer, and what `recursion_limit` is.
- Checked against LangGraph 1.2.24 as installed: a graph invoked from inside a node with `compile(checkpointer=False)` saves nothing even when a parent lends a checkpointer; an explicit `recursion_limit` in its config wins over the parent's; N node runs need a limit of N + 1, since the input counts as a step.

## Decision
1. **One loop per sub-question is its own `StateGraph`** (`turn → tools → turn …`, `best_effort`), invoked from the question graph's research node with its own `recursion_limit`. The conversation, tools and counters live on a `Loop` object; graph state is only a node counter, so no filing text can reach a checkpoint. The question graph's node count and limit are unchanged.
2. **A loop budget beside the question's.** Each turn is charged to both, the loop's listed first, so a try that fits neither stops the loop, not the question. A turn or tool call starts only with 10 s of loop time left (a search or turn runs past its start), and a turn that fails out of time is a time cap, not a model failure. The loop gets the question's time left less 70 s (ADR 0061) and its spend left less **$0.03**: the reservations of best-effort, generate and verify on their primaries with prompts up to 50,000 characters each (a test pins this). A loop out of either goes to best-effort. Only the question's own caps, or a cancel, stop the question as an error. BudgetExceeded now names its budget and cap kind, so the two are told apart in code.
3. **Caps in code:**
   - 6 tool turns per loop, a restart's included;
   - the first 4 calls of a turn run, and the rest are answered as refused;
   - 4 searches per loop, then searches are refused;
   - a conversation past 60,000 characters, so no turn reaches Haiku's long-prompt rate;
   - a model failure after one whole-loop restart on the fallback, where identical calls are answered from the loop's cache (ADR 0061 decision 2). Within one conversation a repeat gets a one-line pointer. Repeats aren't counted as tool calls.
   Each stopped loop records one cap: turns, time, spend, size, model or steps. It is reported as soon as it is set.
4. **`recursion_limit` from the counters:** the worst case is every turn with calls (12 node runs), one failed turn that restarts, and best-effort, plus the input step: 15. The limit adds a margin of 2. Tests run that worst case at exactly 15 and one step fewer, which hits the limit and ends as best-effort with cap "steps", never as a crash.
5. **Best-effort names gaps; generate still writes the answer.**
   - One structured call reads the research log: each call and its result, repeats as one line, within 40,000 characters. It returns `found`, which goes to the trace only, and `missing`.
   - Each missing part is a company, a period and a few words. Code writes the gap line: the company only as the scope lists it (otherwise the part is dropped), the period only from the scope and in house form (never `events`), the item cut to 60 characters and dropped if it holds markup or a digit (ADR 0064's rule; generate's own lines pass the same markup filter).
   - Up to 5 gaps go to generate, which states them as missing, so the answer is partial. The prompt allows a part as missing only when no result carries it.
   - If the call fails, code writes one gap naming the scope instead. Generate and verify read every tool result, as in pipeline mode.
   - **A cap doesn't force partial.** ADR 0061's "each a stop saved as partial" is read as: a capped loop goes to best-effort, and the answer is partial when best-effort or generate names something missing. A loop that hit the turn cap after finding everything still answers; forcing partial would raise false partials (A4).
6. **Off-catalog figures are no gap** (from the live smoke): a `get_financials` missing line for an account outside the catalog goes back to the model but not to generate. As in pipeline mode, such a figure comes from the passages.
7. **Streaming and traces:** each tool call is a `tool-<name>` Langfuse span and a "tool" step on LangGraph's custom stream. Agent mode's question caps are $0.08 and 150 s (`graph.MODE_CAPS`); the eval keeps that cap free under its run cap.

## Alternatives
- **The loop's nodes in the question graph:** their state would sit in the checkpointed graph, and 6b.11's parallel loops would need per-branch state there.
- **No loop budget, only the question's:** a long loop could leave generate and verify without time or money, ending a question with evidence as an error.
- **Best-effort writes the answer:** a second answer writer would bypass generate's citation repair and verify's checks.
- **Code-only gaps:** cheaper, but they can't say which part of the question went unanswered. Code's line remains the fallback.
- **Best-effort narrows the evidence to what it found:** one more place that drops evidence (ADR 0035).

## Consequences
- A model-written `missing` line reaches the visitor through generate's gaps, as generate's own `missing` lines already do. A wrong one makes a complete answer partial. The eval's outcome counts show it.
- 6b.11 runs several `Loop`s in parallel. As built, each loop's budget is the question's spend and time left less the reserve, ignoring other loops. 6b.11 must split it between the loops; the loop cap of 6 is checked there too.
- The spend reserve covers the primaries. A fallback for best-effort or generate past it ends the question as a spend-cap error, not a partial answer, as a fallback past the time cap does (ADR 0061).
- **Doubt review** (cycle 1, fresh context; 8 findings, 6 taken, 2 trade-offs):
  - Taken: time is now checked before each tool call, the loop's budget comes first, a size cap was added, repeats are answered with a pointer and left out of the call counts, gaps are written by code from structured parts, and the cap is reported once set.
  - Trade-offs: no forced partial on a cap, and a fallback past the spend reserve.
  - Carried to 6b.11: the parallel loops' budget share.
- **Doubt review cycle 2** (11 findings, 8 taken): best-effort items now pass the markup filter and refuse digits; a step needs 10 s; a lack of time counts as a time cap; periods are in house form; refused calls are traced; step text is trimmed; the caps' numbers are gone from the prompt (one home). Known limits: a Voyage-cap stop still ends the question; a restarted model's reworded search misses the cache; a best-effort line and a financials missing line may name one gap twice; the spend reserve's 50,000-character assumption is close to a full agent prompt. Cross-model review: offered to the owner.
