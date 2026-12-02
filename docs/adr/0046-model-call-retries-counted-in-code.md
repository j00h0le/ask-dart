# ADR 0046: The model-call layer counts its own retries so every try stops at the role's deadline

Date: 2026-11-29 · Status: accepted (owner, 2026-11-29) · Task 6a.1 · Amends ADR 0029 ("the SDKs' own retry settings are used rather than a hand-written loop") and ADR 0044 decision 5 ("the SDK retries, `max_retries=2`")

## Context
- ADR 0029 and ADR 0044 decision 5 want three things at once: up to three tries per call, retries only on 429, 5xx and dropped connections, and every try inside the role's deadline (understand 10 s, generate 25 s, verify 20 s), leaving time for the fallback.
- The SDKs can't do the third. In `anthropic` 2.14 and `openai` 3.60 the `timeout` applies to each try, and the built-in retry starts the next try with the full timeout again, after its own backoff. With `max_retries=2`, a 10 s deadline can run to about 30 s plus backoff before the fallback starts.
- The SDKs' retry lists also include 409 and retry on their own timeouts. ADR 0044 retries neither: once a try times out, the deadline is spent. A 408 (the provider dropping a slow request) counts here as a dropped connection and is retried.
- Two error cases that look retryable are not: Anthropic reports spending limits as 429 subclasses (`EnforcedSpendLimitReachedError`, `ContractSpendLimitReachedError`), and OpenAI reports an exhausted quota as a 429 with code `insufficient_quota`. Both must stop the run (ADR 0044 decision 4), so they are sorted out before any retry.

## Decision
1. **SDK retries are off** (`max_retries=0` on both clients). `backend/llm/call.py` makes up to three tries of the primary, classifying each failure by the SDK's typed exceptions (no message matching, except Anthropic's low credit balance, which arrives as a plain 400).
2. **Each try is given only the time left** as its timeout: the role's deadline, shortened by the question's time cap. The wait before a retry is the provider's `retry-after-ms` or `retry-after`, otherwise 0.5 s then 1 s. No retry starts unless at least 1 s would remain after the wait. httpx applies that timeout per phase (connect, each read), not as a total, so a response that keeps trickling can outrun it; the role deadline is therefore a limit on when tries start, not a hard cut.
3. **The hard stop is the graph's:** task 6a.8 cancels a question at its 60 s cap. A question with less than 1 s left on its cap stops as a cap (`BudgetExceeded`) before the next try.
4. **A timed-out try is not retried**; the call moves to the fallback, which gets its own deadline of the same length and the same retry rules, still inside the question's cap. So one call can take up to twice its role's deadline (generate: 25 + 25 s); a slow fallback then leaves verify less time, and the question may stop at its cap as partial.
5. Everything else in ADR 0029 and ADR 0044 stands: which errors are retried, fall back or stop; three tries; the deadlines and caps.

## Alternatives
- **Keep the SDK retries and set the per-try timeout to a third of the deadline.** Simple, but a 25 s generate call would get 8 s per try, too short for an answer with thinking on.
- **Keep the SDK retries and cut the whole call off with a thread timer** (as `backend/search/rerank.py` does for one 2 s request). The abandoned request keeps running and is still billed, and the SDK's own retries go on in the background.
- **Give the fallback only what is left of the primary's deadline.** Keeps one call within its deadline, but a primary that times out would leave the fallback nothing, which defeats the fallback.

## Consequences
- About 40 lines of retry loop are ours to keep correct. Tests with a fake clock cover the backoff, `retry-after`, the deadline guard, and the oversleep case.
- Each retry and fallback is logged by our code (`llm_retry`, `llm_fallback`), with the same fields as every other call.
- A fresh-context review (task 6a.1) caught that this ADR first claimed each try is cut off at the time left; points 2–4 now say what holds.
