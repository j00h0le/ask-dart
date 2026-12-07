# ADR 0015: Evaluation on a frozen corpus snapshot, with ablations

Date: 2026-11-23 · Status: accepted (owner); ablations amended by ADR 0078 · Test set amended by ADR 0020 (writing rules, held-out set; written as 123 questions, 103 development + 20 held-out) and ADR 0024 (verbatim-quote sources, paired comparisons)

## Context
With one agentic system (ADR 0014) there is no v1-vs-v2 comparison to report. The corpus also rolls forward (ADR 0013), which would change the correct answers to a locked test set. The original ~80 questions spread over 6 types gave about 13 per type, too few to support claims about small differences. Recall@5 assumed one correct passage and a fixed k.

## Decision
- **Corpus snapshot:** evals run on a committed list of filing IDs plus an "as of" date for relative dates. Changing it needs the owner's OK and starts a new results series.
- **Test set:** about 100 questions, weighted toward comparison (~20) and multi-year (~15). Adds query-understanding, partial and recent-quarter types, each question with an expected outcome (answer / partial / refuse / clarify) and one or more source passages. About 15 English duplicates are scored separately.
- **Metrics:** query-understanding accuracy, passage recall@k per sub-question, number correctness after unit normalisation, faithfulness, outcome accuracy, cost and latency by route; counts and confidence intervals reported per type.
- **Judge model:** the AI judge is a different model from the answer model, so the system never grades its own work.
- **Ablations:** full system vs. one component off (planner/router, evidence check + retry, numbers tool, claim verification), by question type.
- The layer-by-layer retrieval table (keyword → + vector + RRF → + reranker) stays.

## Alternatives
- Evaluate against the live corpus: simpler, but scores drift as filings roll in.
- Keep ~80 questions evenly spread: cheaper per run, but too few to tell components apart.

## Consequences
- Each full run costs more (more questions, ablations), so full runs stay at checkpoints; CI runs a small subset.
- The headline metric becomes what each component adds, which is a stronger story than A vs. B.
