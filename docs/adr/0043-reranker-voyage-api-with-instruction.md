# ADR 0043: Reranker: Voyage rerank-3 over the API, with a fixed instruction, replacing local BGE-reranker-v2-m3

Date: 2026-11-28 · Status: accepted (owner, 2026-11-28); amended by ADR 0048 (one retry inside the deadline) and ADR 0055 (a fallback goes to the evidence check's LLM grade) · Build step 5, after task 5.1 · Supersedes ADR 0041 decision 1 (the model); ADR 0041's depth, keep rule, cutoff method, fallback and S5 proxy stand · Amends SPEC §3, §10.2

## Context
- ADR 0041 chose BGE-reranker-v2-m3, run locally, and left its input length to task 5.1. The spike ([reranker-spike.md](../../research/findings/reranker-spike.md)) found no input length that reranks 50 candidates within S5's 1.5 s on the M5 CPU, and shorter inputs cost quality. Even uncut, it lowered top-5 recall on the rewrite pool: it ranks overview prose above the tables that hold answers.
- The owner then asked for an API reranker. Research ([reranker-api-options.md](../../research/findings/reranker-api-options.md)) found no public Korean or table benchmark for the API rerankers. So the owner chose two to measure on the same 27 spike questions and cached candidate lists: Voyage rerank-3 (plain, and with an instruction) and Cohere Rerank 5 Pro.
- Both beat the hybrid order and local BGE by wide margins, within S5. On recall they tie: every head-to-head difference is within ±0.04, and every interval crosses 0. Voyage separates expected passages from the rest slightly better (the score a cutoff reads).

## Decision
1. **Model:** Voyage `rerank-3`, called over HTTPS (`POST https://api.voyageai.com/v1/rerank`, plain `httpx`, no new dependency). It reranks the top 50 of hybrid search against the question text. The key `VOYAGE_API_KEY` lives in `.env`.
2. **Instruction, frozen now:** sent before the question, as Voyage's docs describe: "Rank passages from Korean company filings. A passage is relevant only if it contains the specific figure, table row or statement that answers the question; a general overview of the same topic is not relevant." Changing it is a new decision: it shifts scores, so the cutoff is tied to it.
3. **Why Voyage over Cohere, given a quality tie:** the reasons are operational, plus separation:
   - a verified price, with the first 200M tokens free;
   - zero-day retention after the training opt-out (set 2026-11-28; it can't be reversed);
   - no trial caps;
   - slightly better separation of expected passages for the cutoff.

   Instruction support is not a reason: on the deciding pool the instruction left top-5 recall unchanged. It is kept because it is cheap, and task 5.3 judges it as frozen.
4. **Runtime fallback (adds to ADR 0041 decision 6):** each call has a 2 s timeout and no retry on the request path. On a timeout, an error or a 429:
   - the search returns the hybrid order, flagged and logged;
   - the evidence check uses a hybrid-rank rule (set in step 6a);
   - evals count these fallbacks.

   Cohere is not a hot standby: it would need its own cutoff.
5. **Versions recorded:** the model id and the response's `model` and `usage` fields go on every trace and eval result, as ADR 0028 does for embeddings. `rerank-3` is an alias. If Voyage announces a change, the 27-question check is rerun from the cache.
6. **Task 5.3 reports the 54 questions outside the spike too.** Those 54 chose nothing here. The keep rule still runs once on all 81, but the paired result on the 54 is reported beside it. If their R@5 mean is ≤ 0, keeping the reranker needs a reason from the owner, recorded in ADR 0041's Outcome.

## Alternatives considered
- **Cohere Rerank 5 Pro.** Tied on recall, and its docs name Korean. On the 27 questions its R@5 lower bound met ADR 0041's floor, while Voyage's missed it by 0.013. Both are noise-level differences on 27 questions. Not chosen: its price is unpublished, data is kept 30 days, the trial key is capped, and it takes no instructions.
- **Local BGE-reranker-v2-m3 (ADR 0041).** Too slow on a CPU, and worse on tables.
- **Claude Haiku as a listwise reranker.** Not measured (owner); its latency was the open risk.
- **No reranker (ADR 0041 decision 6).** Still the outcome if task 5.3's rule fails.

## Doubt review (fresh-context reviewer, 2026-11-28)
Eleven findings. Acted on:
- the instruction adds nothing on the deciding row (decision 3);
- Voyage misses ADR 0041's floor on this sample, so the pick is stated as operational (decision 3 and Alternatives);
- selection bias: the API choice, the instruction and the vendor were all fitted on 27 questions that sit inside the 81 that judge, so ADR 0041's claim that the overlap "favours the hybrid baseline" no longer holds (decision 6);
- the overall score spread doesn't measure what a cutoff needs, so separation was computed from the cached scores before deciding (the findings note);
- no runtime fallback for an API (decision 4);
- an unpinned alias (decision 5).

Minor, carried to consequences: latency measured from a laptop, the plain run's p95 polluted by a 429 wait, user questions sent to a third party, cost, and Korean not named by Voyage. Not valid: a suspected scoring defect (the scoring matches the eval's).

## Consequences
- Task 5.2's rerank module calls Voyage and takes a reranker interface with a fake for tests. Checkpoint 5a's "input length" no longer applies: Voyage's 32k context fits every chunk.
- S5 is read as API latency from this machine at step 5 and rechecked from the deployed region at step 7.
- Every search sends the question and 50 filing excerpts to Voyage. The filings are public; questions are user data, and step 7's security pass gets a privacy note.
- Cost: negligible for a demo, since the free 200M tokens cover about 8,000 searches. Rate-limit tiers are watched once the agent runs several searches per question.
- Limits: 27 questions, a single run per setting, and no published Korean evaluation for Voyage.
