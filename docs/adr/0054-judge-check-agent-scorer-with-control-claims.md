# ADR 0054: The AI judge is checked against a blind agent scorer, with control claims, before step 9's human check

Date: 2026-12-01 · Status: accepted (owner, 2026-12-01) · Task 6a.12

## Context
- Task 6a.12 checks the AI judge (Claude Sonnet 5.5, ADR 0044) before any answer-level score uses it: Cohen's kappa beside percent agreement against more than 10 hand-scored answers, the count fixed before scoring.
- A doubt review of the first design found that scoring only claims that survived verify leaves almost no unsupported claims, so a judge that always says "supported" would still agree about 95% of the time.
- Even with generate's claims before verify, a fact-check of batch 1 against the raw filings found 2 unsupported claims in 34 and no unneeded citations: too few for kappa to mean anything.
- The owner asked whether a person has to score. The usual practice is a person, ideally two (Zheng et al. 2023; ALCE; ARES), and an AI checking an AI is weaker because both can share blind spots.

## Decision
- **Who scores:** a fresh Claude Opus 5.5 agent per batch, a different model from the judge. It sees only the sheet, a blank score file and the scoring rules; it is not told about controls and lists every file it opened. The owner's choice for this task. **The human check stays at step 9** (SPEC §2 item 7, about 20 hand-scored answers).
- **Control claims:** each answer gains a swapped-source claim (a real claim's text with another claim's sources, expected unsupported) and an extra-source claim (one uncited source added, expected unneeded). Both are unmarked on the sheet and placed at seeded positions, with donors from the same filing where one exists. The report gives the control hit rates, and support on real claims alone, apart from the headline.
- **What is scored:** generate's claims before verify, for support and need; the published answer, for correctness.
- **Questions:** 12 per batch from the development set, drawn by a seeded rule (`CHECK_PLAN`); batch 2 shares no question with batch 1.
- **Use rule, fixed before scoring:** support kappa ≥ 0.6 with ≥ 85% agreement, and correctness kappa ≥ 0.6, each needing 5 or more items in its rarer class. Batch 2 decides where it has enough; otherwise batches 1 and 2 pooled. The rule was written down after batch 1, before batch 2's results.
- Kappa intervals come from resampling whole answers.

## Alternatives
- **The owner scores by hand (the task's wording):** the stronger reference, kept for step 9. Not chosen here for the owner's time.
- **The agent scores, the owner reviews its disagreements:** reviewers tend to accept what they are shown.
- **Score batch 2 without controls:** too few rare cases, again.
- **Ragas or DeepEval:** only if they beat the own prompt (SPEC §3). The own prompt met the bar, so neither was tried.

## Consequences
- Until step 9, the claim is "checked against an independent AI scorer and known-answer controls", not against people.
- The controls carry much of the support kappa; agreement on which real claims fail rests on few items. Results: `evals/results/README.md` (AI judge check).
- One instruction changed between batches (rounding, 1.85 → 1.9억원), after batch 1's disagreements; batch 2 was judged on the changed prompt.
