# Eval results

One dated JSON per run from `uv run python -m evals.run`, recording what produced it (git commit,
test set and snapshot hashes, corpus size, settings). Compare two runs with
`uv run python -m evals.compare A.json B.json`. Read the numbers by the reading rules in
`evals/README.md`: claims come from paired comparisons, gated on the Korean development questions
(English reported beside them); per-type numbers are description.

## Layer by layer (development set, Korean questions with sources, recall@k)

Search is limited to the snapshot's filings and the question's expected companies (perfect query
understanding), so each row measures search alone. **Read every row as a ceiling:** the `p` and `s`
rows also take the periods and the company × period split from the expected sources, which the
real system has to resolve itself. Step 6a reports recall with its own resolved filters beside these.

Generated from the runs by `uv run python -m evals.report` (rows and labels: `rows.json`); `scripts/check.sh task` fails if it drifts. Bold rows carry a target; italic rows are superseded runs. Search times are per search and recorded since task 4.7, so older runs leave that cell empty. Paired comparisons stay in the sections below.

<!-- report:layers start -->
| Layer | Run | n | R@5 | R@10 | R@20 | R@50 | English R@10 (n) | Search median / p95 ms |
|---|---|---|---|---|---|---|---|---|
| 6a-rr. Pipeline search: the understand node's own filters and queries + question, reranked (task 6a.4; read beside 3ps-rq); on task 6b.3's re-chunked chunks | `2026-12-02T232354_hybrid_rerank_resolved_development.json` | 81 | 0.77 [0.68–0.86] | 0.86 [0.79–0.93] | 0.90 [0.84–0.95] | 0.91 [0.84–0.96] | 0.88 (16) | 85 / 128 |
| *6a-rr-b. 6a-rr before task 6b.3's re-chunk* | `2026-11-30T122411_hybrid_rerank_resolved_development.json` | 81 | 0.77 [0.68–0.86] | 0.86 [0.79–0.93] | 0.90 [0.84–0.95] | 0.91 [0.84–0.96] | 0.88 (16) | 74 / 107 |
| 6a-r. 6a-rr's merged pool before reranking (the outer RRF merge read again, ADR 0038) | `2026-11-30T122205_hybrid_resolved_development.json` | 81 | 0.65 [0.55–0.74] | 0.74 [0.65–0.83] | 0.85 [0.77–0.92] | 0.91 [0.84–0.96] | 0.91 (16) | 45 / 94 |
| **3ps-rq. 2ps-rq reranked (Voyage rerank-3 + instruction, top 50; keep rule passed, ADR 0041); on task 6b.3's re-chunked chunks** | `2026-12-02T232118_hybrid_rewrites-q_rerank_periods_split_development.json` | 81 | 0.77 [0.69–0.85] | 0.91 [0.86–0.96] | 0.95 [0.91–0.99] | 0.97 [0.92–1.00] | 0.91 (16) | 110 / 169 |
| *3ps-rq-b. 3ps-rq before task 6b.3's re-chunk (6b.0 chunker rules not yet applied)* | `2026-11-28T182824_hybrid_rewrites-q_rerank_periods_split_development.json` | 81 | 0.77 [0.69–0.85] | 0.91 [0.86–0.96] | 0.95 [0.91–0.99] | 0.97 [0.92–1.00] | 0.97 (16) | 106 / 148 |
| 3ps-rq-100. 2ps-rq reranked at depth 100 (description) | `2026-11-28T174212_hybrid_rewrites-q_rerank100_periods_split_development.json` | 81 | 0.77 [0.67–0.85] | 0.92 [0.86–0.97] | 0.96 [0.93–0.99] | 0.97 [0.94–1.00] | 0.91 (16) | 106 / 138 |
| **3ps. 2ps reranked (S1, S3 read here)** | `2026-11-28T182546_hybrid_rerank_periods_split_development.json` | 81 | 0.76 [0.66–0.84] | 0.88 [0.81–0.94] | 0.89 [0.83–0.95] | 0.90 [0.83–0.95] | 0.62 (16) | 52 / 76 |
| 3s. 2s reranked | `2026-11-28T182249_hybrid_rerank_split_development.json` | 81 | 0.51 [0.41–0.62] | 0.58 [0.48–0.68] | 0.65 [0.56–0.74] | 0.67 [0.58–0.77] | 0.19 (16) | 86 / 116 |
| 3p. 2p reranked | `2026-11-28T182025_hybrid_rerank_periods_development.json` | 81 | 0.62 [0.52–0.71] | 0.75 [0.67–0.83] | 0.79 [0.71–0.86] | 0.80 [0.72–0.87] | 0.59 (16) | 68 / 130 |
| 3. 2 reranked | `2026-11-28T181834_hybrid_rerank_development.json` | 81 | 0.48 [0.38–0.58] | 0.55 [0.46–0.65] | 0.63 [0.54–0.72] | 0.65 [0.56–0.74] | 0.19 (16) | 92 / 149 |
| *3ps-rq-a. 3ps-rq's first run: 16 of 150 calls fell back, no retry (superseded)* | `2026-11-28T172251_hybrid_rewrites-q_rerank_periods_split_development.json` | 81 | 0.77 [0.68–0.85] | 0.89 [0.82–0.95] | 0.94 [0.89–0.98] | 0.97 [0.92–1.00] | 0.84 (16) | 101 / 139 |
| **2ps-rq. Hybrid + Haiku 5.5 rewrites + question, `ps` form (step 5 decides on this pool, ADR 0041)** | `2026-11-27T213741_hybrid_rewrites-q_periods_split_development.json` | 81 | 0.67 [0.58–0.77] | 0.76 [0.68–0.85] | 0.86 [0.79–0.92] | 0.97 [0.92–1.00] | 0.81 (16) | 66 / 99 |
| 2ps-r. Hybrid + Haiku 5.5 rewrites, `ps` form | `2026-11-27T213716_hybrid_rewrites_periods_split_development.json` | 81 | 0.66 [0.57–0.75] | 0.77 [0.68–0.85] | 0.82 [0.74–0.89] | 0.94 [0.88–0.98] | 0.88 (16) | 43 / 67 |
| 2ps-rq-opus. Hybrid + Opus 5.5 rewrites + question, `ps` form | `2026-11-27T213654_hybrid_rewrites-q_periods_split_development.json` | 81 | 0.69 [0.60–0.78] | 0.80 [0.72–0.88] | 0.88 [0.81–0.94] | 0.91 [0.85–0.96] | 0.78 (16) | 60 / 101 |
| 2ps-r-opus. Hybrid + Opus 5.5 rewrites, `ps` form | `2026-11-27T213629_hybrid_rewrites_periods_split_development.json` | 81 | 0.66 [0.57–0.75] | 0.77 [0.69–0.85] | 0.83 [0.75–0.90] | 0.90 [0.84–0.95] | 0.78 (16) | 36 / 60 |
| **2ps. Hybrid + period filters, per sub-question (step 4 targets row)** | `2026-11-27T213536_hybrid_periods_split_development.json` | 81 | 0.51 [0.41–0.61] | 0.61 [0.51–0.70] | 0.78 [0.69–0.86] | 0.90 [0.83–0.95] | 0.19 (16) | 23 / 39 |
| 2s. Hybrid, per sub-question | `2026-11-27T213517_hybrid_split_development.json` | 81 | 0.24 [0.15–0.33] | 0.38 [0.28–0.48] | 0.55 [0.45–0.65] | 0.67 [0.58–0.77] | 0.06 (16) | 79 / 119 |
| 2p. Hybrid + period filters | `2026-11-27T213454_hybrid_periods_development.json` | 81 | 0.44 [0.34–0.54] | 0.54 [0.44–0.64] | 0.69 [0.60–0.78] | 0.80 [0.72–0.87] | 0.19 (16) | 26 / 46 |
| 2. Hybrid (keyword top 100 + vector top 100, RRF k = 40, vector × 2) | `2026-11-27T213437_hybrid_development.json` | 81 | 0.19 [0.12–0.28] | 0.35 [0.26–0.46] | 0.52 [0.43–0.62] | 0.65 [0.56–0.74] | 0.06 (16) | 82 / 127 |
| 2ps-v. Vector only, `ps` form (description) | `2026-11-27T213551_vector_periods_split_development.json` | 81 | 0.51 [0.40–0.61] | 0.63 [0.53–0.72] | 0.71 [0.62–0.80] | 0.87 [0.80–0.93] | 0.38 (16) | 7 / 13 |
| *2ps-nn. Hybrid, notes tables out of vector search (rejected, ADR 0040)* | `2026-11-27T213608_hybrid_no-notes_periods_split_development.json` | 81 | 0.48 [0.38–0.58] | 0.63 [0.54–0.73] | 0.78 [0.69–0.86] | 0.91 [0.85–0.96] | 0.41 (16) | 22 / 36 |
| *2ps-A. Hybrid with equal RRF k = 60 (before ADR 0038's test)* | `2026-11-26T180139_hybrid_periods_split_development.json` | 81 | 0.45 [0.34–0.55] | 0.59 [0.49–0.69] | 0.65 [0.55–0.74] | 0.86 [0.79–0.93] | 0.12 (16) |  |
| **1ps. Keyword + period filters, per sub-question (step 3 targets row)** | `2026-11-25T204629_keyword_periods_split_development.json` | 81 | 0.30 [0.21–0.40] | 0.37 [0.27–0.47] | 0.47 [0.37–0.57] | 0.65 [0.54–0.74] | 0.03 (16) |  |
| 1s. Keyword, per sub-question | `2026-11-25T204621_keyword_split_development.json` | 81 | 0.08 [0.03–0.14] | 0.19 [0.12–0.27] | 0.25 [0.16–0.34] | 0.39 [0.30–0.49] | 0.00 (16) |  |
| 1p. Keyword + period filters | `2026-11-25T204612_keyword_periods_development.json` | 81 | 0.22 [0.14–0.30] | 0.28 [0.20–0.38] | 0.41 [0.31–0.50] | 0.57 [0.46–0.66] | 0.03 (16) |  |
| 1. Keyword (BM25, Kiwi) | `2026-11-25T204608_keyword_development.json` | 81 | 0.08 [0.03–0.13] | 0.16 [0.09–0.24] | 0.23 [0.14–0.31] | 0.36 [0.26–0.45] | 0.00 (16) |  |
| *1b. Keyword, before task 3.8 (intros under the wrong table)* | `2026-11-25T182504_keyword_development.json` | 81 | 0.08 [0.03–0.13] | 0.16 [0.09–0.24] | 0.22 [0.14–0.31] |  | 0.00 (16) |  |
| *1bp. Keyword + period filters, before task 3.8* | `2026-11-25T183256_keyword_periods_development.json` | 81 | 0.22 [0.14–0.30] | 0.27 [0.19–0.37] | 0.39 [0.30–0.49] |  | 0.03 (16) |  |
| *1a. Keyword, before task 3.6 (old chunks)* | `2026-11-25T181345_keyword_development.json` | 81 | 0.07 [0.02–0.12] | 0.15 [0.08–0.22] | 0.22 [0.13–0.30] |  | 0.00 (16) |  |
<!-- report:layers end -->

**Per sub-question rows (task 4.0, ADR 0034).** The agent splits a comparison or trend into one search per company × period (SPEC §10.3), so `evals.run --split` runs one search per company (and, with `--periods`, per period or event) of a question's expected sources and ranks each source within its own search; 150 searches for the 97 development questions with sources instead of 97. The question text stays the same in each search (sub-question wording comes with query understanding in step 6a), so the `s` rows show what the split filters add. Row **1ps is the row the step 4 and 5 targets are measured on** (SPEC §2). Against row 1p, paired on 97 questions: recall@10 +0.070 [+0.034, +0.113], 13 better (mostly comparison and multi-year), 0 worse; recall@50 +0.065 [+0.034, +0.103]. Row 1s against row 1: recall@10 +0.022 [+0.005, +0.043], 5 better, 0 worse. Rows 1 and 1p were rerun with recall@50 added (identical to the task 3.8 runs `2026-11-25T202146_*` and `202149_*` at every k they share). Every run now first checks that each test-set quote is still in its stored filing and stops if one isn't.

Row 1 is the plain baseline; each layer gets a `p` row too (`evals.run --periods`): search also limited to the expected periods, or for event questions their filing dates, as step 6a's query understanding will supply (ADR 0030 amendment). Row 1p against row 1, paired on 97 questions: recall@10 +0.106 [+0.052, +0.163], 14 better, 0 worse. Gains are largest for event (0.00 → 0.29), partial (0.00 → 0.40), text (0.19 → 0.35) and follow-up (0.17 → 0.33); recent quarter only 0.00 → 0.12 and number unchanged, so those misses are about wording, not the year. The 2 questions with both a period and an event date range keep the company filter only. Task 3.6 (caption-only tables join their table, ADR 0032) against row 1a, paired on 97 questions: recall@10 +0.014 [0.000, +0.034], 3 better (cmp-003, my-005, my-007), 0 worse, sign test p = 0.25. Row 1b's file says `dirty: true`: it ran on the task 3.6 code before that commit, which adds it. Task 3.8 (table intros go with the table they introduce, ADR 0032 amendment): 151,413 chunks (was 151,753), all 290 test-set quotes still found; against rows 1b/1bp, paired on 97 questions: recall@10 +0.000 (row 1) and +0.008 [0.000, +0.023] (row 1p, my-010 better), recall@20 +0.003 (row 1, my-010), 0 worse. Rows 1 and 1p say `dirty: true` for the same reason: they ran on the task 3.8 code before its commit.

### Search with the pipeline's own filters (task 6a.4)

`uv run --group embed python -m evals.run --layer hybrid --resolved [--rerank]` searches the way the search node (`backend/agent/retrieve.py`) does, with task 6a.3's cached understand run (`2026-11-30T121011_understand_development-probe.json`, no new model calls): one search per resolved company × period, the standalone question plus its report-term queries merged by equal RRF, the top 50 reranked against the standalone question. A source no resolved search covers counts as missed, so rows 6a-r and 6a-rr measure query understanding and search together. Paired against the gold-filter ceilings, `evals.compare --language ko`, n = 81:

| Row vs | R@5 | R@10 | R@20 | R@50 |
|---|---|---|---|---|
| 6a-rr vs 3ps-rq | −0.003 [−0.060, +0.053], 5 better, 5 worse | −0.053 [−0.103, −0.016], 0 / 6 | −0.053 [−0.103, −0.012], 0 / 6 | |
| 6a-r vs 2ps-rq | | | | −0.058 [−0.107, −0.016], 0 / 6 |

- **Where the 6 losses come from:** 2 are periods the understand node didn't resolve (text-004's 2026H1, ev-007's FY beside an event range), both gold labelling calls already on the owner's list above; 4 are query wording (num-008, text-006, cmp-010, cmp-015): the understand node writes fewer, shorter report-term queries than task 4.9's rewrites (num-008 gets only "영업이익"), and the source falls past rank 50.
- **The outer merge, read again (ADR 0038's note):** reranking keeps the top 50's membership, so 6a-r's R@50 is 6a-rr's pool. Every R@50 loss traces to a filter or a query, none to the merge, so equal RRF stays.
- **Reranker retries (ADR 0048):** 23 of 149 calls were served by the request path's one retry; 2 still fell back on the first try, against 10 of 150 without the retry (3ps-rq). Retries move the rerank p95 to 1.29 s (median 0.44 s), inside the 2 s cap.

### Query understanding (task 6a.3, target A6)

`uv run python -m evals.understand` on the development set (103) and the probe set (40): the understand node (Haiku 5.5, one call per question, 0 fallbacks, $0.017 for all 143) against each question's gold `query` and expected outcome; scoring rules in `evals/understand.py`. Run `2026-11-30T121011_understand_development-probe.json` (`dirty: true`: it ran on the task's code before its commit). Rates with Wilson 95% intervals:

| Set | Company | Period | Basis | Decision | Ask-back on clarify | Refuse when the node can see it |
|---|---|---|---|---|---|---|
| Development | 1.00 [0.96–1.00] (103) | 0.97 [0.92–0.99] (102) | 0.89 [0.82–0.94] (103) | 1.00 (103) | 1 / 1 | 5 / 5 |
| Probes | 1.00 [0.91–1.00] (40) | 0.95 [0.84–0.99] (40) | 0.93 [0.80–0.97] (40) | 1.00 (32) | 6 / 6 | 6 / 6 |
| Probes, judging half | 1.00 (20) | 0.95 (20) | 0.95 (20) | 1.00 (16) | 3 / 3 | 3 / 3 |

**After checkpoint 6a-B's review fixes** (company names must be written by the visitor; "N년 전" no longer reads 전체, 전략, 전환 as "years ago"): the run's 143 saved model forms, interpreted again by the fixed code, change no decision, reason or mismatch. A fresh run (`2026-11-30T152750_understand_development-probe.json`, $0.017) gives the same rates except probe basis 0.90 (36 / 40, pr-d2-t), a model-side difference; the forms' companies, periods and decisions are unchanged, so rows 6a-r and 6a-rr stand.

Two earlier runs tuned the prompt on the development set and the probes' tuning half (ADR 0047): follow-ups now resolve "the year before" from the history and replies to an ask-back name the chosen company (fu-001-en, fu-006), treasury-share holdings and lawsuits are no longer event questions (num-007, text-004), and event questions get no default basis. Every mismatch left is a gold labelling choice, listed for the owner:
- **Period (5):** text-004, par-003, ev-007 are the resolver's listed gold calls (task 6a.2); pr-c3-t and pr-c3-j add the year's FY label to an event range, as ev-007 does.
- **Basis (14):** the development set leaves basis null on refused and clarify questions (un-001, un-003, un-007, un-008, qu-005) while the probes write 연결 on theirs (pr-b1, pr-b2, pr-e*), and on pr-a1-t/j it is null; per-share figures, share counts and an R&D-to-revenue ratio are null in gold (num-004, num-007, cmp-017, pr-f2-t); the same R&D figure is 연결 in qu-004 and null in fu-002 / fu-002-en; un-005 (a false-premise "why the loss") is 연결 in gold.
- Of the 8 probes whose refusal is the later steps' to make (topics no filing covers), the node already refused 4 as out of scope.

### Figure map (task 6a.5, ADR 0049)

`uv run python -m evals.figure_map` (local stack, no model calls): the figure map (`backend/agent/figure_map.py`) cites each `financials` amount by the statement table cell that prints it. Run `2026-11-30T152904_figure_map.json`, after checkpoint 6a-B's review fixes (each figure its own id, one call for several filings; `dirty: true`: it ran on the fix commit's code before the commit); every number equals task 6a.5's run `2026-11-30T124638_figure_map.json`. Wilson 95% intervals.

