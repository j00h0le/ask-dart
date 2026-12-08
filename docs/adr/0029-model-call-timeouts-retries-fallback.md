# ADR 0029: Model calls have timeouts, limited retries and a fallback model

Date: 2026-11-25 · Status: accepted (owner, before step 6); retries amended by 0046; v2 has no fallback model (ADR 0078). The models per role, and so each role's fallback, are chosen in step 6a's models ADR ("step 6" below means 6a). The exact limits are set there too.

## Context
One question makes about 8 model calls (SPEC §10.3). The spec caps steps, time and cost per question, but says nothing about a single call that hangs, a provider that returns errors or rate-limits us, or a model that declines to answer (Claude's newer models can stop with a `refusal` reason). Today, any of these means a failed answer or an outage of the public demo, and a hung call could hold up the whole per-question time budget.

## Decision
- **Every model call has a timeout**, shorter than the per-question time cap, so one call can't use up the whole budget.
- **Retries are limited and only for errors that can pass:** rate limits (429), server errors (5xx) and dropped connections, with backoff. Errors in our request (400, 404) are never retried. The SDKs' own retry settings are used rather than a hand-written loop.
- **Each role has a fallback model**, preferably from another provider, named in step 6's models ADR. It's used when the primary still fails after its retries, or declines to answer. Where the provider offers a built-in fallback (Claude's server-side `fallbacks` parameter), we may use that for refusals. Outages still need our own switch to another provider.
- **Fallbacks are visible and counted.** The trace marks which model answered, fallback calls count toward the cost caps, and an eval run reports how many answers came from a fallback. A score built on fallback answers isn't silently mixed with the primary's.
- **When the fallback also fails**, the graph goes to the best-effort step (SPEC §10.3): it states what's missing or refuses. It never guesses.

## Alternatives
- **Rely on the SDK defaults only:** retries exist, but there's no fallback and the default timeout (10 minutes) is longer than our whole per-question budget.
- **Fallback to a smaller model of the same provider only:** simpler (one SDK, one bill), but it doesn't cover a provider outage.

## Consequences
- A second provider's SDK and key, if the fallback is from another provider (a dependency the owner approves in step 6).
- Fallback answers may be weaker. The eval report shows how often they happen, so this stays measured.
- Tests use recorded responses (SPEC §7) to cover timeout, retry, refusal and fallback paths without live calls.
