# ADR 0048: The reranker retries a rate limit or server error once, inside its 2 s deadline

Date: 2026-11-30 · Status: accepted (owner, 2026-11-30); decision 4 (no pacing) amended by 0061 · Task 6a.4 · Amends ADR 0043 decision 4 ("a 2 s timeout and no retry on the request path")

## Context
- ADR 0043 gave each Voyage rerank call 2 s and no retry: a 429, a 5xx or a timeout returns the hybrid order, flagged, and the evidence check falls back to a hybrid-rank rule.
- Task 5.3's eval ran 150 rerank calls back to back and 10 failed on the first try, all `HTTPStatusError` (rate limits, `evals/results/README.md`). Each call sends about 35,000 tokens (50 passages; Voyage counts query tokens × documents plus the documents' tokens).
- Voyage's limits for rerank-3 at the standard tier (payment method on file) are 2,000 requests and 2M tokens a minute; Tier 2 ($100 paid) doubles them. A 429 asks the caller to pace; no `Retry-After` is documented; 5xx errors are to be retried "after a brief wait" (https://docs.voyageai.com/docs/rate-limits, https://docs.voyageai.com/docs/error-codes, read 2026-11-30). 2M tokens a minute is about 57 searches; one question runs 1 to 6.
- A fallback costs an answer its reranked order and its cutoff, and every question with a fallback search is judged by a weaker rule. Rerank latency is ~0.4 s at the median and ~0.7 s at p95 (task 5.3), so a 2 s deadline has room for a second try.

## Decision
1. **One retry on 429, 500, 502, 503 or 504**, after 0.25 s plus up to 0.25 s of jitter (so parallel searches don't retry in step), and only when at least 0.8 s of the 2 s deadline would be left for it. The retry gets only the time left: the call still ends within 2 s in total.
2. **No retry on a timeout** (the deadline is spent), on any other status (400, 401, 403, 422: errors that can't pass) or on a malformed reply.
3. **Counted:** each call reports whether it was retried, whether or not the retry worked; the search node and the eval count retries beside fallbacks (`request_path_retries` in eval results). The eval's own retries (task 5.3, `--rerank-retries`) stay, on top of this one.
4. **Not now:** pacing in process (a shared token budget) waits for real concurrent traffic in step 7, and a higher tier would exceed the $2 a month Voyage cap (ADR 0044).

## Alternatives
- **Keep no retry:** simplest, but about one search in fifteen fell back under load in task 5.3, each one weakening an answer.
- **Pacing in process:** guards bursts, but adds waiting and shared state before any traffic exists, and doesn't help a 5xx.
- **Pacing plus retry:** the most robust, the most code; revisit in step 7 with the deployed traffic pattern.
- **Tier 2 ($100 prepaid):** no code, but buys capacity the project doesn't use yet and breaks the spend cap.

## Consequences
- A busy minute costs up to 0.5 s more per search before it falls back, never more than the 2 s cap.
- A retried call is visible in traces and eval results, so a rising retry count shows the limit coming before fallbacks do.
- Step 7 decides pacing (or a tier) with the deployed region's latency and real traffic (open question in `.ade/state.md`).
