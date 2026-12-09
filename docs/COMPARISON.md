# v1 and v2 compared

Ask DART answers questions about Korean company filings in two ways, built on the same filings, chunks, search and reranker (ADR 0078):

- **v1, a fixed pipeline:** the same steps in the same order every time. Understand the question, run one search per company × period, write an answer that cites every claim, then check the claims and numbers. It runs on Claude Haiku 5.5.
- **v2, an agent:** one model that picks its own searches and tools from five, with step, time and cost limits in code and a code check on every citation and number. It runs on Claude Sonnet 5.5. v2 also writes reports, which v1 can't.

This page reads the final scores (build step 9, ADR 0080). **No winner is declared:** the two cost very different amounts, and the right one depends on the job. Every number here is copied from [`evals/results/README.md`](../evals/results/README.md), which is their one home. This page is refreshed only at checkpoints.

## The short version

- **v2 got more answers and figures right on every question set:** the development and probe questions (143), the 20 held-out questions nobody tuned on, and the 24 multi-step research questions.
- **v1 costs about a twentieth as much.** At the median, a question costs $0.0013 with v1 and $0.028 with v2.
- **Both decline what the filings can't answer.** Each declined all 19 such questions, v1 by refusing, v2 more often with a partial answer that says what's missing.
- **The AI judge (Ragas answer accuracy) leans the other way where both answered the held-out questions.** A check by hand found this judge stricter than a person for both pipelines alike, so it doesn't explain the gap, and the sample is too small to settle it.

## How it was measured

- **The questions:** a locked test set written blind to the system (ADR 0020): 103 development questions, 20 held out until this step, and 40 probes of refusals and ask-backs ([`evals/README.md`](../evals/README.md)). The research set (24) and the report set (8) were written later for multi-step work and reports.
- **Scored by code:** whether the outcome was right (an answer, a partial answer, a refusal or an ask-back, against the expected one), and whether the figures the question asked for match the filing after units are converted. Plus Ragas, an AI judge, on the held-out answers.
- **One run each,** paired on the same questions, with 95% bootstrap intervals on the differences.
- **What was frozen:** the answer code at `196e2aa` before any final run. Nothing was tuned on these results.

## By question type: the development and probe questions (143)

v1's run is from checkpoint 6b (`1653275`), v2's from the final scoring (`dfba2d5`). Differences are v2 − v1.

| Group (n) | Outcome right, v1 → v2 | Difference | Asked figures right, v1 → v2 | Difference | Seconds p50 | Cost p50 |
|---|---|---|---|---|---|---|
| Lookups (38) | 25 → 36 | +0.29 [+0.16, +0.45] | 24 → 29 of 30 | +0.17 [+0.03, +0.30] | 11.0 → 8.2 | $0.0014 → $0.029 |
| Comparisons (19) | 16 → 18 | +0.11 [−0.11, +0.32] | 17 → 16 of 17 | −0.06 [−0.18, +0.00] | 14.3 → 10.7 | $0.0019 → $0.028 |
| Multi-year (15) | 11 → 14 | +0.20 [−0.07, +0.47] | 7 → 8 of 8 | +0.12 [+0.00, +0.38] | 16.8 → 12.0 | $0.0025 → $0.043 |
| Events (9) | 5 → 8 | +0.33 [+0.00, +0.67] | 3 → 7 of 7 | +0.57 [+0.29, +0.86] | 12.1 → 12.0 | $0.0016 → $0.046 |
| Refusals and ask-backs (26) | 26 → 25 | −0.04 [−0.12, +0.00] | – | – | 1.3 → 6.5 | $0.0001 → $0.016 |
| The rest (36) | 27 → 33 | +0.17 [+0.00, +0.33] | 22 → 26 of 32 | +0.12 [−0.06, +0.31] | 10.1 → 6.2 | $0.0010 → $0.017 |
| **All (143)** | **110 → 134** | **+0.17 [+0.08, +0.25]** | **73 → 86 of 94** | **+0.14 [+0.04, +0.23]** | 11.0 → 7.8 | $0.0013 → $0.028 |

- **v2's lead is clearest on lookups and events.** For comparisons and multi-year questions, the intervals include no difference.
- **On refusals and ask-backs the two are level within noise.** v1 refuses outright and fast (1.3 s); v2 takes longer and often gives a partial answer that says what's missing. It missed one ask-back: asked about "LG", it compared both LG companies instead of asking which one.
- **v2 is faster at the median on most groups,** though it makes more calls. These times are from the owner's machine.

## Questions nobody tuned on: the held-out set

| | Outcome right, v1 → v2 | Difference | Asked figures right, v1 → v2 | Difference | Seconds p50 | Cost p50 |
|---|---|---|---|---|---|---|
| Development (103) | 79 → 97 | +0.17 [+0.09, +0.27] | 63 → 72 of 77 | +0.12 [+0.03, +0.21] | 12.3 → 8.3 | $0.0014 → $0.028 |
| Held-out (20) | 14 → 20 | +0.30 [+0.10, +0.50] | 11 → 16 of 18 | +0.28 [+0.11, +0.50] | 10.0 → 10.0 | $0.0009 → $0.029 |

- **v2 held its level on new questions; v1 dropped,** most on figures. v1 refused four questions it should have answered: twice when no passage cleared its score cutoff, once on a short company name it didn't know ("현백"), and once on a question it called out of scope. With 20 questions, v1's drop could be chance.
- The two are never merged (ADR 0020), and the held-out groups by type are too small to read.

