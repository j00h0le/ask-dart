# Step 6b spending plan

Date: 2026-12-02 · Task 6b.2 (ADR 0061) · Prices every planned 6b run against step 6b's limits (ADR 0061 decision 10: Anthropic $25 in December and $65 in January, Voyage up to $30 over the step, OpenAI $3). The repeat counts come from ADR 0060. Estimates, not measurements; re-priced three times (ADR 0061 decision 11). **Since ADR 0071 (2026-12-04) the Anthropic limit is one $90 total for the step: the month column is the original order, not a limit.**

## What's already spent
- **Anthropic, December so far:** about $12 from the spend the December run files record (`evals/results/2026-12-*`): pipeline $2.2, judge $10.1. Runs that don't record spend (rewrites, debugging, single questions) come on top. **The owner reads the console before 6b.3**, and its figure replaces this one.
- **Voyage:** rerank-3's first 200M tokens are free once per account, then $0.05 per million (https://docs.voyageai.com/docs/pricing, read 2026-12-02). Steps 4–6a used an unknown part of the free tokens; the console shows what's left.
- **OpenAI:** fallback only; no fallback fired in the checkpoint 6a runs.

## Assumptions
| Item | Value | Source |
|---|---|---|
| Pipeline, per question | $0.0013, 1.6 searches | measured, `2026-12-02T181330` (~250 searches for 158 questions) |
| Agent, simple route | $0.003, 2.4 searches | measured at 6b.8, `2026-12-03T162001` (30 Korean comparison and multi-year questions; was assumed $0.009, 3 searches) |
| Agent, complex route | $0.02, 8 searches | **assumed** |
| Agent on a mixed set | $0.0081, 4.1 searches | 70% simple, 30% complex (was $0.0123, 4.5 before re-price 1) |
| Judge, per judged answer | $0.0067 | measured, same run |
| Voyage, per search | 35,000 tokens | ADR 0048 |

Guard runs are judged, because confidently wrong needs the judge's verdicts (`evals/answer.py`). Reads whose metric is outcome or number run without it.

## The runs
| Month | Runs | Anthropic | Voyage tokens |
|---|---|---|---|
| Dec | 6b.3: retrieval target rows (3ps-rq, 6a-rr) and ADR 0055's cutoff rule rerun | $0 | 21M |
| Dec | 6b.3: 6a rerun, normal + oracle, judged | $1.9 | 8M |
| Dec | 6b.3a: two unjudged tries, then normal + oracle judged (pipeline mode) | $2.3 | 23M |
| Dec | 6b.8: four unjudged development tries, paired run on the 30, judged | $4.6 | 50M |
| Dec | Complex-route cost probe, 10 questions | $0.2 | 3M |
| | **December** | **$9.0** | **105M** |
| Jan | 6b.9: two agent cutoff runs, indicative read (outcome, unjudged) | $3.4 | 39M |
| Jan | Checkpoint 6b-B: agent run on the tuning questions, judged | $1.6 | 11M |
| Jan | 6b.11: three unjudged tries, a judged development run, indicative read | $7.2 | 80M |
| Jan | 6b.12, 6b.13, 6b.15: indicative reads, two per component | $4.2 | 45M |
| Jan | Checkpoint 6b-C: development + probe tuning, both modes, normal and oracle, judged | $6.9 | 30M |
| Jan | Checkpoint 6b, binding keep reads: six judged guard runs, 2 extra target runs per arm | $23.2 | 230M |
| Jan | Checkpoint 6b, A10: 5 runs × 30 per arm, plus a guard run each | $7.8 | 74M |
| Jan | Checkpoint 6b, oracle runs in both modes + the probe judging half | $3.8 | 3M |
| Jan | Checkpoint 6b: lead-following set, development half, both modes + pipeline oracle (6b.10a, added 2026-12-03) | $0.4 | 5M |
| Jan | 6b.10e: report facts, indicative reads on the 8 `ds002` questions, two at most (ADR 0068, added 2026-12-03) | $0.3 | 2M |
| Jan | Checkpoint 6b: report facts' binding read (ADR 0068) | $2.2 | 20M |
| | **January** | **$61.0** | **539M** |

- **December:** $9.0 against about $13 left, which leaves room for the runs that record no spend. 6b.9 and checkpoint 6b-B run in January for that reason.
- **January:** $61.0 against $65.
- **Voyage:** about 644M tokens over the step. With all 200M free tokens left, about 444M are paid ($22.20); with none left, $32.20. Step 6b's Voyage limit is $30, so with fewer than about 44M free tokens left the stop rule below fires before the last checkpoint runs.
- **Not in the table:**
  - ADR 0060's conditional runs: guard reruns, re-reads after drops, decision 4's extra baseline runs and decision 7's rounds;
  - 6b.16–6b.18 and step 7.

## Each run's own cap
`--max-spend` is set for each run at 1.5 times that run's own price (its share of its row), never the row's total. The $3 default would stop a judged agent run over the whole set (about 158 × $0.019).

## Rules
- **Re-priced** after 6b.8, after the complex-route probe, and after 6b.11, from the runs' recorded spend and searches.
- **Re-price 1, after 6b.8 (2026-12-03):** the simple route measured a third of its assumed cost, and its Voyage tokens per question matched pipeline mode's (2.16M vs 2.14M for 30 questions). The paired run cost $0.15 at the pipeline and $0.44 at the judge, far under the row's $4.6. The complex route stays assumed until its probe; the January rows that lean on the simple route (6b.9, checkpoint 6b-B) now look generous, not tight, so no row is cut and the stop rule doesn't fire.
- **Re-price 3, after 6b.11 (2026-12-04; stands in for re-price 2, the complex-route probe):** the complex route measured $0.0049 a question at the median and $0.0146 at p95, 2.5 times the simple route; the judged development run cost $1.16 in all against the row's $7.2. The rows left keep their counts and now look generous; nothing is cut, and the stop rule reads the step's $90 total (ADR 0071).
- **Stop rule:** the work stops for the owner as soon as the re-priced rows left for a month pass what's left of that month's limit. The same applies to Voyage's rows left against what's left of the step's $30. The cut order is fixed now:
  1. the indicative reads (unjudged, then dropped);
  2. the binding reads' extra target runs, from 2 to 1;
  3. moving checkpoint 6b's runs into the next month.
  
  A10's 5 runs are never cut.
- **Caches** (ADR 0061 decision 8) make a rerun with an unchanged answer free at the judge, and an unchanged pipeline search free at Voyage. The plan doesn't count on them.
- **Every run writes its spend per provider,** Voyage tokens included. This table's actual figures are filled in at each checkpoint.
