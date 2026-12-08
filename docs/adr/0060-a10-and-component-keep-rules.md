# ADR 0060: A10 and the component keep rules, fixed before any 6b result is read

Date: 2026-12-02 · Status: accepted (owner, 2026-12-02; task 6b.1); amended by 0078 (A10 is a reported comparison; its pass rule and the keep rules no longer apply) · Amends ADR 0035 (A10, and "each component kept only if it beats 6a"), SPEC §2

## Context
- ADR 0035 set A10: on comparison and multi-year questions the agent beats the 6a pipeline, paired, 95% interval above 0, and each 6b component is kept only if it beats 6a. It left open the measure, the repeats, the baseline's commit and what a miss leads to.
- On the 30 Korean comparison and multi-year development questions, 6a with the gold passages (oracle) scores under a tenth of a point above its normal runs (`evals/results/README.md`, checkpoint 6a). Two normal runs a commit apart moved 6 of the 30. If the agent's gain is mostly better evidence, it is about as large as one run's noise.
- The agent is tuned on the development set, so every score on it is in-sample. The probe judging half was read at 6a.14 (ADR 0055 decision 9) and is read once more at checkpoint 6b. The held-out set runs only at steps 7 and 9.

## Decision
1. **Measure:** `evals.compare --metric correct`: judge correctness (correct 1, partial 0.5, wrong 0), a refusal of an answerable question scored 0. Beside it, never instead: outcome, numbers (A5) and confidently wrong on the same questions. A missing verdict is re-judged once, then scored 0 for that run. Both arms use the same judge model and prompt (hashes checked) and 6b.3's cutoffs on the new chunks, kept per mode (ADR 0055 decision 8).
2. **Questions:** the 30 Korean comparison and multi-year development questions. The 4 English duplicates are reported apart and never count.
3. **Repeats: 5 runs per arm,** fixed now. A question's score is its mean over the runs. The bootstrap interval runs over the 30 per-question differences, and the verdict rests on it; the sign test is description. On 6a's noise, 5 runs detect a gain of 0.06 at 80% power, or about 0.10 if questions gain unevenly. That is close to the likely gain, so a working agent can still miss. If the agent's own run-to-run spread is wider, the report gives the detectable gain it implies, and a miss below it is reported as underpowered.
4. **Baseline:** pipeline mode (task 6b.7) on the **same commit** as the agent runs. Shared-node changes (understand, generate, verify) reach both modes. Pipeline mode at that commit is also paired against 6b.3's 6a rerun. If that interval's lower bound is below −0.03 (ADR 0041's bound), A10 must also pass against pipeline mode on 6b.3's commit, run 5 times.
5. **Order at checkpoint 6b:** the binding keep reads first (decision 8). Failing components are dropped one at a time, the weakest first, and the rest of the failures are re-read on the smaller agent (two overlapping tools can each look useless alone). Then A10 is read on that agent with fresh runs. A10 passes when the 95% interval of agent minus pipeline is above 0, labelled **in-sample**. Earlier reads on these questions (6b.8, 6b.11, the indicative keep reads) are tuning and are listed in the report.
6. **Oracle:** `search_filings` returns the question's gold chunks, as in pipeline oracle. The browsing tools (`list_*`, `read_section`, `get_table`) are limited to the gold sources' filings, and every fetch is logged. Oracle runs split misses into search vs. the rest. A10 is never read on them.
7. **On a miss:**
   - With a point estimate above 0, the gain is "not shown". A10 stays missed: no further runs reopen it. No simplification follows; the owner decides only which mode step 7 ships.
   - With a point estimate at or below 0, up to two rounds follow, each read with a 99% interval. Round 1 drops loop ask-back, `get_table` and the section tools. Round 2 also drops the router and planner, leaving the simple-route agent. A round whose agent is unchanged by the keep reads' drops is skipped. Three one-sided looks give a false-pass chance of about 0.035, somewhat more with the tuning reads.
   - If round 2 misses, plain pipeline mode is the default for step 7. The owner decides, recorded in an ADR, and A10 is reported as missed with its reason.
8. **Component keep rule:** router + planner, evidence check + retry, section tools, `get_table` and its labelled render, loop ask-back, and report facts if adopted.
   - During 6b each is read against the agent without it at that point: indicative, at most two reads, 1 run per arm on its target questions.
   - The **binding** read is leave-one-out from the full agent at checkpoint 6b, on its target questions. Those runs also give step 9's ablation rows.

   | Component | Target questions | Metric |
   |---|---|---|
   | Router + planner | the 30 of decision 2 | correct |
   | Evidence check + retry | Korean development questions expecting answer or partial | outcome |
   | Section tools | Korean text, partial and event development questions | correct |
   | `get_table` + labelled render (vs. the plain table) | Korean development questions with gold figures | number |
   | Loop ask-back | clarify questions: development and probe tuning half | outcome |
   | Report facts (6b.10) | Korean development questions tagged `ds002` | correct |

   - It stays when its mean gain is at least 0.02, the interval's lower bound is at or above −0.03 (ADR 0041's bound), and the guards hold.
   - On 6a's noise, a component that does nothing passes about one time in six. This is an exception to `evals/README.md` reading rule 1: a strict test per component can't be powered here.
   - Target sets under 15 questions are read by counts: at least 2 better and none worse, where better or worse is a per-question mean difference of at least 1/3.