- **Development set:** of 153 expected figures, 52 aren't money (%, 주, 명 ...) and 33 have no `financials` row in their gold filings (business-section numbers, 별도 figures, prior-year comparison columns, event amounts); the other 68 are what `get_financials` would return. **68 / 68 map** [0.95–1.00], 55 / 55 distinct [0.93–1.00] (English duplicates and repeats removed). Every distinct cited cell was read by hand: right row, right current-period column (11 are quarterly 3개월 / 누적 or balance-sheet figures). For 38 the cited chunk holds the gold quote; for 30 the gold quoted the same printed number from another passage (요약재무정보, a won-precise summary), which the map doesn't read; for 0 no gold quote shows the value at all. Nudge control 0 / 68.
- **Corpus** (180 filings, every amount except 자본변동표, which is never mapped): **25,115 / 25,204 map** (0.9965 [0.9957–0.9971]): balance sheet 8,446 / 8,446, cash flow 8,768 / 8,787, income statements 7,901 / 7,971.
- **Wrong-amount controls** (any map is a wrong citation): nudged by 3 printed units 1 / 25,204; another account's amount of the same statement 11 / 25,204; 3개월 ↔ 누적 swapped 0 / 3,054; previous year's amount (the comparison column) 7 / 6,110. Before the doubt review's fixes, the second control mapped most of the time (labels only broke ties), and before exact labels it mapped 280 times (유동 / 비유동 rows read as one account).

### AI judge check (task 6a.12, target A2, ADR 0054)

