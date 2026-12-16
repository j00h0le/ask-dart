# ADR 0080: The portfolio first, on the local stack, with a small final scoring

Date: 2026-12-08 · Status: accepted (owner, 2026-12-08) · Amends ADR 0020 (when the held-out set is scored), 0078 (decision 9's ablations), 0079 (decisions 7 and 9: the second read)

## Context
- The UI for both pipelines runs locally (checkpoint 7b). What was left of step 7 was hosting, which costs money every month and needs its own decisions (database, where the embedding model runs, visitors' data). The portfolio pieces don't need it.
- The scoring still planned came to about $25: two full runs of both pipelines, a second research run and two ablations. Most of it buys precision.
- v2 changed after its last full run (checkpoint 6b's review fixes, L.17). v1's answers did not: since `3ade520` it gained only a report-only hook (U.10) and a guard against damaged cache files.

## Decision
1. **Order:** step 9 (the comparison write-up and the portfolio deliverables) comes next, on the local stack. Hosting, the rest of step 7, and the CI eval gate, step 8, come after it as a later, hosted version. Steps keep their numbers.
2. **The final scoring,** about $6, on one frozen commit:
   - v2 once on the development and probe sets (143 questions), without Ragas, read against v1's saved checkpoint 6b run.
   - v1 and v2 once each on the held-out set (20), with Ragas. This is the held-out set's only run before hosting.
   - About 20 saved answers scored by hand by the owner, against the AI judge's verdicts. No new runs.
3. **Dropped:** every repeat run, the research set's second read included; v2's ablations; new Ragas scores on the 143; scoring the reports again.
4. **Answer code freezes before the first of these runs.** Nothing is tuned on the held-out results. A fix made because of them is written up as a failure and its fix, and the scores stay as measured.
5. **v1's saved outcomes are rescored** in code under L.17's rule (an expected refusal may be a partial) before they are paired with v2's new run.
6. **The eval gate waits for a hosted database,** since GitHub can't reach the local one. Until then the same evals are run by hand, and CI keeps running tests, lint and scans.
7. **Before the repo is made public** (the owner's call): a check for secrets and personal details, files and history. The full security pass and `/ship` stay with hosting.

## Limits the write-up states
- One run each, so run-to-run noise isn't measured: small differences are not read as real.
- v1's and v2's scores on the 143 come from different commits and days.
- Ragas on the 143 and the report scores describe v2 before its last changes, and are labelled so.
- No claim about how much each part of v2 contributes.
- Times are from the owner's machine. The targets on the deployed setup (S5's reranking, A8) stay open.
- No live link: the demo is a video, screenshots and the instructions to run it.

## Alternatives
- **The full plan (about $25):** measures noise and what v2's parts contribute; more than the portfolio needs.
- **Only the held-out set and the hand check (about $1):** the main table would describe an older v2 than the one in the repo.
- **Hosting first:** a live link is the stronger demo, but it holds up everything else.
