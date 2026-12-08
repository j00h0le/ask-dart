# ADR 0044: Models per role and spend caps: Claude Haiku 5.5 answers, Claude Sonnet 5.5 judges, OpenAI gpt-5-mini is the pipeline's fallback, under a $30 monthly limit

Date: 2026-11-28 · Status: accepted (owner, 2026-11-28); decision 5's retries amended by 0046; decision 9's A9 target amended by 0057; roles, caps and step 6b's limits amended by 0061 · Build step 6a, task 6a.0 · Sets what ADR 0029 left to step 6a (models, fallbacks, limits) · Amends SPEC §3 (LLM row), §2 (A9)

## Context
- Step 6a calls a model in four roles: understand (query form + report-term queries), generate (answer citing source ids), verify (each claim against its passage), judge (eval only; never the answer model, SPEC §12.3). ADR 0029: a timeout, limited retries and a fallback per role, preferably from another provider, fallbacks counted.
- The owner set the monthly limit at **$30** for all paid APIs and is open to a second provider (2026-11-28).
- Prices per million tokens, input / output (2026-11-28: the `claude-api` skill's model table; OpenAI's pricing page): Haiku 5.5 $0.10 / $0.50; Sonnet 5.5 $2 / $10; Opus 5.5 $4 / $20; `gpt-5-mini` $0.25 / $2.00. Thinking tokens bill as output; Haiku 5.5 and Sonnet 5.5 think by default.
- Task 4.9: Haiku 5.5 wrote report-term queries as well as Opus 5.5 at about 2% of the cost (`evals/results/README.md`, rows 2ps-rq and 2ps-rq-opus).
- Estimate per question (about three sub-questions of five passages), visible output + thinking: understand 1.5k in / 0.4k + 0.3k out; generate 10k / 1k + 1.5k; verify 11k / 0.6k + 1k; judge 11k / 0.5k + 1k at low effort (2k at medium). A full answer run is about 140 questions (103 development + ~35 probes). Estimates only: task 6a.1's first 10-question run measures the real figures and resets the caps below.

| Answer roles | Judge | Per question | Full run (140) |
|---|---|---|---|
| Haiku 5.5 | gpt-5-mini | ~$0.012 | ~$1.70 |
| **Haiku 5.5** | **Sonnet 5.5 (low effort)** | **~$0.04** | **~$5.60** |
| Sonnet 5.5 | Opus 5.5 | ~$0.17 | ~$24 |
| Opus 5.5 | Sonnet 5.5 | ~$0.23 | ~$32 |

## Decision
1. **Understand, generate, verify: Claude Haiku 5.5**, effort `low` for understand, `medium` for generate and verify. Verify checks Haiku's claims with Haiku: a cost choice, not independence. The judge supplies the independent read, and the step 9 ablations measure verify. A stronger answer model is a later measured upgrade (paired run), not a default.
2. **Judge: Claude Sonnet 5.5 at effort `low`.** It is stronger than, and different from, the model it grades, and every later comparison (6b vs. 6a, the ablations) reads its scores. **No fallback**: a failed verdict is marked unscored and re-judged later, and a run with unscored items is not compared until they're filled, so two judges never mix in one comparison. Task 6a.12 checks it on 10 hand-scored answers before use; SPEC §2 item 7's ~20-answer check stays at step 9.
3. **Fallback for understand, generate and verify: OpenAI `gpt-5-mini`**, after the primary's retries fail, on a refusal (Haiku 5.5 has no server-side fallback), or in an Anthropic outage. Fallback calls are counted per role on every run (verify fallbacks apart, since then one model checks its own answer). The judge never grades a `gpt-5-mini` answer with `gpt-5-mini`; it is always Sonnet.
4. **Errors that stop instead of falling back:** billing, credit and spending-limit errors (and authentication errors) stop the question or the run, saved as partial. They are never a reason to switch to the fallback. A missing key fails at startup.
5. **Deadlines per role, retries included:** understand 10 s, generate 25 s, verify 20 s; the SDK retries (`max_retries=2`, up to three tries) only on 429, 5xx and dropped connections, and only inside that deadline, leaving time for the fallback. The judge runs outside the per-question cap with a 90 s deadline.
6. **Caps, each a stop:** per question $0.15 and 60 s; per eval run $8 by default (`--max-spend`), saved as partial when reached; per month **$30 split across providers as hard limits in their consoles, set by the owner: Anthropic $25, OpenAI $3, Voyage $2** (Voyage's free allowance covers the runs so far; its limit, if the console offers one, is the backstop). Every run writes its spend per provider to its result file.
7. **Structured outputs:** each schema stays in the subset both providers enforce (every field required, no extra fields, no unsupported keywords), tested against recorded responses from both.
8. **Versions:** model ids, effort and prices live in one settings file the run record copies; OpenAI is pinned to a dated snapshot; every result also records the model the API reports serving.
9. **A9 target (draft): average cost ≤ $0.05 per question on the full run**, confirmed or moved at checkpoint 6a.

## Alternatives
- **gpt-5-mini as the judge (~$1.70 a run).** Cheapest, but a mini model grading claims would be the weakest link in every later score.
- **Sonnet or Opus for the answer roles (~$24–32 a run).** One full run would use the month. Revisit with a paired run if A2 or A5 miss at checkpoint 6a.
- **Sonnet 5.5 as the fallback (one provider).** One SDK and bill, but no cover for an Anthropic outage; ADR 0029 prefers another provider.
- **Google Gemini Flash as the second provider.** Promotional rates ending 2026-12-31 would change the cost mid-step.

## Consequences
- New dependencies with the owner's OK: `openai` (main); `anthropic` moves from the `llm` group to main. Keys `ANTHROPIC_API_KEY` and `OPENAI_API_KEY` in `.env`, empty in `.env.example`.
- About three full runs a month beside development runs. 6b's router and research loop add calls, so 6b's ADR revisits the caps.
- One fallback provider covers three roles; an OpenAI outage during an Anthropic outage leaves the pipeline to refuse, as ADR 0029 says. The judge has no cover by design.

## Outcome

- Task 6a.12 (2026-12-01): the judge passed its check before use, scored against blind agent scorers rather than by hand at the owner's choice, with control claims added (ADR 0054); results in `evals/results/README.md` (AI judge check).
- Task 6a.14 (2026-12-01), the first 10-question answer run (`evals/results/2026-12-01T160055_answer_development.json`): the pipeline cost $0.0016 a question on average, $0.0038 at most, and the judge $0.0065 an answer, about a fifth of the estimate; no fallback, 21 s at most. Caps reset by the rule in `backend/llm/settings.py`: $0.04 a question, $3 a run; 60 s kept.