9. **Guards** (every binding read and A10; Korean development set plus probe tuning half):
   - A3 refusals and A4 false refusals each worse by at most 2 questions, counted as summed per-question means.
   - Confidently wrong rises by at most 1, counted the same way.
   - Cost p95 within A9 ($0.01, ADR 0057) unless 6b.2 changes it with the owner's OK before any agent run. Questions stopped by a cap in code (time, cost, steps) rise by at most 2, since the caps keep p95 under them by construction.
   - A failed guard is rerun once with a fixed single run, and the guard is decided on the pooled mean.
   - A SPEC §2 target that was met may not become missed.
   - At checkpoint 6b the final agent also meets these bounds against 6b.3's 6a rerun, so drift can't add up read by read.
   - A guard still failing after that fails the read.
10. **Run counts:** these are the answers 6b.2 prices.
    - Each binding read: 1 run per arm over the guard set, plus 2 more on the target questions.
    - A10: 5 per arm on the 30, plus 1 run per arm over the guard set.
    - 6b.2 prices these before the owner accepts this ADR. If they don't fit, the cuts are made here before any read, in this order: the indicative reads, then the binding reads' extra target runs from 2 to 1. A10's 5 runs are cut last.
11. **Before checkpoint 6b, only the development set and the probe tuning half are read.** No keep read runs the judging half or the held-out set.
12. **Out of sample:** step 7's held-out run answers its comparison and multi-year questions (about five) in both modes on one commit. The paired difference is reported as description, whichever way it falls; the owner decides what follows. Pipeline mode stays in the code for that run and for step 9.

## Alternatives
- **Outcome alone:** misses a wrong figure inside an answer. **A second, outcome gate:** two gates on 30 questions double the false misses.
- **Three runs per arm:** the detectable gain (0.08–0.11) would exceed the likely gain.
- **Components against 6a:** mixes each with the research loop; that comparison is A10's.
- **A strict interval above 0 per component:** almost nothing would stay, whatever its value.
- **Report facts read on the questions 6b.3 missed:** they would improve on a rerun by chance alone.

## Consequences
- `evals.compare` gains several runs per arm and a 99% interval (task 6b.7).
- A10 is weak evidence by design: in-sample, 30 questions, an AI judge. Step 7's held-out pair and step 9's human check are what an outside reader should weigh.
- About one useless component in six survives; step 9's ablations show each one's cost beside its gain.
- **Doubt review** (three fresh-context cycles, 34 findings, before any agent code): the review fixed A10 at 5 runs instead of 3 or a count chosen after seeing agent runs. It ordered the keep reads before A10, fixed the simplification order and made pipeline mode the owner's fallback. It added the 99% interval for later rounds, the cumulative and absolute guards, and the baseline-drop check. It limited the oracle's browsing to gold filings, chose the report-facts set by content rather than by 6a's misses, corrected the false-keep rate (the first draft's rule kept a useless component about 4 times in 10), and the false-pass rate (one-sided). The third cycle added the rule that a missed A10 stays missed. It also made failing components drop one at a time and replaced the latency guard, which could never fail, with counts of cap hits.
