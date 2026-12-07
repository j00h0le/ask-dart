# ADR 0065: Research tools take their scope from the query form; the loop's calculations stay its own

Date: 2026-12-03 · Status: accepted (owner, 2026-12-03); the staged agent's record (ADR 0078) · Task 6b.6 · Tier 2

## Context
- 6b's research loop calls `search_filings`, `get_financials` and `calculate` (SPEC §10.3 step 3, ADR 0042). The model writes their inputs, so they are untrusted (ADR 0061).
- Three choices a reader would ask about: how a model-named company or period is accepted, what a search is reranked against, and whether the loop's own `calc:N` ids reach the answer.

## Decision
- **Scope from the query form.** A company is accepted only as one the understand node resolved, by its exact DART name, corp code or stock code; no alias is resolved in a tool. Search periods are the form's periods (or `events` for its date range), financials periods the asked ones, and a basis the question wrote holds. Anything else is refused with the choices named, and nothing runs.
- **Reranked against the loop's question.** The model's 1–3 queries join the merged pool beside the question, and the pool is reranked against the question, as in 6a (row 3ps-rq, ADR 0041).
- **Loop calculations are working only.** `calculate` runs on a ledger of the figures this loop's tools returned. Its ids never reach generate, which makes its own calculations from the same figure ids, so verify reruns every number an answer states (ADR 0051).

## Alternatives
- Resolve model-written names through the alias list: lets a loop reach a company the question never named.
- Rerank against the model's query: untested; the evidence check (6b.9) can measure it later.
- Hand the loop's calculations to generate: verify would need them in the answer's calculation list, and two ledgers would number `calc:N` apart.

## Consequences
- A planner's sub-question (6b.11) narrows the scope by building a smaller `Scope`.
- A calculation the loop made is made again by generate (no model cost; code only).
