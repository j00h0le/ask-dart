# Evals

The locked test set, the frozen corpus snapshot, and the scripts that score search (later the
whole agent) against them. SPEC §12 is the design; this file holds the rules for writing the
test set and for reading its scores. **These rules were written before any question or score
existed** (ADR 0020, 0024), so neither can be bent to fit the numbers.

| File | What |
|---|---|
| `testset.jsonl` | The test set: one question per line, format in `testset.py` (task 3.4) |
| `corpus_snapshot.json` | The 486 filings every eval runs on, as of 2026-11-25 (ADR 0015, 0030) |
| `probes.jsonl` | The probe set: 40 refuse / clarify / correct probes and answerable look-alikes, split tuning / judging (task 6a.2a, ADR 0047) |
| `notes_set.jsonl` | The notes diagnostic set: 15 questions answered in the financial statement notes (task 6a.2b, ADR 0037) |
| `report_set.jsonl` | The report set: 8 requests for v2's reports with gold figures from DART's stored statements (task L.10), scored by `lean_reports.py` |
| `research_set.jsonl` | The research set: 24 multi-step questions (task L.18, ADR 0079), read apart from every other set |
| `context_figures.json` | Gold figures a question didn't ask for, left out of A5 (task 6a.20, ADR 0057); its rule is written in the file |
| `templates.md` | The question templates per type, approved by the owner before drafting |
| `sample_questions.jsonl` | Three smoke-test questions for the harness. Not part of the test set |
| `results/` | One dated JSON per run, recording what produced it (SPEC §12.5) |

```bash
uv run python -m evals.run                    # development set
uv run python -m evals.run --periods          # same, search also limited to the expected periods
uv run python -m evals.run --periods --split  # one search per company × period: the targets row (ADR 0034)
uv run --group embed python -m evals.run --layer vector --periods --split --companies 005930,214150,105560
                                              # vector search, scored on the embedded companies' questions
uv run --group embed python -m evals.run --layer hybrid --periods --split --companies 005930,214150,105560
                                              # keyword + vector merged by RRF (task 4.5)
uv run --group embed python -m evals.run --layer hybrid --periods --split --scan exact --variant labels
                                              # a table-text variant (task 4.8: full | labels | no-notes)
uv run python -m evals.rewrite [--model claude-haiku-5-5]
                                              # task 4.9: cache 1-3 report-term queries per development
                                              # question (needs ANTHROPIC_API_KEY; $5 cap by default)
uv run --group embed python -m evals.run --layer hybrid --periods --split --rewrites evals/rewrites/claude-opus-5-5.rw-1.jsonl [--with-question]
                                              # search each cached query (and the question), merged by RRF
uv run --group embed python -m evals.run --layer hybrid --periods --split --rerank [--rerank-depth 100] [--rewrites <file> --with-question]
                                              # task 5.2: Voyage rerank-3 reorders each pool's top 50 against
                                              # the question text (needs VOYAGE_API_KEY); adds R@100 and
                                              # rerank latency; a failed call is retried (--rerank-retries,
                                              # default 3, eval only), then keeps the pool order, counted
uv run python -m evals.compare A.json B.json  # paired comparison, B minus A
uv run python -m evals.compare A.json B.json --language ko  # Korean questions only (en: the English ones)
uv run python -m evals.compare --a A1.json A2.json --b B1.json B2.json --metric correct  # several answer
                                              # runs per arm, ADR 0060 (options: docs/COMMANDS.md)
```

Every run first checks that each test-set quote is still in its stored filing and stops if one
is missing (the quote guard); `uv run pytest -m integration tests/test_testset_quotes.py` runs the
same check after a parser or chunker change.

## The lock

The test set, the snapshot, the probe set, the notes set, the report set and the research set are **locked**. Any edit to any of them (a question, an answer, a
quote, a filing) needs the owner's OK, with the reason recorded in the commit message and in the
change log below. Never edit them to make scores look better: fix the system, and log the failure
for the write-up. A new snapshot starts a new results series. The floor guard flags any changed
or removed line in any of them (`locked-eval-edited`).

### Change log

| Date | File | Change | Reason | Owner's OK |
|---|---|---|---|---|
| 2026-11-30 | `probes.jsonl` | Created: 40 probes (ADR 0047) | Refusal and ask-back scoring (A3, 6a.3, 6a.13) | Yes, every expected outcome checked, 2026-11-30 |
| 2026-11-30 | `notes_set.jsonl` | Created: 15 notes questions (ADR 0047) | Notes diagnostic for `get_facts` (ADR 0037) | Yes, every answer checked, 2026-11-30 |
| 2026-12-02 | `context_figures.json` (new; locked files unchanged) | 13 questions' context figures, held-out included (ADR 0057) | A5 counted figures the questions didn't ask for; labelled under a written rule, checked by a fresh reviewer, 3 rescuing labels reverted | Yes, 2026-12-02 |
| 2026-12-07 | `report_set.jsonl` | Created: 8 report requests, 40 gold figures (task L.10) | Scoring v2's reports; written and locked before any of them was run | Yes, 2026-12-07 |
| 2026-12-08 | `research_set.jsonl` | Created: 24 research questions, 92 gold figures (task L.18, ADR 0079) | Comparing v1 and v2 on multi-step questions; locked before either ran on it | Yes, 2026-12-08 |

## Writing rules (ADR 0020, 0024)