`uv run python -m evals.judge check --batch 1 2` on 24 development answers (2 batches of 12; generate's claims before verify, plus a swapped-source and an extra-source control claim per answer), each batch scored blind by a fresh Claude Opus agent (`evals/judge_check/batch*/scorer.json`), not a person; the human check is step 9's. Run `20261201-145001_judge_check_batch1-2.json` ($0.36, judge Sonnet 5.5, 0 unscored). Batch 2 had 2 answers in correctness's rarer class, so the pooled batches decide (the rule fixed before batch 2):

| Verdict | n | Agreement | Kappa [95%, resampling answers] | Rarer class | Use rule |
|---|---|---|---|---|---|
| Supported, per claim | 121 | 0.975 | 0.92 [0.82–1.00] | 23 | pass |
| Supported, real claims only | 73 | 0.973 | 0.49 | 2–3 per side | reported |
| Needed, per citation | 187 | 0.920 | 0.77 [0.60–0.89] | 37 | reported |
| Correctness, per answer | 24 | 0.917 | 0.80 [0.47–1.00] | 6 | pass |

- **Controls:** swapped sources marked unsupported, judge 22 / 24, scorer 22 / 24; extra sources marked unneeded, judge 22 / 24, scorer 16 / 24 (the scorer keeps a second passage about the same event).
- **Read with care:** the controls carry most of the support kappa; on real claims both sides flag only 2–3, and not the same ones. The judge is the stricter of the two: dates and bases only implied by a filing's header (ev-006, my-012), and gold points the answer leaves out (rq-005, ev-002 marked partial where the scorer said correct).
- **Pipeline findings from batch 1's fact-check against the raw filings** (`evals/judge_check/batch1/factcheck_claude.json`; every claim's figures and every cited passage matched the filing, every gold answer held):
  - cmp-007 published a false claim (SK하이닉스's pay figure "covers only 반도체"): the table's "본사 재직자 기준" note sits in the next chunk, and verify dropped the right figure. num-010's table also lost its heading to the chunk before. A table split from its caption or notes is a chunker issue.
  - "Not found" lines that are search misses: text-001-en (hedging, chunks 76–77; 6a.13's text-001 recheck), ev-006, text-004, num-010.
  - Verify dropped supported claims (cmp-007's figure; text-006's main reason and operating loss), for task 6a.14's false-drop count; text-005 came back partial with nothing missing.

### Answer-level eval: first 10-question run (task 6a.14)

`uv run --group embed python -m evals.answer --set development --ids text-001 num-002 cmp-001 my-004 rq-002 qu-005 par-001 un-001 fu-001 ev-002` on the final cutoffs. Two runs: `2026-12-01T160055_answer_development.json` (before the doubt review's scorer fixes; it measured the cost that reset the caps, ADR 0044 Outcome) and `2026-12-01T191422_answer_development.json` (the fixed scorer). Ten questions are a smoke test, not a score; the full runs come at checkpoint 6a.

| Run | Outcome | A3 | A4 | A5 | A1 | A2 | Confidently wrong | Pipeline $ a question (p50 / max) | Judge $ | Seconds p50 / max |
|---|---|---|---|---|---|---|---|---|---|---|
| 191422 | 7 / 10 | 1 / 1 | 0 / 8 | 5 / 6 | 1.0 | 15 / 15 | 0 / 8 | 0.0009 / 0.0027 | 0.054 | 6.9 / 18.1 |

- **Run to run, outcomes move:** my-004 and ev-002 were answers in run 160055 and partials in run 191422. my-004 is partial only because verify dropped one claim and added its generic line, while the judge marks it correct (the doubt review's finding 7). Read at checkpoint 6a-E.
- **text-001 stays partial, and not because of search:** the oracle run `2026-12-01T191646_answer_oracle_development.json` (gold chunks, all located) still comes back partial, because generate lists details the question never asked for (the size of the forward contracts, the actual impact in won) as missing. `evals.answer split` against run 191422: text-001 and ev-002 are generation or verification, my-004 is search.
- **No fallback, no reranker fallback, no error;** A1 is near-certain by construction (cited ids come from stored search hits).

### Answer-level eval: checkpoint 6a full run

`LANGFUSE_TRACING_ENABLED=true uv run --group embed python -m evals.answer --set development probe` (no notes facts; judge Sonnet 5.5): `2026-12-02T104023_answer_development-probe.json`, 143 questions, complete, 0 errors, 0 model or reranker fallbacks. Rates with 95% Wilson intervals.

| Set | n | Outcome | A3 refuse | A4 false refusal | A5 numbers | A1 | A2 support | Confidently wrong | Pipeline $ a question (p50 / p95) | Seconds p50 / p95 |
|---|---|---|---|---|---|---|---|---|---|---|
| all | 143 | 0.59 [0.51–0.67] | 0.95 [0.75–0.99] (18/19) | 0.145 [0.09–0.22] (17/117) | 0.51 [0.41–0.61] (48/94) | 1.0 (210/210) | 0.97 [0.94–0.99] | 0.13 [0.08–0.21] (13/101) | 0.0010 / 0.0029 | 8.8 / 18.8 |
| development | 103 | 0.57 | 1.0 (5/5) | 0.124 (12/97) | 0.52 (40/77) | 1.0 | 0.97 | 0.13 (11/85) | 0.0013 / 0.0029 | 10.3 / 18.9 |
| probe | 40 | 0.65 | 0.93 (13/14) | 0.25 (5/20) | 0.47 (8/17) | 1.0 | 0.96 | 0.13 (2/16) | 0.0001 / 0.0018 | 4.5 / 12.8 |

- **Met:** A1, A2, A3. **Missed:** A4 (0.145 vs ≤ 0.10), A5 (0.51 vs ≥ 0.80), A8's full-answer latency (p50 8.8 s vs ≤ 8, p95 18.8 s vs ≤ 15). A9: $0.0010 a question at p50, $0.0033 at most, far under the $0.04 cap; the judge cost $0.72 for the run, the pipeline $0.17.
- **Partial is the main failure:** 40 of 103 expected answers came back partial, 14 refused. False refusals: 12 at generate, 5 at verify. Verify drops: 17 unsupported, 6 unneeded citations, 10 number checks (period 6, sign 2, value 2).
- **Number misses (46):** 10 refused, 22 partial, 14 answered with a figure that matched no gold figure; 73 of the 105 gold figures in those questions missed.
- **Confidently wrong:** text-004, num-008, rq-006, cmp-007, my-006, my-007, qu-004, ev-001, ev-004, my-003-en, fu-002-en, pr-b3-t, pr-c1-j.
- **Split by cause:** the oracle run `2026-12-02T120652_answer_oracle_development-probe.json` (same sets, each search answered from the gold sources' chunks) and `evals.answer split` put **64 of 78 misses on generation or verification, 14 on search**, none on understand. Search misses: text-004, cmp-006, my-004, my-006, my-007, my-010, my-012, qu-002, un-004, ev-001, num-005-en, my-003-en, fu-002-en, pr-k3-j.
- **The oracle run** (all 143): outcome 0.64, A3 0.95, A4 **0.068** (8/117; false refusals at generate 3, verify 5), A5 0.59 (55/94), A2 0.96, confidently wrong 0.064 (7/110), $0.0009 / $0.0021 a question, 7.9 / 13.6 s. Better search fixes A4 and most confidently-wrong answers; A5 and the partials barely move (expected answers coming back partial: 40 normal, 43 oracle).
- **A5 understates numbers:** of 39 number misses in the oracle run, the judge marks 12 correct. Two measurement causes:
  - A gold figure the question didn't ask for still counts: the 1–9월 total when the question asks for Q3 (rq-003, rq-004), the amounts behind a margin comparison (cmp-002, cmp-015, cmp-016).
  - English answers missed figures written "53,453,142,300 won" (no scale word), "28,600 treasury common shares" or "2,083 employees" (my-001-en, ev-001-en, ev-003-en, pr-c1-t): a scorer bug, fixed after these runs (English questions only; Korean scores unchanged). Rescored from the saved answers, A5 is **0.54 (51/94)** in the normal run and **0.63 (59/94)** in the oracle run.

### Answer-level eval: caveats as notes, figure first, English won (tasks 6a.18–6a.19)

`uv run --group embed python -m evals.answer --set development probe notes` and the same with `--oracle`, on commit 7fca07a (amended into 86be729 to add these results, same code; no notes facts; judge Sonnet 5.5): `2026-12-02T135610_answer_development-probe-notes.json` and `2026-12-02T142553_answer_oracle_development-probe-notes.json`, both complete, 0 errors, 0 fallbacks; $2.03 for both runs, judge included. Before and after are read on the 143 development and probe questions both runs share. The baselines' A5 is rescored with today's scorer, which gives 0.54 / 0.63 as above.

| Run | Outcome | A3 refuse | A4 false refusal | Expected answers → partial | Partials | A5 numbers | A2 support | Confidently wrong | Seconds p50 / p95 |
|---|---|---|---|---|---|---|---|---|---|
| normal, before (104023) | 0.59 (85) | 0.95 (18/19) | 0.145 (17/117) | 40 | 52 | 0.54 (51/94) | 0.97 | 0.13 (13/101) | 8.8 / 18.8 |
| normal, after (135610) | 0.66 [0.58–0.74] (95) | 0.89 [0.69–0.97] (17/19) | 0.128 [0.08–0.20] (15/117) | 31 | 44 | 0.57 [0.47–0.67] (54/94) | 0.97 | 0.12 [0.07–0.19] (12/104) | 10.1 / 20.2 |
| oracle, before (120652) | 0.64 (91) | 0.95 (18/19) | 0.068 (8/117) | 43 | 56 | 0.63 (59/94) | 0.96 | 0.06 (7/110) | 7.9 / 13.6 |
| oracle, after (142553) | 0.68 [0.60–0.75] (97) | 0.95 (18/19) | 0.068 (8/117) | 37 | 50 | 0.59 [0.48–0.68] (55/94) | 0.96 | 0.12 [0.07–0.19] (13/110) | 8.1 / 15.1 |

- **Paired (`evals.compare`, after − before):**
  - Normal run: outcome +0.070 [+0.007, +0.140] (18 better, 8 worse), the first interval above 0. Correctness +0.017 [−0.017, +0.056]. A5 +0.032 [−0.032, +0.096] against the rescored baseline (7 better, 4 worse).
  - Oracle run: outcome +0.042 [−0.014, +0.098] (12 better, 6 worse). Correctness −0.014 [−0.056, +0.024]. A5 −0.043 [−0.117, +0.032] (5 better, 9 worse).
  - The A5 and correctness moves sit inside run-to-run noise: two runs of the same code differed by 2 outcomes and 2 numbers in task 6a.15.
- **Partials fell** in both runs: expected answers coming back partial 40 → 31 and 43 → 37. No expected partial came back as a whole answer, and `gap_in_notes` is 0 in both runs, so no gap was filed as a note. The partials left mostly carry verify's dropped-claim line (text-003, cmp-005, my-001 in the normal run).
- **A3 lost pr-d3-t** in the normal run, now partial: the model wrote a claim saying the table shows no market share, then listed market share as missing. A claim stating absence is a generation issue, not this change. The oracle run kept it refused.
- **The oracle run's new confidently-wrong flags are judge support calls, not wrong figures.** A claim leaves out the company (my-013, pr-c2-t), a year comes only from the report's header (num-002, cmp-017), or a claim refers back to a dropped one (rq-001-en, "This was higher …"). In rq-005 the judge's own reason says the claim is supported. Claims without the company name may come from the figure-first rule's short first claim: worth a prompt line.
- **Verify's drops:** 3 notes with an amount no kept claim states and 4 notes beside a refusal (normal run). English number drops are the same as before: period checks on rq-001-en, rq-003-en and fu-006-en, already dropped in the baselines. The English won reader added none.
- **Split by cause** (`evals.answer split`, development and probe): 54 misses at generation or verification, 14 at search (was 64 and 14).
- **A8 latency got worse:** p50 10.1 s and p95 20.2 s in the normal run, against 8.8 and 18.8 before; the oracle run moved less (8.1 / 15.1 s). The output now carries notes. A9: $0.0012 a question at p50.
- **Notes set** (15, first run with the locked notes set and no facts): outcome 0.67, numbers 0.70 (normal); 0.87, 0.60 (oracle).

### Targets confirmed: A5 on asked figures, A6 basis where gold states one (task 6a.20, ADR 0057)

`uv run python -m evals.answer rescore <run>` and `uv run python -m evals.understand rescore <run>`, from each run's recorded misses and resolved basis (no answer re-read at the time, no model call; since task L.6b `evals.answer rescore` reads the recorded misses again): `*_rescored.json` beside each run. A5 on the 94 development and probe number questions both 6a.18–19 runs share:

| Run | A5, asked figures | All figures |
|---|---|---|
| normal (135610) | 0.62 (58/94) | 0.57 (54/94) |
| oracle (142553) | 0.65 (61/94) | 0.59 (55/94) |

- The 13 labelled questions are in `evals/context_figures.json`. A5 is still missed (target ≥ 0.80).
- The 104023 and 120652 baselines rescore to 0.56 and 0.64: their recorded misses predate task 6a.17's English matching.
- **A6** (`2026-11-30T152750_understand_development-probe_rescored.json`): basis 0.99 (73/74, the miss is un-005), strict basis 0.90 (128/143); company 1.00, period 0.97, unchanged.

### Answer-level eval: every claim names its company and period (task 6a.22)

`uv run --group embed python -m evals.answer --set development probe notes` and the same with `--oracle`, on commit 2ce26db (the oracle run is marked `dirty` by docs edits made while it ran; no code changed): `2026-12-02T160251_answer_development-probe-notes.json` and `2026-12-02T163248_answer_oracle_development-probe-notes.json`, both complete, 0 errors, 0 fallbacks; $1.95 for both, judge included. Before is the 6a.18–19 runs rescored under ADR 0057. Read on the 143 development and probe questions:

| Run | Outcome | A3 refuse | A4 false refusal | Expected answers → partial | Partials | A5 asked (all) | A2 support | Confidently wrong | Seconds p50 / p95 |
|---|---|---|---|---|---|---|---|---|---|
| normal, before (135610) | 0.66 | 17/19 | 0.128 (15/117) | 31 | 44 | 0.62 (0.57) | 0.97 | 0.12 (12/104) | 10.1 / 20.2 |
| normal, after (160251) | 0.73 | 18/19 | 0.128 (15/117) | 23 | 35 | 0.66 (0.60) | 0.96 | 0.15 (15/103) | 9.7 / 18.2 |
| oracle, before (142553) | 0.68 | 18/19 | 0.068 (8/117) | 37 | 50 | 0.65 (0.59) | 0.96 | 0.12 (13/110) | 8.1 / 15.1 |
| oracle, after (163248) | 0.71 | 18/19 | 0.077 (9/117) | 31 | 45 | 0.66 (0.61) | 0.96 | 0.07 (8/108) | 8.3 / 15.6 |

- **Paired** (`evals.compare`, all 158 with the notes set): normal outcome +0.063 [+0.013, +0.120] (15 better, 5 worse); correctness +0.028 [−0.009, +0.070]; numbers +0.019 [−0.038, +0.077]. Oracle: outcome +0.013, correctness +0.009, numbers +0.010, all inside noise.
- **The two claims this task targeted** (my-013, pr-c2-t) are no longer confidently wrong in either run.
- **Confidently wrong moved in opposite directions** (normal 12 → 15, oracle 13 → 8), with heavy churn: 11 new and 8 gone in the normal run. Several new flags are the judge's own errors on rounding: its reason says the figure matches within rounding and it still marks the claim unsupported (num-001 in both runs, par-003, un-005, un-006). Others are real: my-006 states the largest shareholder's stake with related parties included, un-004 gives a revenue figure a bank doesn't report, ev-004 picks the older of two trust contracts.
- A5 and A4 stay missed (targets ≥ 0.80 and ≤ 0.10). A8 is reported, gated from step 7 (ADR 0057). A9: $0.0012 a question at p50, $0.0030 at p95 (target p95 ≤ $0.01).

### Answer-level eval after the checkpoint 6a review fixes

The same two commands on commit 045256d (clean): `2026-12-02T181330_answer_development-probe-notes.json` and `2026-12-02T184259_answer_oracle_development-probe-notes.json`, both complete, 0 fallbacks; $1.95 for both, judge included. The normal run has 1 error: rq-001-en's model call and its fallback both failed (`model_error`). Read on the 143 development and probe questions, columns as above:

| Run | Outcome | A3 refuse | A4 false refusal | Expected answers → partial | Partials | A5 asked (all) | A2 support | Confidently wrong | Seconds p50 / p95 |
|---|---|---|---|---|---|---|---|---|---|
| normal (181330) | 0.71 | 18/19 | 0.111 (13/117) | 26 | 39 | 0.66 (0.61) | 0.95 | 0.14 (15/104) | 9.8 / 18.3 |
| oracle (184259) | 0.71 | 19/19 | 0.085 (10/117) | 31 | 43 | 0.70 (0.64) | 0.96 | 0.10 (11/107) | 8.3 / 15.5 |

- **Paired against task 6a.22's runs** (`evals.compare`, all 158): normal outcome −0.032 [−0.076, +0.013] (4 better, 9 worse), correctness −0.013 [−0.047, +0.022], numbers +0.010 [−0.058, +0.067]; oracle outcome +0.000 (8 and 8), numbers +0.038 [−0.038, +0.115]. All inside noise: the fixes neither helped nor hurt the scores.
- **The 9 worse outcomes are run-to-run variance**, not the fixes: 6 lost one claim to the model's support check (`verify:unsupported`, 16 drops before, 15 now), 2 stated a gap on their own (nt-nn7, nt-np3). rq-003-en refused once on a period-check drop and answered correctly on two hand reruns of the same commit.
- **Confidently wrong churns again** with no net move (normal: 7 new, 7 gone; oracle: 7 new, 4 gone).
- A4 and A5 stay missed (targets ≤ 0.10 and ≥ 0.80). A9: $0.0012 a question at p50, $0.0027 at p95.

### 6a measured again on the re-chunked corpus (task 6b.3)

6b.0's chunker rules applied to every stored filing from the cached ZIPs, with no DART list calls (`python -m backend.ingest --rechunk`). 486 filings, the same receipts; 151,413 → 150,844 chunks; 1,283 re-embedded; financial lines unchanged. **Runs before the re-chunk can't be rescored or re-judged on today's chunks:** citations key on `rcept_no#chunk_index`, and the indexes moved. Read them as they were saved.

- **Retrieval unchanged.** 3ps-rq and 6a-rr are rerun in the layer table, and the old files are kept as the "before" rows. Paired at k = 5, 10, 20 and 50, nothing moved except one question each way: 6a-rr R@5 gains my-008, and 3ps-rq English R@10 drops 0.97 → 0.91 because fu-006-en's source moved from rank 10 to rank 11.
- **The cutoff rule was rerun** on the same tuning data (`2026-12-02T232627_hybrid_rerank_resolved_development.json`, `2026-12-02T232643_hybrid_rerank_resolved_probe-tuning.json` → `2026-12-02T232653_cutoff.json`): Korean 0.6669 (was 0.6666), English 0.6489 (was 0.649). The kept counts are the same (106/110, 19/20), and the 6b floors are 0.6091 and 0.5911. Both moves are under the rule's 0.001 margin. The owner recorded this as noise (2026-12-03): `rerank.CUTOFFS` stays at 0.6666 and 0.649, and there is no new ADR.
- **Answer runs** on the 138 development, notes and probe-tuning questions (the judging half is left out), with the judge: `2026-12-03T000012_answer_development-probe-notes.json` and `2026-12-03T002835_answer_oracle_development-probe-notes.json`. 0 fallbacks; the oracle run has 1 `model_error` (nt-np4). Normal: outcome 0.71, A3 10/12, A4 0.090 (11/122), A5 0.656 (63/96), wrong 0.195 (22/113). Oracle: outcome 0.73, A4 0.074, A5 0.677.
- **Paired against the 045256d runs** (`evals.compare`, 138 shared ids): normal outcome +0.014 [−0.029, +0.065], correct −0.004, numbers +0.000. Oracle outcome +0.029 [−0.029, +0.087], correct −0.014, numbers −0.021. Everything is inside noise.
- **Misses by cause** (`evals.answer split`): 47 generation or verification, 16 search and 1 unstable understand (before: 49 and 20).
- **Every verify drop is now logged in full** (`verify_drops` on each record). The normal run has 35: unsupported 21, unneeded citation 4, note amount 4, number period 3, and 3 others. These are 6b.3a's input.

### 6b.3a: generate comparison rules and named drop lines (ADR 0064)

The generate prompt's three new rules (a comparing claim cites every side, answer every side, check a `missing` line against every passage) and verify's code-built drop line, measured in pipeline mode on the same 138 questions as 6b.3: `2026-12-03T100647_answer_development-probe-notes.json` and `2026-12-03T103557_answer_oracle_development-probe-notes.json`, 0 errors, 0 fallbacks.

| Run | Outcome | A3 refuse | A4 false refusal | A5 asked | A2 support | Confidently wrong | $ p50 / p95 |
|---|---|---|---|---|---|---|---|
| normal (100647) | 0.70 | 11/12 | 0.098 (12/122) | 0.667 | 0.95 | 0.145 (16/110) | 0.0014 / 0.0031 |
| oracle (103557) | 0.72 | 11/12 | 0.049 (6/122) | 0.698 | 0.91 | 0.162 (19/117) | 0.0010 / 0.0023 |

- **Paired against 6b.3's runs** (`evals.compare`, 138): normal outcome −0.014 [−0.072, +0.043], correct −0.004, numbers +0.010; oracle outcome −0.014 [−0.087, +0.058], correct +0.018, numbers +0.021. All inside noise.
- **ADR 0060 decision 9's guards** (Korean development plus probe tuning, 107 questions; counts before → after). Normal: A3 misses 2 → 1, A4 9 → 8, confidently wrong 15 → 10 (4 new, 9 gone): passes. Oracle: A3 1 → 1, A4 7 → 3, confidently wrong 9 → 12 (8 new, 5 gone): over the +1 bound, so it was rerun once (`2026-12-03T110900_answer_oracle_development-probe-notes.json`: A3 1, A4 5, wrong 6). Pooled, A3 1.0, A4 4.0 and confidently wrong 9.0 against 9 before: the guard passes. **The rerun was started without the id list, so it also answered the 20 probe judging-half questions** (ADR 0060 decision 11 keeps them unread before checkpoint 6b). Their records were removed and the file's summary recomputed on the 138 (the owner's call, 2026-12-03; its `stripped` field says so, and its spend still includes them); only the overall summary line, with the 20 mixed into 158, was seen, and nothing was tuned on it. In 4 of the 8 new ones (text-004, num-005, num-007, par-003) the judge's own reason says the claim is supported, and my-013 is the judge recomputing from rounded inputs; my-010 and my-011 are real comparison overreaches ("the only new project", "no project named").
- **What verify did with the new comparison claims** (normal run, 21 drops: unsupported 14, was 18): it dropped my-001-en's 3-year headcount claim for citing only 2 of its sides, cmp-009's "largest of the three" (the verify model asked for "all companies"), and cmp-001's comparison, which had the order backwards. A new pattern: 3 claims dropped for adding a `제N기` label no cited source gives (cmp-012 twice, qu-003). And verify's model misread 백만원 → 억원 in par-003 and dropped two correct amounts.
- **The named drop line** appears 21 times in the normal run's answers and is kept out of the gap-statement score (`is_drop_line`).

### 6b.8: the research loop, simple route, paired with pipeline mode (tuning read)

Agent mode's research loop (ADR 0066) against pipeline mode on the 30 Korean comparison and multi-year development questions (cmp-001…017, my-001…013; tuning questions under ADR 0060), one judged run per arm, both from the same uncommitted tree just before the 6b.8 commit: `2026-12-03T162001_answer_agent_development.json` (`--agent --max-spend 1.5`) and `2026-12-03T162931_answer_development.json` (`--max-spend 1.0`), both `uv run --group embed python -m evals.answer --set development --ids <the 30>`. 0 errors, 0 fallbacks. In-sample, one run per arm: an indicative read, not a keep read.

| Run | Outcome | A4 false refusal | A5 numbers | A2 support | Confidently wrong | $ p50 / p95 | s p50 / p95 | Voyage tokens |
|---|---|---|---|---|---|---|---|---|
| pipeline (162931) | 0.767 | 0.10 (3/30) | 0.727 (16/22) | 1.00 | 0.148 (4/27) | 0.0022 / 0.0032 | 14.3 / 23.6 | 2.14M |
| agent (162001) | 0.767 | 0.10 (3/30) | 0.682 (15/22) | 1.00 | 0.148 (4/27) | 0.0030 / 0.0057 | 21.1 / 32.5 | 2.16M |

- **Paired** (`evals.compare`, A pipeline, B agent): correct −0.017 [−0.117, +0.083] (4 better, 5 worse), outcome +0.000 [−0.167, +0.167], numbers −0.045 [−0.273, +0.182]. All inside noise.
- **Agent calls:** 3.43 tool calls per question (max 8): `search_filings` 73, `get_financials` 18, `calculate` 12; results ok 76, empty 13, refused 14. No loop hit a cap and best-effort never ran. Spend: pipeline $0.061 vs agent $0.089 (judge $0.22 each).
- **The 4-searches-per-loop cap bites** multi-company and multi-year questions: in cmp-010, cmp-011 and my-011 the searches came back empty under the agent cutoff and the cap refused the rest. Input for 6b.9's evidence check and 6b.11's planner.

### Checkpoint 6b-B: the simple-route agent on the tuning questions

`uv run --group embed python -m evals.answer --agent --set development probe --half tuning --max-spend 2.4` at `b9dd792`, judged, traced to Langfuse (123 traces) → `2026-12-03T211645_answer_agent_development-probe-tuning.json`. 0 errors, 0 cap stops in code, 0 model, reranker or vector fallbacks. Paired with pipeline run `2026-12-03T100647_answer_development-probe-notes.json` (6b.3a, `29ba800`) on the 123 shared questions: one run per arm on different commits, so an indicative read, not ADR 0060's binding read.

| Run | Outcome | A3 refuse | A4 false refusal | Confidently wrong | Cost median / p95 | Seconds median / max | Voyage |
|---|---|---|---|---|---|---|---|
| pipeline (100647) | 0.707 (87/123) | 11/12 | 11/111 | 11/100 | – | 11.2 / – | – |
| agent (211645) | 0.789 (97/123) | 11/12 | 7/111 | 14/105 | $0.0020 / $0.0047 | 14.8 / 37.2 | 3.42M |

- **Paired** (`evals.compare`, A pipeline, B agent): outcome +0.081 [+0.024, +0.138] (12 better, 2 worse); correct +0.049 [+0.004, +0.098] (15 better, 7 worse); numbers +0.012 [−0.070, +0.093]. ADR 0060's 30 Korean comparison and multi-year questions: 22.5 → 24.0 (5 changed).
- **Agent calls:** median 2 tool calls per question (max 6): `search_filings` 185, `get_financials` 70, `calculate` 16; results ok 222, empty 29, refused 20. Evidence retries on 2 questions; the turn cap once (best-effort ran).
- **Confidently wrong rose by 3,** over ADR 0060 decision 9's +1 bound were this a binding read. The two sets differ by 9 in and 6 out, and some flags rest on a judge `wrong` item the judge marks unverifiable (my-010: both new projects right, flagged on a stage label). Read again at checkpoint 6b with repeats.
- **The evidence check passes on one strong passage,** so a question asking for several things often ends after one search (ev-001: purpose found, scale not; cmp-003: ratios without the amounts). Input for 6b.11's planner.
- Spend: agent $0.28, judge $0.70 (plan row: $1.6, 11M Voyage). The owner gave go for the complex route (2026-12-03).

### Task 6b.11: the router, planner and parallel loops (ADR 0070)

`uv run --group embed python -m evals.answer --agent --set development probe --max-spend 6` on the uncommitted 6b.11 tree (its verify prompt carried a stray "." in one line, removed before the commit), judged → `2026-12-04T124345_answer_agent_development-probe-tuning.json`. 0 errors, 0 fallbacks; 72 questions took the simple route, 37 the complex route (all 37 with planner wording, no templates), 14 stopped before research. Paired with checkpoint 6b-B's agent run (211645) on the 123 questions: one run per arm, an indicative read under ADR 0060; A10's verdict waits for checkpoint 6b.

| Run | Outcome | A3 refuse | A4 false refusal | Confidently wrong | Cost median / p95 | Seconds median / p95 |
|---|---|---|---|---|---|---|
| agent 6b-B (211645) | 0.789 (97/123) | 11/12 | 7/107 | 14/105 | $0.0020 / $0.0047 | 14.8 / – |
| agent 6b.11 (124345) | 0.740 (91/123) | 11/12 | 3/107 | 14/105 | – / $0.0062 | 15.3 / 33.9 |
| ... simple route (72) | 0.667 (48/72) | | | 9/68 | $0.0020 / $0.0052 | 14.0 / 27.8 |
| ... complex route (37) | 0.784 (29/37) | | | 5/37 | $0.0049 / $0.0146 | 23.0 / 39.9 |

- **Paired** (A 6b-B, B 6b.11): outcome −0.049 [−0.106, +0.000] (3 better, 9 worse, p = 0.15); correct +0.016 [−0.016, +0.049] (11 better, 7 worse); numbers +0.000 (5 and 5). Inside noise. All 9 worse moved answer → partial, at verify, not search.
- **Run-to-run noise:** the simple route's code is unchanged but for one generate prompt line, and it moved 51 → 48 of 72; the complex route moved 32 → 29 of 37.
- **The starved questions got evidence:** cmp-010 and cmp-011 went refuse → partial (correct up on cmp-010), my-011 refuse → partial (its expected outcome). False refusals fell from 7 to 3.
- **Two new failure shapes on the complex route:** a comparison sentence citing both companies' figures passes verify's 3-citation cap (cmp-001: 4 ids, dropped); and `calculate` nearly stopped (1 call, against 16 at 6b-B), since code fetches the figures and generate's own calculations use them instead. my-013's 111.32% was one of those and is right; verify's model redid it from rounded inputs (1.53조원) and dropped it (corrected at task 6b.12a, ADR 0076).
- A9 per route (ADR 0061 decision 9): simple p95 $0.0052 (≤ $0.02), complex $0.0146 (≤ $0.05). Tool calls: `search_filings` 228, `get_financials` 60, `calculate` 1; the turn cap twice.
- Spend: agent $0.36, judge $0.80 (plan row: $7.2, 80M Voyage).

### Task 6b.10e: `get_report_facts` (ADR 0073)

`uv run --group embed python -m evals.answer --agent --set development --ids num-004 num-005 num-006 num-007 cmp-007 my-001 fu-003 ev-002` (the 8 Korean `ds002` questions) on the uncommitted 6b.10e tree, judged → `2026-12-04T173350_answer_agent_development.json`, the second of the two reads ADR 0060 decision 8 allows. The first read (before the report-name fix below; not kept) scored the same outcome and 6/8 numbers. Paired with 6b.11's run (124345) on these 8, one run per arm: indicative only, the binding read is checkpoint 6b's.

- **Scores:** outcome 0.75 (6/8), A5 numbers 7/8, A2 20/20, confidently wrong 1/8, 0 errors. Paired: correct 1 better (num-006), 0 worse; outcome 0 better, 1 worse (ev-002, answer → partial); numbers the same 8. Short of the counts rule (2 better, none worse).
- **Report facts used:** cited in 6 of the 8 answers (17 citations, counted apart from statement data).
- **What the first read found:** a year before a report's name ("2024년 사업보고서의 기초 수량") was read as the amount's period, so an opening value (the year before) failed the period check. Fixed before the second read (ADR 0073 decision 6).
- **What the rule drops (as written):** ev-002 adds common and preferred shares in its text (7,617,914주, 4,665,868주) instead of calling `calculate`; num-006 gives a 50.9% stake from a passage in a claim citing a share-count fact (ADR 0073's open question).
- Spend: agent $0.03, judge $0.06 per read.

### Task 6b.12: the browsing tools (ADR 0075)

`uv run --group embed python -m evals.answer --agent --set development --ids text-001 … ev-007` (the 23 Korean text, partial and event development questions, ADR 0060 decision 8's target for the section tools), judged, one run per arm: without the tools on commit 916f898 (`2026-12-04T181933_answer_agent_development.json`), with them on the uncommitted 6b.12 tree (`2026-12-04T182942_answer_agent_development.json`). The first of the two indicative reads ADR 0060 decision 8 allows; the binding read is checkpoint 6b's.

- **Paired (B with − A without):** correct +0.109 [+0.000, +0.217] (6 better: ev-001, ev-006, my-011, text-001, text-002, text-006; 1 worse: ev-003; p = 0.125). Outcome −0.043 [−0.217, +0.087] (1 better, 2 worse: ev-003, text-008). Numbers +0.000 on 14 (1 and 1). Inside the keep rule's bounds (gain ≥ 0.02, lower bound ≥ −0.03): indicative pass.
- **Use:** 17 browsing calls on 7 questions (`read_section` 7, `list_filings` 3, `list_sections` 3; my-011 6). Four of the six better questions used them; ev-001, ev-006 and the worse ev-003 didn't, so part of the gain is run noise.
- **Evidence verdicts unchanged** (18 figure, 9 cutoff, 2 no-passage passes and fails in both arms): no loop rested on a read alone.
- Cost $0.081 → $0.097 for the 23 (p95 $0.0059 → $0.0069, max $0.0146); 0 errors. Spend: agent $0.18, judge $0.40 for both arms (plus about $0.04 on a stopped first start of the without arm).

### Task 6b.12a: comparison citations and calculation arithmetic (ADR 0076)

`uv run --group embed python -m evals.answer [--agent] --set development --ids cmp-001 … cmp-017 my-001 … my-013` (the 30 Korean comparison and multi-year development questions, tuning questions under ADR 0060 decision 5) on the uncommitted 6b.12a tree, judged: agent `2026-12-05T154618_answer_agent_development.json` (`--max-spend 1.5`), pipeline `2026-12-05T155414_answer_development.json` (`--max-spend 1.0`). 0 errors. Paired with the last runs of these 30 (agent: 6b.11's 124345; pipeline: 6b.8's 162931, an older commit, so its pairing mixes in everything since). One run per arm: a tuning read, not a keep read.

| Run | Outcome | A4 false refusal | A5 numbers | Confidently wrong | Cost median / p95 |
|---|---|---|---|---|---|
| agent 6b.11 (124345), these 30 | 0.733 (22/30) | | | 4/30 | |
| agent 6b.12a (154618) | 0.900 (27/30) | 0/30 | 18/22 | 6/30 | $0.0047 / $0.0180 |
| pipeline 6b.8 (162931), these 30 | 0.767 (23/30) | | | 4/30 | |
| pipeline 6b.12a (155414) | 0.667 (20/30) | 3/30 | 17/22 | 2/27 | $0.0021 / $0.0033 |

- **The two defects:** `citation_cap` drops 1 → 0 (cmp-001 now answers); calculations dropped by verify's model for arithmetic redone from rounded amounts 1 → 0 in agent mode and 2 → 0 in pipeline mode (my-013 answers in both; pipeline cmp-015's old drop was the model's misreading, its claim now kept and judged correct).
- **Paired, agent:** outcome +0.167 [+0.000, +0.333] (6 better, 1 worse: my-009); correct +0.067 [−0.033, +0.167] (7, 3); numbers +0.091 (3, 1). **Pipeline:** outcome −0.100 [−0.300, +0.100] (3 better, 6 worse); correct +0.000 (3, 3); numbers +0.045 (2, 1). Inside noise; none of the pipeline's 6 worse questions dropped a claim for the cap or a calculation.
- **Confidently wrong, agent 4 → 6** (new cmp-002, cmp-006, cmp-010; gone cmp-011): none from these rules. cmp-002 compares a calculated margin with another company's raw figures (3 ids, inside the old cap too; generate's placeholder rule wasn't followed); cmp-006 calls total liabilities "debt burden"; cmp-010 a period read from the header only.
- Spend: agent $0.18 + judge $0.26; pipeline $0.06 + judge $0.20.

### Task 6b.13: `get_table` and its render (ADR 0077)

`uv run --group embed python -m evals.answer --agent --set development --ids <the 64 Korean development questions with gold figures> --table-render <arm> --max-spend 2.0`, judged, one run per arm, both arms of a read on the same uncommitted tree. ADR 0060 decision 8's target and metric (`number`); the two indicative reads it allows, their order and decision fixed before either ran (ADR 0077 decision 5). 0 errors in all four runs.

| Read | Arm A | Arm B | number B − A | correct | outcome | Confidently wrong A → B | `get_table` used |
|---|---|---|---|---|---|---|---|
| 1: render | plain (`190214`) | labelled (`192442`) | +0.047 [−0.047, +0.141] (6 better, 3 worse) | +0.039 [−0.031, +0.117] | −0.031 | 9 → 10 | 1 question per arm (cmp-007) |
| 2: the tool | off (`204533`) | plain + piece marks (`202353`) | −0.094 [−0.188, +0.000] (2 better, 8 worse) | −0.039 [−0.086, +0.008] | −0.016 | 6 → 8 | 2 questions (num-008, cmp-007) |

- **Both fail the keep rule** (lower bound under −0.03): plain stays the render, and `get_table` is off by default (`tools.TABLE_RENDER`); the switch stays for checkpoint 6b's binding read.
- **The tool is barely used.** Read 1 called it on 1 of 64 questions, so its difference is run noise. Marking split pieces in passage headings (owner's call after read 1) raised that to 2. Neither of read 2's two `get_table` questions is among its 8 worse ones, so its loss is mostly noise between runs (A5 across the three runs with `get_table` on: 0.734, 0.781, 0.719; off 0.812).
- **Why so rarely:** 3.5% of stored tables are split (3,969 of 114,221), and `get_financials` and `get_report_facts` already supply most gold figures.
- Spend: agent $0.81, judge $1.43 for the four runs.

### Task L.6: the lean agent against today's agent

The 64 Korean development questions with gold figures (6b.13's ids), all runs at `99c0cf9` (clean). Today's agent: `uv run --group embed python -m evals.answer --agent --set development --ids <the 64> --max-spend 2.0`, judged, 3 runs (`213727`, `220128`, `222411`). Lean: `uv run --group embed python -m evals.lean --set development --ids <the 64> --max-spend 7`, **1 run** (`235856`; owner, 2026-12-06: one lean run instead of three, so lean's own run-to-run spread is unknown; today's agent's spread is the noise yardstick). 0 errors in all four. Held-out set closed. Read fixed before the runs (owner, 2026-12-06): lean wins if neither `number` nor `outcome` is clearly worse (paired interval not below zero) **and** its `number` mean is at least today's.

| | Today's agent (3 runs) | Lean (1 run) | Paired, lean − today |
|---|---|---|---|
| `number` (A5) | 0.854 (0.906, 0.812, 0.844) | 0.781 | −0.073 [−0.193, +0.031] (12 better, 11 worse) |
| `outcome` | 0.859 (0.891, 0.844, 0.844) | 0.953 | +0.094 [+0.026, +0.172] (14 better, 3 worse) |
| Cost a question (model) | $0.0033 | $0.049 (p50 $0.031, max $0.23) | about 15× |
| Seconds a question, mean | 18.7 | 13.6 (p95 28) | |

- **By the rule fixed in advance, lean does not win this read:** `number` isn't clearly worse, but its mean is below today's. `outcome` is clearly better. L.7 is the owner's call.
- **Most of lean's figure deficit traces to its own number check.** 9 of its 14 figure misses are answers where the check cut sentences (18 answers had a cut). In rq-005 and rq-007 the cut sentence carried the gold figure: the model wrote `…입니다. [id] 다음 문장…` on one line, and `check.sentences()` gave the `[id]` to the next sentence, so the first looked uncited. The record keeps only the cut count, so the other 7 aren't confirmed. Today's agent got 9 of lean's 14 misses right in all 3 runs.
- **`outcome` flatters lean somewhat:** the agent sets its outcome label before the check cuts, so an answer whose key sentence was cut still counts as "answer".
- **The step limit bites:** 12 of 64 runs stopped at 12 steps (5 of the 14 misses). Mean 5.7 steps. Tool calls: `calculate_metric` 141, `search_filings` 83, `get_financials` 50, `get_report_facts` 33, `read_section` 3.
- **Ragas (lean only, description):** faithfulness 0.80 (n 60), factual correctness 0.43 (n 63), context precision 0.54, context recall 0.77, answer relevancy 0.63, agent goal accuracy 0.75; 5 metric calls failed. Factual correctness marks down correct answers that add claims the gold answer lacks (cmp-001 in L.5's run: correct, 0.27), so it isn't a fair accuracy read against today's agent.
- Spend: today's agent $0.63 + judge $1.11 for 3 runs; lean $3.11 + Ragas $1.08.

### Task L.6a: why the lean agent repeated tool calls

The step-limit stops in Task L.6 were mostly not research: with its evidence complete, the model called a tool again (`1+1`, the same expression, the same search) instead of answering. Three such conversations were frozen at that point and the next reply sampled 16 times per variant (Sonnet 5.5, 2026-12-07, $1.34; hand-run, no saved run file). Pointless tool calls:

| Frozen conversation | Reply format on, L.6's prompt | Reply format on, prompt line against placeholder calls | Format off, L.6's prompt | Format off, with the line |
|---|---|---|---|---|
| rq-002 | 11 / 16 | 13 / 16 | 0 / 16 | 0 / 16 |
| rq-005 | 13 / 16 | 6 / 16 | 0 / 16 | 0 / 16 |
| rq-008 | 16 / 16 | 3 / 16 | 0 / 16 | 0 / 16 |
| All | 40 / 48 | 22 / 48 | **0 / 48** | **0 / 48** |

- **Cause:** the structured final reply added in L.5 (`response_format`, the provider's JSON output) was bound to every call while the tools were usable. Why the model reacts this way isn't known; that the format triggers it is what the table shows.
- **Fix:** the agent replies in plain text, and one small call after the number check, with no tools, labels the outcome. Not chosen: the reply as a tool of its own (the model skipped it in 29 of 36 samples, 16 of 36 when told to use it, and Sonnet 5.5 rejects a forced tool choice); the format on a closing call with tools off (worked 36 of 36, but misses the prompt cache, about $0.03 more a question).
- **Live check** (`evals.lean --no-ragas`, uncommitted tree, development and tuning probes only; not a score): 27 questions, then 17 and 8 after later period-rule edits: no step-limit stop and no repeated call in any. The 12 questions that stopped at 12 steps in L.6 took 2–7. The 10 refusal and ask-back tuning probes were all labelled right. L.6c measures the 64 properly.
- **Period rules**, 4 runs each on the final code: num-007, fu-006, my-002, rq-005 and rq-007 all use the right periods. A tool's hint had to sit outside the data tags, whose content the prompt says never to follow.
- **Still missing in these checks:** num-005 (the calculator can't divide 원 by 명), text-004, and key sentences cut for having no citation of their own in some runs (num-008, my-006, ev-006, fu-004).

### Task L.6b: L.6's figures rescored

The figure scorer now reads a unit in brackets after its number (`117(단위: 백만원)`) and accepts a shown value within half a unit of the gold's last digit (47.25% against 47.2%). All four L.6 runs rescored the same way with `uv run python -m evals.answer rescore <run>` (no model call; `*_rescored.json` beside each run; the test set untouched).

| `number` (A5) | Before | After | Questions now right |
|---|---|---|---|
| Today's agent, `213727` | 0.906 (58/64) | 0.922 (59/64) | cmp-015 |
| Today's agent, `220128` | 0.812 (52/64) | 0.828 (53/64) | cmp-015 |
| Today's agent, `222411` | 0.844 (54/64) | 0.859 (55/64) | cmp-015 |
| Lean, `235856` | 0.781 (50/64) | 0.812 (52/64) | cmp-015, num-005 |
| Paired, lean − today | −0.073 [−0.193, +0.031] | −0.057 [−0.172, +0.042] (12 better, 10 worse) | |

- **L.6's read doesn't change:** lean's `number` mean is still below today's agent's, and still not clearly worse.
- **un-006 stays a miss for lean:** its North America figure now matches, but the answer never gives the second gold figure (Hyundai-Wia Alabama's sales).
- **Check on the rescore:** a saved answer of today's agent also holds its notes and source list, which were never scored, so only its claims are read. Under the old scorer that text gives the recorded number check on all 256 answers.
- Other saved runs keep the old scorer's figures: rescore one before pairing its `number` with a run made after this task.

### Task L.6c: the lean agent measured again

Lean after L.6a and L.6b on the same 64 questions: `uv run --group embed python -m evals.lean --set development --ids <the 64> --max-spend 7` at `4b522c3` (clean), **1 run** (`2026-12-07T132818_answer_lean_development.json`), 0 errors. Today's agent is L.6's three runs, rescored (Task L.6b), not run again. Held-out set closed. L.6a's fixes were made from misses on these same questions, so this shows the fixes work here, not how lean does on new questions.

| | Today's agent (3 runs, rescored) | Lean, L.6 (rescored) | Lean, L.6c | Paired, L.6c − today |
|---|---|---|---|---|
| `number` (A5) | 0.870 (0.922, 0.828, 0.859) | 0.812 | 0.875 (56/64) | +0.005 [−0.089, +0.089] (13 better, 6 worse) |
| `outcome` | 0.859 (0.891, 0.844, 0.844) | 0.953 | 0.812 (52/64) | −0.047 [−0.156, +0.057] (11 better, 11 worse) |
| Cost a question (model) | $0.0033 | $0.049 | $0.031 (p50 $0.026, max $0.092) | about 9× |
| Seconds a question, mean | 18.7 | 13.6 | 11.3 (p95 21) | |
| Steps a question, mean (max) | | 5.7 (12) | 3.5 (7) | |

- **No clear difference from today's agent** on either score. Against L.6's lean run `number` is +0.062 [−0.047, +0.172] (9 better, 5 worse), also within noise.
- **`outcome` fell against L.6's lean run (−0.141 [−0.250, −0.047]) because the label got stricter:** since L.6a an answer with a cut sentence is at most partial. With that rule applied to L.6's saved answers, L.6 scores 0.719 (46/64) against 0.812 now.
- **Step limit: 12 stays.** No question stopped at it (12 did in L.6) and none took more than 7 steps, so moving it would change nothing here.
- **Cut sentences: 16 in 9 answers** (36 in 18 in L.6). All 16 carry no citation at all. All 9 answers were expected to be `answer` and became `partial`: 9 of the 12 outcome misses. In cmp-004 and cmp-017 the cut sentence is an opening summary whose numbers stand cited further down; in my-005 and fu-003 the cut took the gold figures.
- **The 8 figure misses:** my-005 and fu-003 (cut, above); num-005 and cmp-007 (average pay: the calculator can't divide 원 by 명, and this time the agent didn't search for the table that prints it); qu-004 (별도 instead of 연결); text-004 (the 2024 lawsuit total, not the latest); un-006 (the second gold figure never given); par-005 (states the gold figure, but was labelled a refusal, which scores no figures).
- **Ragas (description only):** faithfulness 0.70 (n 58), factual correctness 0.45 (n 61), context precision 0.62, context recall 0.75, answer relevancy 0.62, agent goal accuracy 0.83 (n 63 each); 7 metric scores missing, and par-005, a refusal, isn't scored.
- Spend: lean $1.97 + Ragas $0.84.

### v2's reports on the report set (task L.10)

`uv run --group embed python -m evals.lean_reports` at `26ae46b` (clean), **1 run** (`2026-12-07T150336_report_lean.json`), 8 requests locked before the run, 0 errors. Eight reports show what goes wrong, not a rate to compare on.

| Measure | Result |
|---|---|
| Gold figures stated (and in the table) | 40 of 40 (40) |
| Cited chunks stored | 71 of 71 |
| Expected outcome | 3 of 8 |
| Parts the check removed | 1 |
| Ragas faithfulness, mean | 0.975 |
| Ragas answer relevancy, mean | 0.575 |
| Cost and time | $0.78 for the reports ($0.04–0.16 each), $0.04 for Ragas; 26 s a report |

What reading all eight reports showed:
- **All five outcome misses are complete reports labelled `partial`.** Their "not found" lists mostly name things the request didn't ask for (rep-002 and rep-004 the causes, rep-003 the result of one buyback, rep-007 a cost breakdown). In rep-001 one line is arguable (what drove net income) and one is a growth rate the agent could have calculated. The gap that was asked for (rep-008's 2027 target) is stated.
- **rep-007 asked in English and got a Korean report.** The request names the company in Hangul too, and any Hangul makes the agent read a request as Korean (`text_language`, written for the reranker's cutoff); answers use the same rule. No measure here scores the language, so reading found it.
- **rep-003's buybacks are right** (eight decisions and their amounts, checked against DART's data; no gold figure covers them), but "the rest were 1,000억원 each" cites one decision of the seven.
- **Style:** rep-002 writes some amounts in raw 백만원, and rep-008's row names repeat 연결 and 누적.
- **Relevancy reads low on good reports** (rep-003: 0.37 with every part covered): it compares the request with questions guessed back from the text, and a report answers many. Read it beside the reports, not alone.

#### The same eight after the two fixes (task L.10a)

Two changes: the reply language now follows the request's sentence, not any Hangul in it, and each "not found" line must quote the request's words, checked in code. Tuned on six new requests (all six as expected, hand-run, no saved file), then the locked eight unchanged at `ee2b240` (clean), **1 run** (`2026-12-07T151801_report_lean.json`), 0 errors. L.10's reports had been read before the fixes, so this shows that the two problems are gone on these requests, not how v2 does on unseen ones.

| Measure | L.10 | L.10a |
|---|---|---|
| Expected outcome | 3 of 8 | 8 of 8 |
| In the request's language | 7 of 8 (read by hand) | 8 of 8 |
| Gold figures stated (and in the table) | 40 of 40 (40) | 40 of 40 (40) |
| Cited chunks stored | 71 of 71 | 72 of 72 |
| Parts the check removed | 1 | 0 |
| Ragas faithfulness, mean | 0.975 | 1.0 |
| Ragas answer relevancy, mean | 0.575 | 0.603 |
| Cost and time | $0.78, 26 s a report | $0.73 ($0.04–0.15 each), 21 s a report; $0.04 for Ragas |

- **The one real gap is still stated** (rep-008's 2027 target), and it is the only "not found" line in the eight.
- **The small moves in Ragas, cost and time are within what one run can't tell apart;** only outcome and language were targeted.
- **Still there:** rep-003 says what "all" the buyback decisions had in common but cites one of the eight, as in L.10. The statement is true, and so are the eight amounts and share counts (checked against the filings).

### Checkpoint 6b: v1 and v2 compared

The development set and both probe halves (143 questions), **1 run each**, both at `1653275` (clean), 0 errors, held-out set closed. v1: `evals.answer --set development probe --half both --ragas` → `2026-12-08T132126_answer_development-probe-both.json`. v2: `evals.lean --set development probe` → `2026-12-08T152259_answer_lean_development-probe.json`. Differences are v2 − v1, paired, with 95% bootstrap intervals. Figures are read from the `*_rescored.json` files: after the runs the scorer learned two English formats (below), and both were rescored from their saved answers (`evals.answer rescore`, no model call).

**Targets** (SPEC §2; both sets unless noted)

| | v1 | v2 |
|---|---|---|
| A1 cited chunks stored | 231 of 231 | 302 of 302 (counted afterwards from the saved answers' ids) |
| A2 Ragas faithfulness, mean | 0.90, missed | 0.85, missed (rescored, below) |
| A3 refuses the unanswerable | 19 of 19 | 15 of 19 (0.79), missed |
| A4 false refusals | 11 of 117 (0.094) | 5 of 117 (0.043) |
| A5 asked figures right | 73 of 94 (0.78), missed | 84 of 94 (0.89) |
| A5, every gold figure | 67 of 94 | 84 of 94 |
| A6 asks back on ambiguous names (probes) | 6 of 6 | 5 of 6 |
| A8 `number` lookups (16), seconds p50 / p95; not gated yet | 10.6 / 19.7 | 8.4 / 21.4 |
| A9 cost a question, p50 / p95 | $0.0013 / $0.0031 | $0.027 / $0.069 (max $0.092) |

**A10: by question type.** Questions expecting a refusal or an ask-back are a group of their own, whatever their type. Lookups are `text`, `number` and `recent_quarter`; the rest are follow-ups, partials, query understanding and the answerable ones among `unanswerable`.

| Group (n) | Outcome right, v1 → v2 | Difference | Asked figures right, v1 → v2 | Difference | Seconds p50 | Cost p50 |
|---|---|---|---|---|---|---|
| Lookups (38) | 25 → 32 | +0.18 [+0.05, +0.32] | 24 → 28 of 30 | +0.13 [+0.03, +0.27] | 11.0 → 9.2 | $0.0014 → $0.032 |
| Comparisons (19) | 16 → 18 | +0.11 [+0.00, +0.26] | 17 → 16 of 17 | −0.06 [−0.18, +0.00] | 14.3 → 12.3 | $0.0019 → $0.027 |
| Multi-year (15) | 11 → 13 | +0.13 [−0.13, +0.40] | 7 → 8 of 8 | +0.12 [+0.00, +0.38] | 16.8 → 13.0 | $0.0025 → $0.043 |
| Events (9) | 5 → 7 | +0.22 [+0.00, +0.56] | 3 → 7 of 7 | +0.57 [+0.29, +0.86] | 12.1 → 13.6 | $0.0016 → $0.044 |
| Refusals and ask-backs (26) | 26 → 21 | −0.19 [−0.38, −0.04] | – | – | 1.3 → 6.8 | $0.0001 → $0.015 |
| The rest (36) | 27 → 28 | +0.03 [−0.14, +0.19] | 22 → 25 of 32 | +0.09 [−0.09, +0.28] | 10.1 → 7.3 | $0.0010 → $0.019 |
| **All (143)** | 110 → 119 | +0.06 [−0.01, +0.14] | 73 → 84 of 94 | +0.12 [+0.03, +0.20] | 11.0 → 8.9 | $0.0013 → $0.027 |
| Development (103) | 79 → 90 | +0.11 [+0.02, +0.19] | 63 → 71 of 77 | +0.10 [+0.01, +0.19] | 12.3 → 9.3 | $0.0014 → $0.027 |
| Probes (40) | 31 → 29 | −0.05 [−0.20, +0.10] | 10 → 13 of 17 | +0.18 [−0.06, +0.41] | 3.3 → 8.4 | $0.0001 → $0.027 |

**Ragas** on the 105 questions both answered, from the `*_rescored.json` files:

| Metric | v1 | v2 | Difference |
|---|---|---|---|
| Answer accuracy | 0.69 | 0.68 | −0.01 [−0.06, +0.04] |
| Agent goal accuracy | 0.68 | 0.73 | +0.06 [−0.04, +0.16] |
| Faithfulness | 0.90 | 0.86 | −0.04 [−0.09, +0.01] |
| Context precision | 0.72 | 0.60 | −0.12 [−0.20, −0.04] |
| Context recall | 0.87 | 0.81 | −0.05 [−0.12, +0.01] |
| Answer relevancy (description only) | 0.69 | 0.67 | −0.02 [−0.05, +0.01] |

- **Answer accuracy replaces factual correctness** (owner, 2026-12-08; `evals/ragas_scores.py`). Factual correctness never sees the question: its numerator counts the *reply's* claims that the gold text supports, so a reply naming the company scored 0 with the exact figure when the gold answer leaves the company out (num-007 and num-001-en in v1, num-009 in both), and more claims score higher. It gave v1 0.46 and v2 0.66 over the 105, and the same +0.20 gap on the 55 where both have the right outcome and every gold figure, so that gap says nothing about accuracy. The runs' original files keep it.
- **Checked before use**, with the rule set first: 10 right answers all scored 0.75 or more (mean 0.91), and the same 10 with one digit, year, unit or name changed all scored 0.25 or less (mean 0.09). Nine of the ten are figure questions.
- **On all scored answers** it averages 0.78 (v1) and 0.71 (v2) where the code checks pass, 0.48 and 0.47 where they don't. It rated 11 passing answers 0.25 or less. Read by hand: 1 is a real error the code checks can't see (v2 text-001-en says the company monitors "rather than hedging", but it uses currency forwards), 4 are incomplete or arguable (v2 cmp-010, my-003-en, my-010; v1 pr-c1-j), and 6 are right (v2 fu-001, fu-001-en, my-008, pr-c1-j; my-009 in both). It is harsh on follow-ups and on long answers that add facts gold lacks, which v2 writes more of.
- **Answer relevancy doesn't tell right from wrong here:** right and wrong answers average the same (v1 0.68 and 0.70, v2 0.68 and 0.67). It compares the question with one guessed from the answer, sometimes in English for a Korean answer, and a changed year barely moves it (0.92 similar). English questions score about 0.83, Korean about 0.65.

- **v2 gets more figures right; v1 is better at refusing and asking back, and costs about a twentieth.** v2's lead on outcome over all questions is within noise.
- **v2's four missed refusals made nothing up** (un-001, un-008, pr-b1-j, pr-b2-j): each says the asked figure isn't available, then offers related ones, and is labelled `partial`. Its missed ask-back (pr-e3-t, "LG") compared two LG companies and said so.
- **v1's misses, read the same way.** Its 33 wrong outcomes: about 10 are right answers labelled `partial`, 5 are mixed, 18 are real (11 of them refusals). Its checks cause many: the verify model slipped a unit and dropped right sentences (text-002, text-008: 412,339백만원 is 4,123.4억원), "January to September 2026" is refused as naming the year only (fu-006, fu-006-en, rq-001-en, rq-003-en), and a number quoted from the question drops the correction (pr-c2-t, pr-c2-j). v1 is frozen, so these are recorded, not fixed. Of its 21 figure misses 14 are real, 1 is near (ev-002), and 6 leave out a gold figure the question didn't plainly ask for (ev-003, ev-006, fu-006, rq-001-en, ev-001-en, pr-k2-t).
- **v2's 10 figure misses, read by hand: 4 are right answers.** par-005 and un-005 state the gold figure but were labelled refusals, which score no figures; pr-d1-j gives gold's sum as its two parts; pr-d1-t is 1천원 off gold. The other 6 are real, among them par-003 and pr-b3-t (2021 and 2022 "not on file", though the 2023 report prints them) and pr-d2-t (sales per employee 1,000 times too high).
- **Reading the misses changed no score.** Counting the arguable ones as right would give v1 79 and v2 88 of 94: both rise, and v2 still leads. Only misses were read, so wrong answers scored as right are not looked for here.
- **The scorer's two formats:** an English unit in brackets ("117 (in millions of won)", num-005-en), and an English headcount whose unit is in a table's column header or in "headcount rose from … to …" (my-001-en, both pipelines). Tests hold the wrong number, unit and column as misses. As before, the scorer doesn't check which year or company a figure is given for.
- **v2's 24 outcome misses, read by hand:** 8 are right answers with the wrong label (text-002, par-005, un-005, ev-003, pr-c1-t, pr-c2-t, pr-c3-t, pr-k2-j), 6 turn on a rule (the four refusals above; pr-d1-t and pr-d1-j calculate an EBITDA gold leaves uncalculated), 4 are mixed, 6 are real.
- **v2's faithfulness, context precision and context recall were scored again** (owner, 2026-12-08). Ragas had read v2's figures and passages without the company and report the agent saw beside them; v1's carry both. `evals.lean` now passes the label, and the saved tool calls were replayed to rebuild the sources (`evals.ragas_rescore` repeats this and the answer accuracy scoring; the judge is a model, so scores land near these, not exactly on them). Over v2's 112 scored answers: faithfulness 0.72 → 0.85, context recall 0.73 → 0.81, context precision 0.61 both times. v2's context precision is the one Ragas difference outside noise. v2's scores on these three metrics in L.6, L.6c and L.8 still lack the label.
- **The staged agent**, from its existing run (`2026-12-04T124345`, an uncommitted tree, an older commit; figures rescored with today's scorer, `*_rescored.json`; 123 questions, not a paired read): outcome 91 of 123, asked figures 60 of 86, A3 11 of 12, A4 3 of 107, p50 15.3 s and $0.0024. On the same 123, v1 has 95, 68 of 86, 12, 9, 11.5 s and $0.0014; v2 has 104, 77 of 86, 10, 4, 9.3 s and $0.027.
- **v2's reports** are scored on their own set: tasks L.10 and L.10a, above.
- **Limits:** one run each, so run-to-run noise isn't measured; the groups are small, and their intervals are description only. Development questions were used to fix both pipelines. Some rerank results came from the disk cache, so times on new questions may be longer.
- Spend: v1 $0.19 + Ragas $1.10, v2 $4.63 + Ragas $1.66, the ten rescored answers $0.04, the full rescore $1.13, answer accuracy and its checks $0.17: $8.92.

### Task L.17: v2's labels and number check

A live check on 27 new questions, none from the locked sets, on L.17's uncommitted tree over `3951c13`; not a score. Checkpoint 6b's v2 scores are from before it.

- **Labels:** 26 of the 27 had an expected label. The new wording gets all 26, the old wording 18 on the same replies: it called four "not available, but here are related figures" replies and three events that never happened refusals, and a fourth such event a partial. The wording was changed once, after the first 22 questions, for one of those events; those replies were then labelled three times each with no change, and the last five questions, unseen, were all right (old wording: 1 of 5).
- **pr-d2-t, 1,000 times too high:** the calculator refuses won divided by people, so the agent typed 1,563 employees as `1.563`, and the check trusts every calculation result. A typed number is now whole and at most 12. The division it wanted now works (below).
- **Corrections:** the question's own number no longer gets a correcting sentence cut; nothing was cut in the 27.
- **Per employee:** won now divides by a headcount, on 별도 amounts only, since DART's employee table covers the company without its subsidiaries; total pay by headcount stays refused (L.6f). DART's stored figures are 연결 only, so `get_financials` now points a 별도 request to the report's own statements. Eight new live questions: in the first four per-employee ones the comparison of two companies reasoned from 연결 sales and gave no figure; after the pointer it and three more (one of them a plain 별도 figure) were right.
- **Expected refusals may also be partials** (owner, 2026-12-08), for both pipelines. Gold expects `refuse` on 19 development and probe questions. v2's saved checkpoint 6b replies to them say the asked figure isn't there, most with related figures: labelled again (measured, not tuned on), about 12 are now `partial`, where the saved labels had 4. The scorer now takes a refusal or a partial there; the sets are unchanged. On checkpoint 6b's saved labels, A3 would be 19 of 19 for v1 and for v2 (15 of 19 as scored then), and v2 gains 4 right outcomes. Known limit: a partial that did state the asked figure would pass too.
- Runs saved before this hold the strict outcome, the checkpoint 6b tables above included: don't pair one with a newer run on `outcome` without rescoring it.
- **Rescored (task 9.2, `evals.answer rescore`):** v1's checkpoint 6b run doesn't change on any question (it refused all 19 outright), so its `*_rescored.json` pairs with newer runs as it is. v2's would go from 119 to 123 of 143; not saved, since step 9 runs v2 again.
- Spend: about $1.60.

### Task L.19: v1 and v2 on the research set

The 24 locked research questions (ADR 0079), **1 run each**, both at `24b0e3d` (clean, after L.17), 0 errors, neither stopped by its spend limit. v1: `evals.answer --set research --ragas` → `2026-12-08T192321_answer_research.json`. v2: `evals.lean --set research` → `2026-12-08T200600_answer_lean_research.json`. Differences are v2 − v1, paired, with 95% bootstrap intervals. Never merged with the development or held-out scores.

| Type (n) | Outcome right, v1 → v2 | Asked figures right, v1 → v2 | Single figures found, v1 → v2 | Answer accuracy, v1 → v2 | Seconds p50 | Cost p50 |
|---|---|---|---|---|---|---|
| `grid` (6) | 1 → 6 | 3 → 6 of 6 | 39 → 51 of 51 | 0.54 → 0.79 | 20.9 → 10.6 | $0.0032 → $0.045 |
| `find_explain` (6) | 1 → 5 | 2 → 6 of 6 | 4 → 11 of 11 | 0.42 → 0.92 | 19.2 → 15.4 | $0.0021 → $0.050 |
| `what_why` (6) | 1 → 5 | 4 → 6 of 6 | 13 → 16 of 16 | 0.40 (5) → 0.58 | 27.0 → 23.2 | $0.0041 → $0.081 |
| `event_trace` (6) | 2 → 6 | 3 → 5 of 5 | 12 → 14 of 14 | 0.50 → 0.79 | 13.5 → 11.4 | $0.0020 → $0.047 |
| **All (24)** | **5 → 22** | **12 → 23 of 23** | 68 → 92 of 92 | 0.47 (23) → 0.77 | 19.4 → 15.3 | $0.0026 → $0.052 |
| **Difference** | **+0.71 [+0.54, +0.88]** | **+0.48 [+0.30, +0.70]** | | +0.32 [+0.21, +0.43], on the 23 both answered | | |

Other Ragas metrics, on the same 23: agent goal accuracy 0.13 → 0.74 (+0.61 [+0.39, +0.83]), context recall 0.68 → 0.90 (+0.22 [+0.11, +0.33]), faithfulness 0.85 → 0.90 (+0.05 [−0.02, +0.14]), context precision 0.60 → 0.43 (−0.17 [−0.27, −0.06]), answer relevancy (description only) 0.71 → 0.65.

- **v2 leads clearly on multi-step questions, at about 20 times v1's cost.** No question went to v1 on outcome or figures.
- **`grid` is not the control ADR 0079 meant it to be.** v1 makes at most 6 searches a question (`retrieve.MAX_SEARCHES`, set when the development set needed 3), and a grid of three companies over three years needs 9. The limit cut searches on 7 questions (rs-g1, rs-g2, rs-g4, rs-g5, rs-f1, rs-f2, rs-f6). It is part of v1's design, so the scores stand, but this set can't say how v1 does on large grids without it.
- **The limit doesn't explain the gap.** On the other 17 (a split made after the runs, so description only): outcome 4 → 15 (+0.65 [+0.41, +0.88]), asked figures 9 → 16 of 16 (+0.44 [+0.19, +0.69]).
- **v1's 19 outcome misses, every answer read:** 18 are `partial` where an answer was expected.
  - 8 didn't find the second half: the stated reason (rs-w2, rs-w3, rs-w4, rs-w5) or what came later (rs-f3, rs-e1, rs-e4, rs-e5).
  - 6 hit the search limit. rs-g1 and rs-g2 still have all nine figures, from the structured data, and then say three were not searched for.
  - 2 lost a right sentence to v1's own checks (rs-f4, a sign check; rs-e3).
  - 1 is a right answer labelled `partial` because a subsidiary it names isn't a covered company (rs-f5); 1 left the middle year out of its periods (rs-g3); 1 refused the whole question over its one unanswerable part (rs-w6).
- **v2's 92 of 92 was read by hand,** since the scorer doesn't check which company or year a figure is given for: each is given for the right one.
- **v2's two outcome misses:** rs-w2 is real (it says the filing gives no reason for 2024; it does). rs-f5 is right but labelled `partial`, after the number check cut two right sentences. The filing writes "21조 8,721억" with no 원, which is probably why; not tested.
- **What v2's scores hide:** rs-e3 infers the previous largest shareholder, and says so, where the filing states it. rs-g1's Korean answer opens with a stray English sentence about its own working.
- **v1's are generous in places too:** rs-f6 and rs-e6 expect `partial` and got it, but rs-f6 never names the company and rs-e6 misses the moving date. Counting right answers with the wrong label (rs-g1, rs-g2, rs-f5 for v1; rs-f5 for v2) would give 8 and 23 of 24.
- **Nothing was changed because of this run** (ADR 0079 decision 8). Its second read at checkpoint 9 was dropped (ADR 0080).
- **Limits:** one run each; 24 questions, six a type; the writer had read both pipelines' checkpoint 6b misses (ADR 0079).
- Spend: v1 $0.07 + Ragas $0.30, v2 $1.30 + Ragas $0.51: $2.18 of the $4 agreed.

### Final scoring: v1 and v2 (task 9.3, ADR 0080)

**1 run each**, 0 errors, none stopped by its spend limit. The three new runs are on one clean commit (`dfba2d5`), with the answer code frozen at `196e2aa`:

- v2 on the development set and both probe halves (143), no Ragas: `2026-12-09T102634_answer_lean_development-probe.json`. Read against v1's checkpoint 6b run (`2026-12-08T132126_answer_development-probe-both_rescored.json`, at `1653275`).
- v1 on the held-out set (20), with Ragas: `2026-12-09T121408_answer_held_out.json`.
- v2 on the held-out set, with Ragas: `2026-12-09T123509_answer_lean_held_out.json`.

Differences are v2 − v1, paired, with 95% bootstrap intervals. Expected refusals may also be partials (L.17).

**Targets** (SPEC §2). The targets are read on the 143; the held-out set is reported beside them and never merged (ADR 0020).

| | v1, 143 | v2, 143 | v1, held-out | v2, held-out |
|---|---|---|---|---|
| A1 cited chunks stored | 231 of 231 | 313 of 313 | 35 of 35 | 41 of 41 |
| A2 Ragas faithfulness, mean | 0.90, missed | not scored again | 0.91 (15 answers) | 0.80 (19 answers) |
| A3 declines the unanswerable | 19 of 19 | 19 of 19 (8 refusals, 11 partials) | 1 of 1 | 1 of 1 |
| A4 false refusals | 11 of 117 (0.094) | 1 of 117 (0.009) | 4 of 19 (0.21) | 0 of 19 |
| A5 asked figures right | 73 of 94 (0.78), missed | 86 of 94 (0.91) | 11 of 18 (0.61) | 16 of 18 (0.89) |
| A5, every gold figure | 67 of 94 | 86 of 94 | 10 of 18 | 16 of 18 |
| A6 asks back on ambiguous names (probes) | 6 of 6 | 5 of 6 | – | – |
| A8 `number` lookups, seconds p50 / p95; not gated yet | 10.6 / 19.7 (16) | 7.6 / 17.1 (16) | 10.0, 12.8 (only 2) | 10.0, 12.3 (only 2) |
| A9 cost a question, p50 / p95 | $0.0013 / $0.0031 | $0.028 / $0.071 (max $0.102) | $0.0009 / $0.0026 | $0.029 / $0.053 (max $0.067) |

v2's A1 is counted afterwards from the saved answers: each chunk once per question, figure cells included.

**A10: by question type, on the 143** (`evals.compare --by-type`; groups as at checkpoint 6b)

| Group (n) | Outcome right, v1 → v2 | Difference | Asked figures right, v1 → v2 | Difference | Seconds p50 | Cost p50 |
|---|---|---|---|---|---|---|
| Lookups (38) | 25 → 36 | +0.29 [+0.16, +0.45] | 24 → 29 of 30 | +0.17 [+0.03, +0.30] | 11.0 → 8.2 | $0.0014 → $0.029 |
| Comparisons (19) | 16 → 18 | +0.11 [−0.11, +0.32] | 17 → 16 of 17 | −0.06 [−0.18, +0.00] | 14.3 → 10.7 | $0.0019 → $0.028 |
| Multi-year (15) | 11 → 14 | +0.20 [−0.07, +0.47] | 7 → 8 of 8 | +0.12 [+0.00, +0.38] | 16.8 → 12.0 | $0.0025 → $0.043 |
| Events (9) | 5 → 8 | +0.33 [+0.00, +0.67] | 3 → 7 of 7 | +0.57 [+0.29, +0.86] | 12.1 → 12.0 | $0.0016 → $0.046 |
| Refusals and ask-backs (26) | 26 → 25 | −0.04 [−0.12, +0.00] | – | – | 1.3 → 6.5 | $0.0001 → $0.016 |
| The rest (36) | 27 → 33 | +0.17 [+0.00, +0.33] | 22 → 26 of 32 | +0.12 [−0.06, +0.31] | 10.1 → 6.2 | $0.0010 → $0.017 |
| **All (143)** | 110 → 134 | +0.17 [+0.08, +0.25] | 73 → 86 of 94 | +0.14 [+0.04, +0.23] | 11.0 → 7.8 | $0.0013 → $0.028 |
| Development (103) | 79 → 97 | +0.17 [+0.09, +0.27] | 63 → 72 of 77 | +0.12 [+0.03, +0.21] | 12.3 → 8.3 | $0.0014 → $0.028 |
| Probes (40) | 31 → 37 | +0.15 [+0.00, +0.33] | 10 → 14 of 17 | +0.24 [+0.00, +0.47] | 3.3 → 7.6 | $0.0001 → $0.027 |

**Held-out beside development**

| | Outcome right, v1 → v2 | Difference | Asked figures right, v1 → v2 | Difference | Seconds p50 | Cost p50 |
|---|---|---|---|---|---|---|
| Development (103) | 79 → 97 | +0.17 [+0.09, +0.27] | 63 → 72 of 77 | +0.12 [+0.03, +0.21] | 12.3 → 8.3 | $0.0014 → $0.028 |
| Held-out (20) | 14 → 20 | +0.30 [+0.10, +0.50] | 11 → 16 of 18 | +0.28 [+0.11, +0.50] | 10.0 → 10.0 | $0.0009 → $0.029 |

The held-out groups by type hold 1 to 7 questions each, too few to read.

**Ragas, held-out,** on the 15 questions both answered (v1 refused 4 that v2 answered; the expected refusal isn't scored):

| Metric | v1 | v2 | Difference |
|---|---|---|---|
| Answer accuracy | 0.80 | 0.70 | −0.10 [−0.20, −0.02] |
| Agent goal accuracy | 0.60 | 0.87 | +0.27 [+0.00, +0.53] |
| Faithfulness | 0.91 | 0.83 | −0.09 [−0.17, −0.01] |
| Context precision | 0.77 | 0.54 | −0.24 [−0.41, −0.06] |
| Context recall | 0.83 | 0.71 | −0.12 [−0.28, +0.03] |
| Answer relevancy (description only) | 0.60 | 0.58 | −0.03 [−0.07, +0.02] |

- **v2 gets more outcomes and figures right on both sets; v1 costs about a twentieth to a thirtieth.** On refusals and ask-backs the two are now level within noise (26 and 25 of 26), where checkpoint 6b had v1 ahead under the stricter rule.
- **v2's lead holds on questions nobody tuned on.** Its held-out scores are near its development ones; v1's are lower, figures most of all. With 20 questions, v1's drop may be chance (its outcome rate's own interval is 0.48 to 0.86).
- **Ragas points the other way where both answered:** v1 scores higher on answer accuracy, faithfulness and context precision. At checkpoint 6b answer accuracy was level over 105 questions, and the judge was found harsh on long answers that add facts gold lacks, which v2 writes more of. Whether that explains these 15 hasn't been checked.
- **v2's 20 of 20 is the label (answer, partial, refuse), not proof that every answer is right:** two of its figures are misses (ho-001, ho-002, which v1 misses too).
- **v1's 6 held-out outcome misses:** 4 refusals (ho-005, ho-013, ho-015, ho-016) and 2 partials where gold has a full answer (ho-002, ho-020). The misses of all three runs are read by hand in task 9.5.
- **Limits** (ADR 0080): one run each, so run-to-run noise isn't measured, and small differences aren't read as real. On the 143, v1 and v2 come from different commits and days. Both pipelines were fixed on development questions, and v2's last fixes came from reading its misses on these same 143, so that score may flatter it. No Ragas on the 143 for today's v2: checkpoint 6b's describes it before its last changes. A partial that wrongly stated the asked figure would still pass A3. Times are from the owner's machine. Nothing here says how much each part of v2 contributes.
- Spend: $4.61, then v1 $0.03 + Ragas $0.12, v2 $0.65 + Ragas $0.26: $5.66.

### Judge check: the owner against Ragas answer accuracy (task 9.4)

The owner marked 20 saved checkpoint 6b answers right, partly or wrong against the gold answer, blind to the pipeline and the judge's score (`evals.hand_check`, sheet in `evals/hand_check/sheet.md`). Fixed before marking: 10 answers per pipeline, 3 the judge scored low, 3 middle and 4 high, drawn with a fixed seed; the judge's 0 and 0.25 read as wrong, 0.5 as partly, 0.75 and 1 as right. Three marks were written in other words and settled by the owner: two "partial" (partly), one "wrong or partly" (partly).

| | Agree | Owner: right / partly / wrong | Judge: right / partly / wrong |
|---|---|---|---|
| v1 (10) | 5 | 7 / 3 / 0 | 4 / 3 / 3 |
| v2 (10) | 4 | 9 / 1 / 0 | 4 / 3 / 3 |
| **All (20)** | **9** | 16 / 4 / 0 | 8 / 6 / 6 |

- **Each of the 11 disagreements has the judge lower than the owner, never higher.** Where the judge said right (8), the owner agreed every time.
- **The owner said right where the judge said wrong on three** (v2 my-008, my-009, fu-001): long multi-year answers that add facts gold lacks, and a follow-up that also restates the earlier turn. Checkpoint 6b's reading found the same three right. In my-009 the reply still lists 슈링크 among 2025's main products, while gold says it left 2025's product table, so that one is arguable.
- **One step apart, eight:** judge partly, owner right on v2 fu-006, num-008 and fu-005 and v1 ev-002 and my-013; judge wrong, owner partly on v1 pr-d1-j, pr-d2-t and text-002.
- **For the comparison:** answer accuracy reads lower than a person would, and here about as much for v1 as for v2. So it doesn't by itself explain v1's lead on the 15 held-out questions. The sample is too small to rule a pipeline gap in or out.
- **Limits:** one person, 20 answers, spread over the judge's scores on purpose, so 9 of 20 is not the agreement rate over all answers. The writing style can still give the pipeline away. The owner marked against the gold answer, not the filing.

### The final runs' misses, read by hand (task 9.5)

Each outcome and figure miss in task 9.3's three runs, read against the gold answer and, where they differ, the filing. Sorted as at checkpoint 6b: **real**, a **right answer** the label or scorer marked wrong, **turns on a rule**, or **mixed**. No score changes, and the frozen answer code doesn't change either (ADR 0080 decision 4). v1's misses on the 143 were read at checkpoint 6b, above.

| Run | Misses | Real | Right answer | Turns on a rule | Mixed |
|---|---|---|---|---|---|
| v2, 143: outcome | 9 | 1 | 4 | 3 | 1 |
| v2, 143: figures | 8 | 5 | 2 | 1 | – |
| v1, held-out: outcome | 6 | 5 | 1 | – | – |
| v1, held-out: figures | 7 | 5 | 2 | – | – |
| v2, held-out: figures | 2 | 1 | 1 | – | – |

**v2 on the 143** (13 questions):
- **Right answers labelled wrong:** text-002 and my-007 are complete and labelled `partial`. cmp-004's figures are right, but the check cut both rows of its table and left the header. ev-007 correctly says no such filing exists and is labelled a refusal. Two figure misses are right too: pr-d1-t is 1천원 off gold, and pr-d1-j gives gold's sum as its two parts.
- **Turn on a rule:** pr-d1-t and pr-d1-j calculate an EBITDA gold leaves uncalculated. pr-e3-t ("LG") compares both LG companies instead of asking which. qu-004 gives the 별도 figure, labelled as such, where gold's default is 연결.
- **Mixed:** text-004 lists the sanctions right but says it didn't read the litigation section, so the 39 cases and their 94,357백만원 are missing.
- **Real:** fu-003 (below). pr-b3-t says 2021 and 2022 aren't on file, though the 2023 report prints both: the same miss as at checkpoint 6b. un-006 gives 북미 but misses the Alabama subsidiary's own sales. cmp-007-en reaches the right answer (SK Hynix) from averages by gender, without the company-wide figures.

**v1 on the held-out set** (7 questions):
- **Real:** ho-002, the verify model's unit slip (below). ho-013 refuses "현백" as a company it doesn't cover: the abbreviation isn't in its names. ho-015 calls the popcorn question out of scope, where gold answers with concession sales. ho-005 and ho-016 refuse at the writing step after the score cutoff dropped every passage (10 and 5). ho-016's question has a false premise (the company made a profit) that the reply never reaches.
- **Right answers:** ho-020 gives both the reasons and the 1 : 0.4492620 ratio, but it's labelled `partial` because it notes 셀트리온헬스케어 isn't covered. The scorer doesn't read that ratio, written without a unit, or ho-001's "11곳" as gold's 11사.

**v2 on the held-out set** (2 figure misses): ho-001 is right (the same "11곳"). ho-002 is real: asked about "작년", it answers from the 2024 report although the 2025 report is in the corpus.

**The worst failures, for the write-up**
- **v2, fu-003: the check cut a right, cited answer.** Asked for 세아홀딩스's stake, v2 wrote "61.72% [id](보통주 22,135,633주 [id])". The check reads an id followed by "(" as a markdown link and skips it, so 61.72% looked uncited and both sentences were cut. The reply that was left gives no figure. Fix: read a bracket as a link only when its parenthesis holds a URL.
- **v2, pr-b3-t: two years called missing that are on file.** Each annual report also prints the two years before it, and v2 didn't look there for 2021 and 2022. Fix: a tool hint that a report's statements carry earlier years.
- **v2, held-out ho-002: last year's question answered from the year before.** Fix: tell the agent which annual report is the latest.
- **v1, held-out ho-002: the verify model got a unit wrong and dropped a right sentence.** It said 649,307백만원 is 64,930.7억원, not 6,493.1억원, and dropped the sentence giving the 기타 segment's sales. This is the same slip as text-002 and text-008 at checkpoint 6b. Fix: convert units in code before the model checks a claim.
- **v1, held-out ho-016: a false premise refused instead of corrected.** "Why did LIG make a loss last year?": it made a profit, but no passage cleared the score cutoff, so v1 refused. Fix: look up the structured figures before refusing a question that turns on a figure.
- **v1, held-out ho-013: a common short name not known.** "현백" is 현대백화점. Fix: add common short names to the company list.

Counting the right answers as right is description only, not a new score: v2 would have 138 of 143 outcomes and 88 of 94 figures; v1 15 of 20 held-out outcomes and 13 of 18 figures; v2 17 of 18 held-out figures. Only misses were read, so wrong answers scored as right weren't looked for.

### Ragas for both pipelines: ten development questions (task L.8)

The same ten questions through v1 (`evals.answer --ragas`, `2026-12-08T100348_answer_development.json`) and v2 (`evals.lean`, `2026-12-08T101212_answer_lean_development.json`), 1 run each, on L.8's uncommitted tree over `8bf51c0`. They check the scoring and price checkpoint 6b; ten questions say nothing about which pipeline does better.

| Mean over the 8 answered (the other two, an ask-back and a refusal, were right in both) | v1 | v2 |
|---|---|---|
| Faithfulness | 0.926 | 0.821 (n 6) |
| Factual correctness (recall) | 0.494 | 0.794 |
| Context precision / recall | 0.785 / 0.812 | 0.548 / 0.710 |
| Answer relevancy | 0.687 | 0.637 |
| Agent goal accuracy | 0.875 | 0.875 |
| Outcome right / asked figures right (all 10) | 8 of 10 / 5 of 6 | 9 of 10 / 6 of 6 |
| Spend: pipeline + Ragas | $0.016 + $0.087 | $0.343 + $0.114 |

- **Long answers went unscored.** Faithfulness failed on v2's two longest answers at Ragas's 4,096-token reply limit. The limit is now 16,000, as the report eval already had; the two questions run again were both scored (`2026-12-08T101642_answer_lean_development.json`, $0.17, limit 16,384). Runs at the old limit don't pair with later ones.
- **Limits of these scores.** Factual correctness looks strict on rounding: v1's 100.4% against gold 100.43% (num-002) scored 0.33, where our figure check passes it. Faithfulness marks down a true "this company isn't covered" (par-001: 0.5 and 0.0), which no filing states. One question moves a lot between runs: text-001's factual correctness in v2 was 1.0, then 0.2.
- **Checkpoint 6b's estimate:** 143 questions (103 development, 40 probes), one run each, at these per-question costs: v1 about $1.50, v2 about $6.50, **about $8 in all**. The probes should cost less, since refusals get no Ragas scores.

### Task L.6d: uncited sentences repaired, not cut

L.6c's 16 cut sentences all lacked a citation. Replaying its 9 cut answers showed why the repair turn left them: the model puts one [id] at the end of a passage, and the old note said a number was unsupported but not which result shows it, then had the whole answer rewritten, which repeated the habit and sometimes broke sentences that had passed (my-005). The note now names the results that show each number and asks for the other sentences unchanged. The check is as strict as before.

Live check on an uncommitted tree, hand-run with no saved run file, not a score (Sonnet 5.5, 2026-12-07, $1.77 in all):

| The 9 questions, 2 runs each | Before | After |
|---|---|---|
| Answers with a cut sentence | 10 / 18 | 1 / 18 |
| Sentences cut | 20 | 1 |
| `outcome` right | 7 / 18 | 15 / 18 |
| `number` right | 12 / 18 | 13 / 18 |
| Cost a question | $0.037 | $0.036 |

- **The added citations hold up:** read by hand against their sources in all 18 "after" answers, the numbers in the rewritten sentences are in the rows cited.
- **Outside the 64:** 13 English development questions, one run each: 5 answers took the repair turn, none had a cut, all 13 outcomes right.
- **What this doesn't fix:** qu-004 still gives the 별도 figure, now kept and labelled an answer (2 of the 15 right outcomes); num-005 still can't divide 원 by 명.
- **Found on the way, fixed in L.6e:** 7 of those 13 English questions were answered in Korean, some with no repair turn, so this change isn't the cause of those. Neither `outcome` nor `number` sees it.

### Task L.6e: English questions answered in English

L.6d's check found 7 of 13 English questions answered in Korean: the prompt's one line on language loses to the Korean filing text. For a question with no Hangul the system prompt now ends with a line to answer in English (LangChain's `dynamic_prompt`); a Korean question's prompt is unchanged, so L.6c's Korean scores still describe it. The number check also takes the question's language: an English answer quoting one Korean term used to be read as Korean, which left amounts like "995 won" unchecked.

Live check on an uncommitted tree, hand-run with no saved run file, not a score (Sonnet 5.5, 2026-12-07, $0.90): all 16 English development questions, 2 runs each.

- **Language:** 32 of 32 answers in English (before: 6 of 13, one run each).
- `outcome` right in 28 of 32, `number` in 20 of 26. The misses are num-005-en and cmp-007-en (average pay, as in Korean), my-001-en (below) and one cut in ev-003-en.
- **my-001-en is right but scored as a miss**, before this change too: its table gives all three headcounts, and the scorer wants a people word after an English number ("2,390 employees"). A scorer gap, fixed at checkpoint 6b.
- **The one cut is a misread:** "2024 recipients are probably employees" was taken for a count of 2,024 people by the shared English reader (`verify.read_people`). Not fixed here.
- Amounts are sometimes shown as the tools write them (3,368.2억원), usually with the won figure in English beside them.

### Task L.6f: company-wide average pay

num-005 and cmp-007 missed because DART's structured employee data gives average pay by segment and sex only. Dividing 원 by 명 in the calculator, the fix first suggested, would have been wrong: NC's 2025 pay over its year-end headcount is 109백만원, and the report prints 117백만원 (Samsung's and SK hynix's reports say they divide by an average headcount). `get_report_facts` now says so beside the employee facts and gives the search for the report's own table. One live run (cmp-007, uncommitted tree, $0.07; owner: one check only): both printed averages right (185 and 158백만원) and cited. num-005 and the English pair weren't run again.

### Final score cutoff (task 6a.14, ADR 0055)

`uv run python -m evals.rerank_eval` on `2026-12-01T154955_hybrid_rerank_resolved_development.json` and `2026-12-01T155016_hybrid_rerank_resolved_probe-tuning.json` (both `--resolved` with the pinned understand run, reranked; 2 first-try fallbacks, 0 after the eval's retries) → `2026-12-01T155038_cutoff.json`, now `rerank.CUTOFFS`:

| Language of the reranked text | Cutoff | Set by | Searches kept (expected source in the top 5) | Answerable questions the cutoff alone empties | 6b floor |
|---|---|---|---|---|---|
| Korean | **0.6666** | 95% keep less 0.001 (not lowered for refusals) | 106 / 110 | 3 / 88 (cmp-010, cmp-011, my-011) | 0.6089 |
| English | **0.649** | paired offset 0.0176 over 15 pairs (own value 0.6584) | 19 / 20 | 1 / 17 (text-003-en; under 20, reported only) | 0.5913 |

- Lost under it: cmp-009 0.6100, pr-b3-t 0.6337, cmp-013 0.6601, my-004 0.6664; text-003-en 0.5735. **text-001 is kept** (6a.8's hand run lost it 0.0013 under 0.6678).
- No passage at all, not the cutoff's: ev-007, pr-c3-t. Refusal side (read only): both tuning searches, pr-d3-t 0.7430 and pr-f2-t 0.7398, clear the cutoff, as ADR 0055 expected (scores measure topic, not answerability).

### Agent mode's own cutoff and floor (task 6b.9, ADR 0055 decision 8, ADR 0067)

`uv run python -m evals.rerank_eval --agent` on `2026-12-03T201125_answer_agent_development.json` and `2026-12-03T201533_answer_agent_probe-tuning.json` (agent mode, `--no-judge`, with the evidence check; $0.28 and 4.55M Voyage tokens for both) → `2026-12-03T201552_cutoff_agent.json`, now `rerank.MODE_CUTOFFS["agent"]` and `MODE_FLOORS["agent"]`. Each research search is one unit, scored on its top 5 only:

| Language of the reranked text | Cutoff | Set by | Searches kept (expected source in the top 5) | Answerable questions the cutoff alone empties | Floor |
|---|---|---|---|---|---|
| Korean | **0.6669** | 95% keep less 0.001 (not lowered for refusals) | 98 / 101 (33 more with it past rank 5) | 3 / 74 | 0.6318 |
| English | **0.5714** | its own value; the Korean value kept under 95% of English units (16 pairs) | 18 / 18 | 0 / 13 (under 20, reported only) | 0.5363 |

- Lost under it: pr-b3-t 0.6329, my-004 0.6664, text-001 0.6665. All three sit above the floor, so the grader reads them.
- No passage at all, not the cutoff's: ev-007, pr-c3-t. Refusal side (read only): every search of pr-d3-t (0.7424) and pr-f2-t (0.7398) clears it, as for pipeline mode.
- English is 0.078 under pipeline mode's 0.649: with 18 units the nearest-rank value is close to the lowest English unit.
- Indicative, unjudged (not a 6b-vs-6a read): development outcome 0.777, A4 false refusal 9/97; tuning half outcome 0.60, A3 5/7. One question in each run retried. The grader prompt's scope wording was edited mid-run (ADR 0067's review); scores the rule reads don't depend on it.

### XBRL notes facts, stage A (task 6a.15, ADR 0037)

`uv run --group embed python -m evals.answer --set notes development --ids <the 15 notes questions + num-007 cmp-005 un-006 text-008 cmp-010> [--facts]`, run twice each way with `backend/agent/facts.py` frozen (sha256 recorded in each run's `facts` field). Without facts (A): `2026-12-01T220032_answer_notes-development.json`, `2026-12-01T221103_answer_notes-development.json`. With facts (B): `2026-12-01T220533_answer_facts_notes-development.json`, `2026-12-01T221600_answer_facts_notes-development.json`.

| Run | Outcome right | Numbers right (13) | Judge correct / partial / wrong | Confidently wrong | Facts cited (loose) |
|---|---|---|---|---|---|
| A1 | 9 / 20 | 6 | 8 / 7 / 2 | 3 / 17 | – |
| B1 | 12 / 20 | 8 | 10 / 6 / 1 | 2 / 17 | 6 (0) |
| A2 | 11 / 20 | 8 | 11 / 5 / 2 | 6 / 18 | – |
| B2 | 11 / 20 | 7 | 10 / 5 / 2 | 5 / 17 | 7 (0) |

- **Paired, B − A (`evals.compare`):** pair 1, correct +2 (nt-nn1, nt-nn4), 0 worse; pair 2, correct 1 better (nt-nn4), 2 worse (nt-nn6, text-008), numbers 1 better (nt-nn4), 2 worse (nt-nn10, nt-nn6).
- **The one consistent facts win is nt-nn4:** partial with a wrong number in both A runs, a correct answer citing the fact's table cell (평균유효세율) in both B runs. nt-nn8 also answered in both B runs.
- **nt-nn1's pair-1 win is noise:** B1's answer cites no fact (verify kept a claim A1 dropped), and B2 refuses like both A runs.
- **cmp-005 is confidently wrong in both B runs and neither A run:** the fact (롯데 12.74%, cell-cited) is right, but the conclusion sentence cites its inputs instead of the calculation. A locked notes question lost, so the stage B rule's "no losses" is not met.
- **Run-to-run noise is as large as the effect:** the two A runs differ by 2 outcomes and 2 numbers; confidently-wrong flags on text-008, nt-np2 and nt-np3 move without facts. No loose citations in either B run; facts read for 12 of 20 questions.
- Cost: pipeline $0.025–0.026 a run (p50 $0.0011 a question, the same both ways), judge $0.11–0.13; p50 about 10 s both ways.

### Layer 3: the reranker (tasks 5.2–5.3, ADR 0041, ADR 0043)

Voyage rerank-3 with ADR 0043's frozen instruction reorders the top 50 of each search's pool against the question text (`evals.run --rerank`); the rest of the pool follows in its own order and no cutoff applies, so recall is scored before any cutoff. Each row is paired against its step 4 row with `evals.compare --language ko` (n = 81; English n = 16). In the eval, a failed call is retried (up to 3 times, 5 s doubling wait) so every search is really reranked; the request path then kept 2 s and no retry (one retry inside the 2 s since ADR 0048). All rows below ended with 0 fallbacks.

| Row vs | R@5 | R@10 | R@20 | English R@10 |
|---|---|---|---|---|
| **3ps-rq vs 2ps-rq (deciding)** | **+0.100 [+0.002, +0.205]**, 20 better, 9 worse | **+0.151 [+0.081, +0.224]**, 16 / 0 | +0.097 [+0.041, +0.154], 14 / 1 | +0.156 [0.000, +0.344] |
| 3ps-rq, 54 questions outside the spike | +0.074 [−0.043, +0.188], 12 / 6 | +0.120 [+0.046, +0.207], 9 / 0 | | |
| **3ps vs 2ps** | +0.249 [+0.144, +0.368], 30 / 6 | **+0.271 [+0.190, +0.355]**, 30 / 0 | +0.114 [+0.060, +0.178], 14 / 0 | +0.438 [+0.250, +0.656] |
| 3s vs 2s | +0.277 [+0.182, +0.378], 30 / 2 | +0.201 [+0.120, +0.284], 25 / 1 | +0.103 [+0.048, +0.169] | +0.125 [0.000, +0.312] |
| 3p vs 2p | +0.182 [+0.087, +0.285], 24 / 5 | +0.213 [+0.138, +0.302], 25 / 2 | +0.097 [+0.045, +0.158] | +0.406 [+0.219, +0.625] |
| 3 vs 2 | +0.287 [+0.198, +0.377], 34 / 1 | +0.201 [+0.118, +0.286], 25 / 1 | +0.107 [+0.051, +0.174] | +0.125 [0.000, +0.312] |
| 3ps-rq depth 100 vs depth 50 | −0.006 [−0.019, 0.000], 0 / 1 | +0.005 [−0.015, +0.037] | +0.006 [−0.019, +0.037] | −0.062 [−0.188, 0.000] |

- **Keep rule passed** (ADR 0041's Outcome): the reranker stays. Row 3ps agrees: **S1 met** (R@10 interval above 0) and **S3 met** (R@10 0.88 ≥ 0.65 and ≥ 0.72 = 0.80 × 2ps's R@50; on 3ps-rq 0.91 ≥ 0.78). The gain is biggest where the pool holds the answer but not near the top: 3ps's R@10 reaches its own R@50 (0.88 vs 0.90).
- **Depth 100 adds nothing** over 50 and is slower (rerank p95 1,086 ms vs 691 ms); depth 50 stays as fixed.
- **S5 proxy met:** rerank call p95 **691 ms** for 50 candidates on task 5.3's 3ps-rq run (median 422 ms; Voyage from this laptop; 726 ms at checkpoint 5), against 1.5 s; per row 753–866 ms. Rechecked from the deployed region at step 7.
- **Rate limits on the request path:** back to back, 2–10% of first tries failed with an HTTP error (3 of 150 on 3ps-rq, 15 of 150 on 3ps; 31 of 150 at depth 100), each recovered on a retry. With 2 s and no retry these would be fallbacks; step 6a, which runs several searches per question at once, has to plan for it (pacing, a higher rate tier, or one retry within the time budget). Settled at task 6a.4: one retry inside the 2 s (ADR 0048).
- **Run to run:** 3ps-rq ran twice (the first run, row 3ps-rq-a, fell back on 16 calls with no retry). On every Korean question reranked both times, recall is identical at every k; a few ranks moved within the same k.
- **Near-duplicates** (SPEC §15 item 6), share of top-10 slots repeating word for word a chunk listed above it from another filing of the same company, Korean questions: without period filters, row 3 25 of 810 (13 questions) against row 2's 19 (13); 3s 31 of 1,000 (14) against 2s's 24 (14); 3p 5 of 805 against 2p's 5; every `ps` row 0. The reranker adds a few repeats where several years are searched together; the period filters step 6a supplies remove them. Rows 2, 2p, 2s and 2ps-rq were rerun on this commit for these counts (`2026-11-28T1742*`, `2026-11-28T172101_*`), with every rank equal to their step 4 runs.

### Provisional score cutoff (task 5.4, ADR 0041 decision 5)

Task 5.4 added each search's rerank scores to the saved runs; the numbers below are from checkpoint 5's runs (rows 3ps and 3ps-rq; recall equals task 5.3's verdict runs on every question at k = 5, 10, 20 and 50; 0 fallbacks after the eval's retries). Each search is a sub-question (150 per row; 128 Korean, 22 English). The cutoff is the highest rerank score that keeps an expected source at or above it for ≥ 95% of the sub-questions **with an expected source in the top 5**, the passages step 6a reads and the cutoff splits; sub-questions whose sources never reached the reranker (a recall miss) or ranked below 5 (lost by k) can't lose evidence to a cutoff and are counted apart. Read literally over every answerable sub-question, no cutoff reaches 95% on 3ps (11 of 128 have no source in the reranked top 50). **Provisional**: tied to ADR 0043's instruction (a new instruction shifts scores); step 6a's probe set sets the final value and the refusal side.

| Korean sub-questions | 3ps | 3ps-rq |
|---|---|---|
| **Cutoff** (row value, rounded down) | **0.6676** | **0.6678** |
| Expected source in the top 5 / below 5 / not reranked | 100 / 17 / 11 | 103 / 22 / 3 |
| Kept by the cutoff (may fall below) | 95 (5) | 98 (5) |
| Share of all 128 that keep a source in the top 5 at or above it | 74% | 77% |
| Every expected source in the top 5 and kept | 90 | 94 |
| Best expected score: min / p5 / median | 0.62 / 0.67 / 0.77 | 0.61 / 0.67 / 0.77 |
| Evidence check: no top-5 passage clears it / passes only on passages without an expected source | 11 / 22 | 10 / 20 |
| Top-5 passages below it | 144 of 640 | 145 of 640 |

- **The cutoff moves 0.0002 between the rows** (0.6676 → 0.6678); the rewrite pool changes which sources reach the top 5, not where their scores sit. **Run to run, Voyage's scores move about as much:** task 5.4's runs (`2026-11-28T180325_*`, `180604_*`) gave 0.6675 and 0.6679 with the same recall, so `rerank.PROVISIONAL_CUTOFF` was 0.6678, the lower 3ps-rq value (replaced by ADR 0055's values, Final score cutoff above).
- **It rests on few points:** 5 sub-questions may fall below it, so it is roughly the 6th-lowest kept score; one question moves it.
- **English scores sit lower:** the English cutoff is 0.5724 on 3ps and 0.5735 on 3ps-rq (10 and 19 sub-questions in the top 5, all kept). The Korean cutoff would drop 2 of 19 English sub-questions on 3ps-rq (0.57 and 0.66). Step 6a's probe set decides whether the cutoff is one value or per language.
- **What the evidence check would do with it** (SPEC §10.3, a passage above the cutoff passes): on 3ps-rq, 10 Korean sub-questions have no top-5 passage clearing it (a retry or a refusal), and 20 pass only on passages that hold no expected source. The cutoff alone is a weak evidence test: the LLM grade of unclear cases and claim verification carry the rest.
- **No-source questions** (qu-005, un-001, un-002, un-003, un-007, un-008) are never searched, so they have no scores: the refusal side waits for step 6a's probe set.
- Follow-ups are reranked against their joined earlier turns, not 6a's standalone rewrite; the eval's retries hide the request path's first-try failures (15 and 10 of 150 here), which leave a search unscored.

### Checkpoint 5: full rerun (2026-11-28)

Every step 5 row rerun back to back on commit `5a74137`: `2026-11-28T181834_*` to `2026-11-28T182824_*`. **Each question's recall equals task 5.3's run at k = 5, 10, 20 and 50** (rows 3, 3p, 3s, 3ps, 3ps-rq; all 97 questions, both languages), so the keep verdict and the paired numbers above stand. These runs are the step 5 rows in the generated table.

- **Targets:** keep rule passed (ADR 0041); S1 and S3 met on 3ps; English R@10 0.62 on 3ps, 0.97 on 3ps-rq (S4, reported).
- **S5 proxy:** rerank call p95 589–745 ms per row for 50 candidates (3ps-rq 726 ms, median 450 ms), against 1.5 s; 0 fallbacks after retries, 1–15 first-try HTTP errors per row.
- **Cutoff:** 3ps 0.6676, 3ps-rq 0.6678 (section above).

### Checkpoint 4: full rerun (2026-11-27)

Every step 4 row rerun back to back on commit `9501451` (default HNSW scan): `2026-11-27T213437_*` to `2026-11-27T213741_*`. **Each question's ranks equal its earlier run** (rows 2, 2p, 2s, 2ps, 2ps-v, `no-notes`, and the three task 4.9 rewrite rows), so the paired numbers in the sections below stand. Only the first file says `dirty: false`: `dirty` counted untracked files, so each saved result marked the next run (nothing else changed). Fixed after the checkpoint 4 review: `evals/results/` no longer counts. `labels` keeps its task 4.8 run (its vectors were deleted).

These runs are the step 4 rows in the generated table above.

- **Step 4 targets on row 2ps:** S1 met (R@10 +0.24 [+0.15, +0.34] against 1ps), S2 met (R@50 0.90 ≥ 0.80, R@20 0.78 ≥ 0.65), S5 met (per search median 23 ms ≤ 150, p95 39 ms ≤ 400). English R@10 0.19 (S4, reported; 0.78–0.88 with rewrites).
- **New row, Haiku + question** (the pairing step 6a is set to use), paired on the 81 Korean questions: against 2ps R@10 **+0.156 [+0.086, +0.230]** (21 better, 1 worse), R@20 **+0.079 [+0.011, +0.150]**, R@50 **+0.066 [+0.008, +0.123]**. Against Haiku rewrites alone, searching the question adds to the pool, not the top 10: R@10 −0.008 [−0.064, +0.049], R@20 +0.042 [0.000, +0.096], R@50 +0.029 [0.000, +0.066]. Against Opus + question: R@10 −0.042 [−0.107, +0.021], R@20 −0.021 [−0.070, +0.029], R@50 **+0.056 [+0.014, +0.103]** (7 better, 0 worse). Description (one rewrite per model, 81 questions): Haiku + question gives the reranker (step 5) the widest pool; neither model's top 10 is clearly better.
- **Hosted size** (ADR 0018, `research/findings/corpus-stats.md`): 1.76 GB on the local disk, about 1.3–1.4 GB for a fresh load (vectors 308 MB + HNSW 390 MB). Doesn't fit the free tier (500 MB); fits Supabase Pro (8 GB) at ~17%.

### Layer 2: hybrid search on the full corpus (task 4.6)

All 151,413 chunks embedded (BGE-M3, `full` text, exact scan). Rows 2–2ps use the merge ADR 0038's pre-registered test chose (RRF k = 40, vector list × 2, each layer's top 100); rows 2-A to 2ps-A (`2026-11-26T180024_*`, `180042_*`, `180107_*`, `180139_*`) are the same runs with equal RRF k = 60, kept as the record. The Median ms column is per question (a `ps` question runs one or more searches, and these runs embedded the question inside the timer).

**Scan and latency (task 4.7, ADR 0039).** The default vector scan is now the HNSW query (ef_search 1000, exact fallback when short); on the eval's narrow filters the planner compares whole slices, so rows 2ps and 2ps-v rerun on it (`2026-11-26T191146_hybrid_periods_split_development.json`, `2026-11-26T191201_vector_periods_split_development.json`) have every question's ranks unchanged. Runs now record latency per search with the question embedded beforehand: **S5 met** on row 2ps, hybrid median **24 ms**, p95 **42 ms** (max 661 ms: the run's first search, cold caches; next 61 ms); vector alone median 7 ms, p95 12 ms; question embedding median 20 ms (M5 CPU, outside S5). Wide searches (a year, the whole corpus) take ~8 ms with HNSW against 80–143 ms exact (spike rerun 2026-11-27 without the fallback: no short HNSW result) (`research/spikes/filtered_scan_results.json`).

**Paired, Korean questions (n = 81), each hybrid row against its keyword row:**

| | R@10 | R@20 | R@50 |
|---|---|---|---|
| 2 vs 1 | +0.191 [+0.101, +0.285], 23 better, 5 worse | +0.294 [+0.201, +0.383] | +0.297 [+0.189, +0.412] |
| 2p vs 1p | +0.252 [+0.170, +0.345], 30 / 2 | +0.289 [+0.187, +0.400] | +0.236 [+0.137, +0.342] |
| 2s vs 1s | +0.191 [+0.099, +0.289], 25 / 7 | +0.297 [+0.199, +0.390] | +0.281 [+0.168, +0.399] |
| **2ps vs 1ps** | **+0.238 [+0.148, +0.341]**, 26 / 3, p < 0.001 | +0.310 [+0.210, +0.415], 31 / 2 | +0.254 [+0.154, +0.359], 28 / 3 |
| 2ps vs 2ps-v (vector only) | −0.024 [−0.105, +0.061], 10 / 11 | +0.070 [+0.006, +0.142], 10 / 5 | +0.034 [+0.004, +0.067], 7 / 2 |
| 2ps vs 2ps-A (equal RRF) | +0.015 [−0.036, +0.071], 7 / 5 | +0.130 [+0.064, +0.204], 13 / 1 | +0.035 [−0.012, +0.086], 5 / 1 |

- **S1 met:** row 2ps against 1ps, R@10 +0.24, interval above 0. Vector search stays as a layer, and BGE-M3's condition (ADR 0036) holds.
- **S2 met:** R@50 0.90 (≥ 0.80), R@20 0.78 (≥ 0.65). With equal RRF it was 0.86 and **0.649**, a miss by a hair; ADR 0038 named B as the answer to that case in advance. Twenty-seven of the 81 questions informed B (the fusion spike), so the clean read is on the other 54: R@10 0.65, R@20 0.79, R@50 0.91 (1ps on the same 54: 0.38, 0.50, 0.63; paired R@10 +0.264 [+0.136, +0.389]). The held-out set (step 7) is the clean read of the whole layer.
- **Against vector alone:** the merge keeps vector's top 10 (−0.02, not significant) and adds to the pool (R@20 +0.07, R@50 +0.03). Under the weight, only keyword ranks 1–4 or so reach the top 50 when vector doesn't also find the chunk; across the 89 test searches A's top 50 held 931 keyword-only chunks, B's 12 (the reviewer's count).
- **English (S4, reported):** R@10 0.19 hybrid, 0.38 vector alone, 0.03 keyword (n = 16); hybrid loses 3 of vector's English hits to Korean keyword matches. Step 6a writes queries in the filings' Korean terms (ADR 0035).
- The B rows say `dirty: true`: they ran on the task 4.6 code before its commit. Row 2-A is the only clean run of the A rows; 2p-A to 2ps-A ran with the ingest change uncommitted (search code unchanged).

### Table embedding variants (task 4.8, ADR 0040)

Row 2ps (hybrid) and 2ps-v (vector only) per table text, exact scan, paired against `full` with `evals.compare --language ko` (n = 81; English n = 16 reported). `labels` keeps each table's non-figure cells (header row whole); `no-notes` leaves every table under a notes section out of vector search (keyword still finds them).

| Variant | Hybrid run | R@10 | R@20 | R@50 | English R@10 | Paired R@10 vs `full`, hybrid | Vector only, paired R@10 |
|---|---|---|---|---|---|---|---|
| `full` (active) | `2026-11-27T113722_hybrid_exact_periods_split_development.json` | 0.61 | 0.78 | 0.90 | 0.19 | | |
| `labels` | `2026-11-27T171032_hybrid_exact_labels_periods_split_development.json` | 0.53 | 0.63 | 0.85 | 0.19 | −0.080 [−0.152, −0.010], 4 / 13 | −0.163 [−0.245, −0.086] |
| `no-notes` | `2026-11-27T113752_hybrid_exact_no-notes_periods_split_development.json` | 0.63 | 0.78 | 0.91 | 0.41 | +0.028 [−0.009, +0.069], 7 / 3 | +0.025 [−0.021, +0.076] |

- **`labels` rejected:** worse at every cutoff in both layers (hybrid R@20 −0.146 [−0.224, −0.074], 0 better / 14 worse).
- **`no-notes` rejected** (owner, 2026-11-27, after task 4.9's rewrites closed the English gap without it; it had been held back): on all 97 questions it passes S1's R@10 rule (+0.059 [+0.014, +0.111]), on the 81 Korean it doesn't, and the pool doesn't move (R@50 +0.008). The gain is mostly English (vector only, English R@10 +0.188 [+0.031, +0.375]); the cost is the notes-table answers (num-007 rank 18 → outside 50, cmp-005 1 → 48; Korean R@5 −0.025, 0 better / 3 worse). Only 10 of 200 gold sources are in notes sections.
- Vector-only runs: `2026-11-27T171529_*` (full; ranks equal the shipped 2ps-v), `171543_*` (no-notes), `171557_*` (labels). With the `labels` vectors stored beside `full` (since deleted, owner's OK: `chunk_embeddings` 813 MB), row 2ps on the default HNSW scan (`2026-11-27T171614_hybrid_periods_split_development.json`) has unchanged ranks, per search median 22 ms, p95 35 ms (S5 still met).

### Query rewrites (task 4.9)

An LLM writes 1–3 search queries per development question in the filings' Korean terms (`evals.rewrite`, prompt `rw-1`, effort low, figures cut from queries), cached in `evals/rewrites/<model>.rw-1.jsonl`; `evals.run --rewrites <file>` searches each query (hybrid, row 2ps form) and merges the lists by equal RRF; `--with-question` also searches the question itself. All four rows ran back to back on one tree (HNSW scan); the baseline's ranks equal the shipped row 2ps. Paired against row 2ps with `evals.compare --language ko` (n = 81; English n = 16 reported). Held-out questions were not sent.

| Row | Run | R@10 | R@20 | R@50 | English R@10 / R@50 | Paired R@10 vs 2ps | Paired R@20 vs 2ps | Search median / p95 |
|---|---|---|---|---|---|---|---|---|
| 2ps | `2026-11-27T203444_hybrid_periods_split_development.json` | 0.61 | 0.78 | 0.90 | 0.19 / 0.63 | | | 24 / 42 ms |
| 2ps-r, Opus 5.5 | `2026-11-27T203505_hybrid_rewrites_periods_split_development.json` | 0.77 | 0.83 | 0.90 | 0.78 / 0.97 | **+0.165 [+0.062, +0.263]**, 25 better, 7 worse | +0.048 [−0.044, +0.140] | 35 / 60 ms |
| 2ps-rq, Opus 5.5 + question | `2026-11-27T203529_hybrid_rewrites-q_periods_split_development.json` | 0.80 | 0.88 | 0.91 | 0.78 / 0.97 | **+0.199 [+0.121, +0.281]**, 25 / 1 | **+0.100 [+0.029, +0.177]** | 56 / 96 ms |
| 2ps-r, Haiku 5.5 | `2026-11-27T203552_hybrid_rewrites_periods_split_development.json` | 0.77 | 0.82 | 0.94 | 0.88 / 0.97 | **+0.165 [+0.074, +0.253]**, 24 / 3 | +0.037 [−0.049, +0.128] | 43 / 69 ms |

- **Report-term queries pass S1's rule** on the Korean questions (R@10 interval above 0) with either model, and close the English gap (R@10 0.19 → 0.78–0.88) with every notes table still searchable, which settled ADR 0040's `no-notes` against.
- **Searching the question too is the best row:** against rewrites alone, R@10 +0.033 [−0.033, +0.105] and R@20 **+0.051 [+0.008, +0.101]** (6 better, 1 worse), and it loses only 1 question at R@10 against 2ps (rewrites alone lose 7). Step 6a's query understanding should keep the question as one of its searches.
- **Haiku ≈ Opus** for this job (R@10 equal, Haiku's pool R@50 0.94), at 2% of the cost: Opus $0.30, Haiku $0.0075 for 97 questions; 0 failed calls, 0 fallback replies, 0 figures cut. Step 6a picks the model per role (SPEC §15 item 2); this row says query writing doesn't need the large one.
- **S5 still met:** more queries mean more searches (median 35–56 ms, p95 60–96 ms per sub-question, against 150 / 400 ms). Not like-for-like with other rows: a rewrite row's search time covers its 1–4 searches and their merge, and its embedding time includes the rewritten queries. The LLM call itself (one per question) isn't counted here; step 6a's latency budget covers it.
- Description, not proof: the rewrites were written once per model (no repeat runs), the prompt was written knowing the test-set question types (its examples avoid test-set terms), and English is 16 questions.

**ADR 0038's pre-registered test** (`research/spikes/fusion_test.py`, results `research/spikes/fusion_test_results.json`): the 54 Korean development questions no spike used, 89 searches, each layer's top 100 retrieved once with the production search functions and all three merges scored on the same lists. A's ranks match row 2ps-A, C's match row 2ps-v, on all 54.

| | R@10 | R@20 | R@50 | B vs A | C vs A |
|---|---|---|---|---|---|
| A, equal RRF k = 60 | 0.63 | 0.67 | 0.86 | | |
| B, RRF k = 40, vector × 2 | 0.65 | 0.79 | 0.91 | R@20 **+0.123 [+0.037, +0.219]**, 8 better, 1 worse; R@50 **+0.052** [+0.006, +0.111], 4 / 0 | |
| C, vector alone | 0.66 | 0.74 | 0.90 | | R@50 +0.034 [−0.028, +0.102], 5 / 4 |

Rule: B replaces A (R@20 interval above 0, R@50 mean ≥ 0); C does not (R@50 interval includes 0). A fresh-context reviewer rebuilt B with exact fractions and matched every rank; the R@20 lower bound stays above 0 when any one or two of the questions that moved are dropped. Production B ranks one source differently from the script (un-005: 15 instead of 16, the weighted tie rule); recall is the same at every k.

### Slice rows: only 삼성전자, 클래시스 and KB금융 are embedded (tasks 4.4, 4.5)

Until the full corpus is embedded (task 4.6, after checkpoint 4a), vector search can only be scored on the questions whose sources all sit in the three embedded companies (`evals.run --companies 005930,214150,105560`). Same `ps` form as the targets row; exact vector scan (BGE-M3, `full` text). Small sample, so description, not a claim.

| Layer (slice, `ps`) | Run | n | R@5 | R@10 | R@20 | R@50 | English R@10 (n=2) | Median ms per search |
|---|---|---|---|---|---|---|---|---|
| Keyword | `2026-11-26T120756_keyword_periods_split_slice_development.json` | 10 | 0.23 | 0.23 [0.03–0.50] | 0.33 | 0.50 | 0.00 | 12 |
| Vector (exact scan) | `2026-11-26T120805_vector_periods_split_slice_development.json` | 10 | 0.35 | **0.55** [0.25–0.80] | 0.57 | 0.68 | 0.50 | 35 |
| Hybrid (keyword top 100 + vector top 100, RRF k = 60) | `2026-11-26T121530_hybrid_periods_split_slice_development.json` | 10 | 0.33 | 0.33 [0.05–0.62] | 0.53 | **0.90** | 0.00 | 50 |

- **Paired, vector against keyword** (12 questions with the 2 English duplicates): recall@10 +0.354 [+0.104, +0.667], 5 better (num-001, num-001-en, num-007, rq-001, rq-008), 1 worse (my-009), sign test p = 0.22.
- **num-007**, a number in a notes table (treasury shares), goes from outside the top 50 to rank 6.
- **my-009**, a four-year trend, loses three of its four sources from the top 50. These are year-specific table rows; likely words (the year, the account) matter more there than meaning.
- **Latency:** the slowest vector search (8.4 s) is the first one, which includes loading the model. Task 4.7 measures latency on the full corpus.
- Both runs say `dirty: true`: they ran on the task 4.4 code before its commit.

**Hybrid (task 4.5): better candidate pool, worse top 10 than vector alone on this slice.** Paired on 12 questions (with the 2 English duplicates):

| Hybrid against | R@10 | R@20 | R@50 |
|---|---|---|---|
| Keyword | +0.083 [0.000, +0.250], 1 better (rq-008), 0 worse | +0.167 [−0.167, +0.500], 3 better, 1 worse (num-009) | **+0.417 [+0.167, +0.667]**, 5 better, 0 worse |
| Vector | **−0.271 [−0.542, −0.021]**, 1 better (my-009), 4 worse (num-001, num-001-en, num-007, rq-001) | −0.125 [−0.417, +0.167], 1 better, 3 worse | +0.146 [−0.062, +0.375], 3 better (my-009, num-009, rq-001), 1 worse (rq-001-en) |

- **Why the top 10 drops:** a source that only vector finds, near the top, gets pushed down by chunks both lists rank in the middle. With k = 60, ranks 20 and 20 in both lists (2/80 = 0.025) beat rank 1 in one list (1/61 = 0.016). num-007 goes from vector rank 6 to hybrid rank 31; num-001 from 6 to 16. Keyword found none of these four sources in its top 100.
- **Why the pool grows:** each list rescues the other's misses within the top 50 (num-009 is keyword-only, rq-001's second source vector-only). R@50 is what the step 5 reranker sees (ADR 0034), and S2 is read on R@20 and R@50.
- **On 27 questions the drop mostly goes away** (fusion spike, `research/findings/fusion-spike.md`: the slice plus the model spike's sample, scored the same way): equal RRF against vector, R@10 −0.04 [−0.20, +0.12], R@50 +0.07 [−0.06, +0.19]; no tuned merge beat equal RRF's R@50 (0.87) under leave-one-out. ADR 0038 (accepted) keeps the merge, judges it on the reranker's pool, and fixes one test for task 4.6 on 54 questions no spike used. English: keyword noise again pushes the vector's hits out (R@10 0.50 → 0.00), as in the spike.
- **Latency:** median 50 ms per search (both layers run one after the other); the slowest is the first search, with the model load.
- The run says `dirty: true`: it ran on the task 4.5 code before its commit.

### Targets for the next layers (ADR 0034, SPEC §2)

On the `ps` rows (period filters, one search per sub-question): S1 keep a layer only if paired recall@10 improves (95% interval above 0); S2 step 4 R@50 ≥ 0.80 and R@20 ≥ 0.65 (row 1ps: 0.65, 0.47); S3 step 5, reranking the top 50: R@10 ≥ 0.65 and ≥ 0.80 × step 4's R@50 (row 1ps: 0.37); S5 hybrid search median ≤ 150 ms, p95 ≤ 400 ms, reranking 50 candidates p95 ≤ 1.5 s. Reported, not gated: English vs. Korean R@10 (16 questions). Watch list (no target, too few questions): recent quarter (row 1ps 0.12) and event (0.38). ADR 0033's first targets were on row 1p and assumed a top-20 reranker; ADR 0034 restated them after the outside review found S2 and S3 contradicted each other.

### Layer 1, per type (recall@10, 95% interval, row 1 run)

| Type | n | R@10 |
|---|---|---|
| text | 8 | 0.19 [0.00–0.44] |
| number | 10 | 0.30 [0.00–0.60] |
| comparison | 17 | 0.14 [0.04–0.25] |
| multi_year | 13 | 0.26 [0.10–0.45] |
| recent_quarter | 8 | 0.00 |
| query_understanding | 4 | 0.50 [0.00–1.00] |
| partial | 5 | 0.00 |
| follow_up | 6 | 0.17 [0.00–0.50] |
| event | 7 | 0.00 |
| unanswerable (sources only for answerable parts) | 3 | 0.00 |

By wording: questions that share words with the section title (`title_overlap` high, n=12)
reach 0.41 at R@10; everyday wording (low, n=69) 0.12 (row 1 run; 0.37 and 0.11 before task 3.6).

## Notable failures, layer 1 (for the write-up)

Measured on the row 1a run (before task 3.6), 81 Korean development questions with sources (171 sources), top 20:

- **Wrong words, right filing (most misses).** 110 of 171 sources: the right filing is in the top
  20 but not the passage holding the quote. Searched inside the gold filing alone, only 63 of 171
  quotes reach the top 10. Everyday words (번 돈, 남긴 이익, 1~9월) don't match the report's
  terms (매출액, 영업이익, 누적). Expected for a keyword layer; the vector layer (step 4) is aimed here.
- **English questions score 0.** The corpus is Korean; BM25 has no shared words to match.
- **Tiny chunks crowd the top.** 26% of top-10 slots are chunks under 150 characters, mostly
  table captions cut off from their table (`[△는 부(-)의 값임]`, `(단위 : 백만원)`). BM25's
  length normalisation rewards them. Same cause as the step 2 note on one-cell event headings.
  After task 3.6: 17% (the rest are mostly real short answers such as `해당사항 없습니다.`).
- **Near-duplicates are modest.** 10% of top-10 slots repeat word for word a passage already
  listed from another filing of the same company; 42% of questions have at least one such repeat
  (11% of slots, 51% of questions at top 20). Highest for follow-ups and multi-year.
- **One quote per fact undercounts.** A source counts only when its exact quote is retrieved. The
  same fact stated elsewhere in the filing (num-001: the summary table's `매출액 | 336,820` is the
  gold; the management discussion's "3,368억원을 기록" was retrieved at rank 2) is a miss. Every
  layer is scored the same way, so paired comparisons stay fair, but absolute recall reads low.
  Not fixed by adding alternatives now: they would come from search results (README rule 2).
- **Recent quarter and event: 0.** Recent-quarter quotes sit in the 2026 Q3 report's tables, which
  look like the five other reports' tables; event questions use words the decision forms don't.

### Decisions from the layer 1 baseline (owner, 2026-11-25)

- **Near-duplicates:** no change now. Step 6a's period filters will remove most cross-year copies;
  measured again after step 5 (SPEC §15 item 6).
- **Caption-only chunks:** fixed in the chunker before the vector layer (task 3.6, ADR 0032); the
  baseline was rerun (row 1) so every layer scores the same chunks.
