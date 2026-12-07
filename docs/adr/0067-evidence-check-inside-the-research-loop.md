# ADR 0067: The evidence check runs inside the research loop, retries through the loop's own model, and moves only what the grader decides

Date: 2026-12-03 · Status: accepted (owner, 2026-12-03); the staged agent's record (ADR 0078) · Task 6b.9 · Tier 1 (answer/partial/refuse logic) · Builds ADR 0055 decision 8, ADR 0061 decision 4, ADR 0066

## Context
- ADR 0055 decision 8 fixed the evidence check's rule: per sub-question, pass on a passage at or above the cutoff or on a figure; the LLM grades the band between the floor and the cutoff, and reranker fallbacks; fail under the floor or with nothing, then rewrite and retry (≤ 2), stopping early when a retry brings no new chunk ids; after the last retry the sub-question is reported missing. It also said agent mode reruns the cutoff rule on its own searches.
- It left open where the check sits in a loop the model drives, what a retry is, what a graded passage does to the evidence, and how a check fails safe. ADR 0061 already counts retries inside a loop's 4 searches and names an evidence grader role (low effort, 1,500 tokens, 10 s).
- Owner's choices (2026-12-03): a retry goes back into the same loop; on the simple route one sub-question is the whole loop; the agent's cutoff runs happen in this task.

## Decision
1. **A `check` node in the loop graph** (`backend/agent/evidence.py`, `research.py`). A turn that ends in text goes to `check`. A capped loop goes `best_effort → check`, checked once with no retry.
2. **One sub-question = one loop.** On the simple route that is the whole question. It passes if any search kept a passage at or above its cutoff, or any figure came back. Per company × period checks come with the planner's sub-questions (task 6b.11). A per-target check now would flag a target that the other target's report answers (a 2025 report holds 2024's figures), which raises false partials (A4).
3. **A retry is a note to the loop's own model.** Code appends a fixed note (no filing text) and the loop takes another turn. The model writes the new searches within the loop's caps: 6 turns and 4 searches. No rewrite role is added. A retry needs a turn, a search left, loop time and room in the conversation. A retry whose searches added no chunk id the loop hadn't already seen stops the retries early. An ended turn with no text gets a placeholder before the note, which both providers require.
4. **What the grader decides moves evidence**:
   - a band passage it accepts joins its search's kept passages, so generate reads it;
   - a band passage it rejects stays a cutoff drop and is also logged at stage `evidence`;
   - a fallback search keeps only the passages it accepts: one it rejects, or one past its cap, leaves the evidence as a drop at stage `evidence` (ADR 0051);
   - the sub-question passes when it accepts at least one passage.
   It reads at most 12 passages, best score first, each cut to 1,200 characters, wrapped as data. Its grades are kept for the loop: a passage is never graded twice, and one rejected earlier leaves again when a later search finds it. A grade naming an id it wasn't shown is ignored.
5. **Fail safe, not stricter.** If both grader models fail, the check is `ungraded`. The evidence stays as the searches left it, so fallback passages reach generate unscored, as in pipeline mode and task 6b.8. There is no retry and nothing is reported missing. A grade needs loop time, like a turn: without it, or when the loop's own cap stops the call, the loop stops at that cap and goes through best-effort (ADR 0066), then the check once more, ungraded. The question's own caps and a cancel still stop the question.
6. **Missing, in code's words.** A sub-question still failing after its retries gets one gap line naming the scope's companies and periods (ADR 0064's rule). Generate states it, so the answer is partial, or refused when nothing else is supported. After a cap, best-effort's lines stand alone.
7. **`recursion_limit`:** the worst case gains one step (the check after best-effort): 2 × 6 turns + restart + best-effort + check + input = 16, with ADR 0066's margin of 2. A text-ending turn goes to the check in place of the tools, so a retry adds no step the turn cap doesn't already count.
8. **The agent's own cutoff and floor** (ADR 0055 decision 8): `evals.answer --agent --no-judge` on the development set and the probes' tuning half records each research search's top 5 and the gold sources its target covers. `evals.rerank_eval --agent` applies ADR 0055's rule unchanged. Each search is one unit, retries included. A gold source past rank 5 counts as not reranked, since a search keeps nothing past its top 5. The values replace `rerank.MODE_CUTOFFS["agent"]` and `MODE_FLOORS["agent"]`; pipeline mode's are unchanged.

## Alternatives
- **A separate rewrite step run by code:** easier to switch off for the ablation, but it adds a role ADR 0061 didn't list and searches outside the loop's caps.
- **Per company × period checks now:** stricter, but they make false partials on comparison questions (decision 2).
- **Grade every passage, above the cutoff too:** a call per sub-question; ADR 0055 left it to 6b's ablation.
- **Drop everything ungraded when the grader fails:** stricter than 6b.8. A grader outage would then turn every fallback search into a refusal.

## Consequences
- **Trade-off of decision 2:** on the simple route one passing item passes the whole question. "Compare A and B" with only A's passage found, or a figure the question didn't ask for, passes with no retry, and naming B as missing is left to best-effort and generate. The planner's per-target sub-questions (6b.11) close this.
- The ablation of "evidence check + retry" (ADR 0060) needs a switch that sends a text ending straight to the end; it is built with the ablation.
- A loop that spent its turns before failing the check gets no retry, which is the cap's intent.
- A restart on the fallback model loses the retry note (the conversation restarts from its opening); the retry count is kept.
- The agent's cutoff units are correlated: one question gives several searches of one target.
- **Doubt review** (cycle 1, fresh context; 11 findings, 10 taken, 1 trade-off):
  - Taken: fallback passages past the grader's cap no longer stay unchecked; grades and seen chunk ids are kept per loop, so a rejected passage is neither new nor graded again; a loop cap or lack of time at the grade goes through best-effort; an ended turn with no text gets a placeholder before the note; a duplicate passage is graded where it first appears; band passages graded out are logged at stage `evidence`; the grader prompt no longer rejects a basis or an event filing the scope allows; no retry without a search left; every check's verdict is kept in the trace; tests for each branch.
  - Trade-off: decision 2 (above).