**Ragas on the 15 held-out questions both answered:**

| Metric | v1 | v2 | Difference |
|---|---|---|---|
| Answer accuracy | 0.80 | 0.70 | −0.10 [−0.20, −0.02] |
| Agent goal accuracy | 0.60 | 0.87 | +0.27 [+0.00, +0.53] |
| Faithfulness | 0.91 | 0.83 | −0.09 [−0.17, −0.01] |
| Context precision | 0.77 | 0.54 | −0.24 [−0.41, −0.06] |

Faithfulness (claims supported by their sources) misses its 95% target for both (A2, [SPEC §2](../SPEC.md)).

## Checking the AI judge by hand

The owner marked 20 saved answers right, partly or wrong, without knowing which pipeline wrote them or what the judge said. The judge agreed on 9 of 20: 5 of 10 for v1, 4 of 10 for v2. **In all 11 disagreements the judge was stricter than the owner,** and the owner marked none wrong. The three biggest gaps were long answers that add facts the gold answer lacks. So answer accuracy reads low on both pipelines, about equally, and a 20-answer sample can't say whether it is harder on v2.

## Multi-step questions and reports

- **The research set** (24 questions that need several steps; run at `24b0e3d`): v2 got 22 outcomes right and v1 5 (+0.71 [+0.54, +0.88]), and 23 of 23 asked figures against v1's 12. v1 is limited to six searches a question, which a grid of three companies over three years exceeds, but on the 17 questions the limit didn't touch v2 still led. Cost at the median: $0.0026 against $0.052.
- **v2's reports** (8 requests): every gold figure was stated (40 of 40), and every cited passage was stored. After two fixes made on these same eight, all eight had the expected outcome and the request's language. Those fixes were made by reading these reports, so this shows the two problems are gone, not how v2 does on new requests.

## The staged agent

An earlier agent, a LangGraph graph with a planning step, was measured once before v2 replaced it (its code stays, since v1 and v2 share many of its modules). On the 123 questions all three answered: outcome right 91 (staged agent), 95 (v1), 104 (v2 at checkpoint 6b). It was slower than both (15.3 s p50) and cost about twice v1. It ran on an uncommitted tree, so it isn't a paired read.

## How each one fails

Every miss in the final runs was read against the filing (32 misses on 22 questions): 17 real, 10 right answers that the label or scorer marked wrong, 4 that turn on a rule, 1 mixed. The worst:

**v2**
- **Its own number check cut a right answer.** It wrote "61.72% [id](보통주 …)", and the check took the id followed by "(" for a link and skipped it, so the cited figure looked uncited and was cut. The answer that was left gives no figure.
- **It called two years missing that are on file.** Each annual report also prints the two years before it, and v2 didn't look there.
- **It answered "last year" from the year before,** using the 2024 report when the 2025 report was there.

**v1**
- **Its checking model got a unit wrong** (649,307백만원 is 6,493억원, not 64,930억원) and dropped a right sentence. The same slip happened at checkpoint 6b.
- **It refused a question built on a false claim** ("why did LIG make a loss?": it made a profit) because no passage cleared its score cutoff, where it could have corrected the premise.
- **It didn't know a common short name,** "현백" for 현대백화점.

The pattern: **v1 fails by being too cautious,** refusing or cutting when a check or cutoff trips. **v2 fails by being too sure of a step,** a wrong period or a missed table, or by its own check cutting what it wrote. v2's three are fixed after this step, unscored (task 9.11). v1 stays as it is, as the baseline.

## Limits

- **One run each,** so run-to-run noise isn't measured, and small differences aren't read as real.
- **On the 143, v1 and v2 come from different commits and days.** v2's last fixes came from reading its misses on these same questions, so that score may flatter it. The held-out set is the check on that.
- **No Ragas on the 143 for today's v2,** and the report scores describe v2 before its last changes. The research run's v2 is today's in effect: the only later change is a hint that no stored filing triggers.
- **The scorer checks figures, not which year or company they're given for.** A partial answer that wrongly states the asked figure would still count as declining correctly.
- **Different models:** some of the gap may come from Sonnet against Haiku, not the design. Nothing here says how much each part of v2 contributes.
- **Times are from the owner's machine,** with some reranking cached. The latency targets on a deployed setup are still open (A8).

## Reflections

The owner's own view, in their words. The measured comparison above declares no winner; this section is opinion.

**What surprised me most.** How much more effective an agentic pipeline is for questions the model has yet to be trained on. Also the price difference.

**Which I'd give a real user.** I would give most users v2, rather than v1. The scores speak for themselves. Most people would want to do research and report work, rather than just quick Q&As. That's what v2 is good at, and where v1 falls short. And the price is worth the upgrade for those people.

**What I'd do differently.** I would try loosening up on the v1 pipeline's walls, with less time spent on tuning it based on its own eval. This caused us to basically tune a pipeline that only worked for a certain set of questions.

**What building with an AI coding agent taught me.** I learnt a lot about RAG, and its ins and outs. I feel like the development process was a bit clunky and slow in many ways, due to a lot of testing and lots of evaluations. I did have to step in a couple of times and keep the development process lean where speed and trust outweighed rigorous checks. I definitely had to steer us towards outcomes and goals, rather than trying to perfect every part before moving on to the next.