1. **Blind to the system.** Questions come from each report's table of contents (사업보고서
   sections I–XII, event filing titles) and from the templates in `templates.md`, **before any
   search runs on them**. Nobody looks at what our search returns while writing.
2. **Answers and sources come from the filing,** read in DART's viewer or the parsed report, and
   from the `financials` table for numbers. Never from our search results.
3. **Every source carries a verbatim quote** copied from the filing: a sentence, or a figure with
   its row label as it appears in the table (e.g. `총 계 | 3,336,059`). Keep it short (one fact).
   The source names the filing (`rcept_no`), its section path and, where known, its page. A quote
   is matched only within its own filing, so:
   - **The same fact in another filing goes in `also`.** A multi-year figure's gold is the
     filing for that year; the comparative column of a later report is an alternative.
   - **Restated figures:** the gold is the figure as first reported, in its own year's report. A
     later report's restated figure is an alternative only if it is the same number; if it
     differs, the answer states which report it uses.
   - **Corrected event filings:** the gold is the final version (`[기재정정]`); the original,
     when it is in the snapshot, is an alternative.
   - **Ratios:** cite the ratio where the filing states it; otherwise cite both inputs, one
     source each, and put the computed value in `figures`.
   - **A label and its figure must sit side by side.** For a column that isn't next to its label
     (year-to-date, prior year), quote the figure with its neighbouring cell, or a sentence.
   - **Quotes that repeat** ("해당사항 없음", a figure repeated in summary and statements) are
     still fine: the match is per filing, and any chunk of that filing holding the quote is a hit.
4. **The owner approves the templates; a fresh drafter picks and writes the ~20 held-out
   questions:** a new agent with only this file, `templates.md`, the format, the slot sheet and the
   type × company pairs the development set uses, never the search code, the development
   questions or the build conversation (ADR 0024 amendment). The agent drafts development
   questions only from approved templates. The owner checks **every** answer, source and quote,
   development and held-out alike.
5. **The held-out set is kept apart:** never used while building or tuning anything; scored only
   at the step 7 run (deployed system) and the step 9 final run, reported separately.
6. **Mix (SPEC §12.2), both sets together:** text 10, number 12, comparison 20, multi-year 15,
   recent quarter 10, query understanding 8, partial 7, unanswerable 10, follow-up 8, event /
   cross-document 8. Spread across the 30 companies; the held-out ~20 spread over the types.
   About 15 development questions are repeated in English (`duplicate_of`), scored separately.
   About 8 questions are on topics DART's structured report data also covers (dividends, share
   counts, largest shareholders, employees, buybacks), written from the filing like the rest.
7. **Dates resolve against the snapshot's "as of" date (2026-11-25):** "작년" = FY2025, "재작년"
   = FY2024, "최근 분기" = 2026 Q3. A question that gives no period means the latest filing in
   the snapshot (2026 Q3; for a flow figure, the three months alone, with the year to date beside
   it), tagged `no_period`. Quarterly reports leave some sections blank (board, share counts,
   headcount, sanctions): for those, no period means the latest filing that reports it. The
   expected query form records the resolved values.
8. **Questions with no answer** (unanswerable, clarify) have no sources; partial questions list
   sources for the part that can be answered, and `missing` names the rest. Clarify questions
   list the readings in `clarify_options`.
9. **Wording:** at least half of each type in everyday words rather than the section's title
   words. Every question with sources records `title_overlap`, so a search layer's gain can be
   split by it: **high** when the question (or an earlier user turn) contains a word of a
   source's deepest section title, or shares three consecutive characters with one (generic
   words such as 사항, 관한, 주요, 개요 don't count); otherwise **low**.
10. **Spread:** every company in at least 2 questions and at most about 6; no event type or
    company dominates its type (e.g. 셀트리온 holds 26 of 54 buyback decisions: at most one).
    `tags` mark the slices: `ds002` (count about 8), `tempting`, `false_premise`, `injection`,
    `unit_trap`, `negation`, `bank`, `separate_basis`, `no_period`.

## Reading rules (ADR 0024)

1. **Headline claims come only from paired comparisons** (`evals.compare`) on the development
   set: the mean difference with its 95% interval, and the sign test. A layer "helps" when the
   interval stays above zero. **The gate is read on the Korean questions** (`--language ko`,
   81 scored): the English ones are paraphrases of Korean ones, so counting both double-weights
   those pairs. English (`--language en`, 16) is reported beside it, never alone as the proof
   (owner, 2026-11-27, ADR 0040).
2. **Per-type numbers are description, not proof.** They are reported with their question counts
   and intervals; with 8–20 questions per type, one question moves recall by 5–12 points.
3. **Recall@10 is the headline k** for retrieval layers; @5 and @20 are reported beside it.
   Exception: step 5's keep rule reads R@5 on row 3ps-rq, because step 6a passes the top 5 to
   generation (ADR 0041). Recall is scored before the reranker's cutoff.
4. **Runs compare only on the same test set and snapshot** (`evals.compare` warns otherwise).
5. **Held-out scores are reported separately,** never merged into development numbers; a gap
   between the two is read as overfitting.
6. **Notable failures are logged for the write-up** (SPEC §12.5), not fixed by editing questions.
7. **Step 6b (the agent) is read under ADR 0060:** A10's measure, questions, repeats per arm and
   same-commit baseline, each component's keep rule and the guards, all fixed before any agent
   result was read.
