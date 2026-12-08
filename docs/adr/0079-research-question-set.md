# ADR 0079: A 24-question research set, and few repeat runs

Date: 2026-12-08 · Status: accepted (owner, 2026-12-08); the set was locked the same day · Tasks L.18, L.19 · Relates to ADR 0020, 0024, 0060, 0078 · Replaces the idea behind ADR 0069 · Amended by ADR 0080 (no second read)

## Context
- The development set asks mostly one-step questions, and its comparisons split into one search per company × period, which v1 does in code. It says little about research: several companies over several years, or a second step that depends on what the first one found.
- The owner expects v2 to lead clearly there. A set written to show that would prove nothing, so its rules are fixed here before any question exists.
- Checkpoint 6b has one run per pipeline, so run-to-run noise isn't measured.

## Decision
1. **24 Korean questions, four types of six** (`evals/research_set.jsonl`, the test set's format, `set: research`):
   - `grid`: the same figure for several companies over several years. Every company and year is named, so it is v1's own pattern: the set's control.
   - `find_explain`: work out which company or year fits a condition, then report something only about that one.
   - `what_why`: a change in one company's figures and the reason its own filings give.
   - `event_trace`: a decision in an event filing, and what a later regular report says came of it.
2. **One question of each type is `partial`:** part of it can't be answered from the corpus. Answering everything isn't rewarded.
3. **Written from the filings only,** by plain SQL and text search on the stored text, never our search, either pipeline or their answers. No question repeats a development, probe, notes or report question's company and topic.
4. **Membership:** gold sources from at least two filings. The question reads like something a person would ask, and doesn't name the section that holds the answer. A company is in at most four questions.
5. **One right answer:** a ranking's winner stays the winner under rounding, and on both statement bases unless the question names one; a reason is stated in the filing, not inferred; a figure a later report restated follows `evals/README.md` writing rule 3.
6. **Vetting, every question:** each quote found in its filing by code; each figure recomputed by code from the quoted text, and checked against DART's structured data where that holds it; each `partial` gap searched for across the corpus; each question read again against rules 3–5. Then the owner checks and locks it.
7. **Reads:** v1 and v2 once each after L.17, and again in checkpoint 9's final run. Headline: outcome and asked figures, v2 minus v1, paired with 95% intervals; Ragas answer accuracy, cost and time beside them. Types are description (six questions each). Reported whichever way it falls, apart from the development and held-out scores, never merged.
8. **Nothing is tuned on it,** L.17 included, and no question is dropped or edited after the first run because of how a pipeline did.
9. **Repeat runs stay minimal:** no run is made only as a repeat. Checkpoints 7 and 9 already run both pipelines in full; with the answer code unchanged between them, they are the two runs per pipeline. If it changed, checkpoint 9's runs are done twice, only for the pipeline that changed, on the owner's OK of the cost.

## Limits
- The writer (Claude, in the build conversation) had read both pipelines' checkpoint 6b misses, so the set isn't blind as the held-out set is. Rules fixed first and the `grid` control limit that; they don't remove it.
- `grid` turned out not to be a control (task L.19): v1 makes at most 6 searches a question, and most grids need 9. The set stays as locked; results: `evals/results/README.md`.
- 24 questions show only a large difference. Two runs show roughly how far a score moves, not a precise variance.

## Alternatives
- **Only questions an agent should win:** would show the expected result by construction.
- **Three or more runs of everything:** v2's full run is the costliest part of the evals, and repeats don't add questions, which is where most of the uncertainty is.
