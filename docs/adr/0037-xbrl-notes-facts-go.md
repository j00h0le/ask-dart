# ADR 0037: XBRL notes facts: staged go, cited through the note-table chunk that shows them

Date: 2026-11-26 · Status: accepted (owner, 2026-11-26; task 4.3a); stage B not taken (owner, 2026-12-02; task 6a.21) · Feeds step 6a (`get_facts`, notes diagnostic set, the number-citations ADR) and task 4.8

## Context
- **Notes numbers are hard to find today.** Numbers in the notes to the financial statements (재무제표 주석) are found only by searching the filing's tables. Those are the widest tables in the corpus, cut into column groups. The notes passages in the test set are the hardest sources to find: keyword top-50 0.30, against 0.63 for everything else. But 6 of those 10 sources are prose, which XBRL can't help.
- **DART also serves the notes as XBRL.** It serves XBRL for all 180 regular filings, and 159 include the notes. Every number in XBRL carries its account, period, basis, unit and breakdown (`research/findings/xbrl-coverage.md`).
- **The spike's question.** Task 4.3a asked whether those facts match the filing's own note tables closely enough to be cited, and whether the facts can be found by their labels.
- **The sample.** Six filings were set by the task. Three more were added after the doubt review: an older year, a 반기 and more companies. Full numbers are in the findings note, task 4.3a section. In short:

| Measure | Result |
|---|---|
| Non-zero notes facts whose value appears in exactly one note-table chunk (after a period check) | 67% |
| … plus those a label check settles among several chunks | +19% (86% in all; 83–91% per filing) |
| Still ambiguous / in no chunk | 11% / 2% |
| Chance control: a nudged value ≥ 1,000 still gets cited | 1.3% pooled (0–2.3% per filing) |
| Chance control: a nudged value < 1,000 still gets cited | up to 22% (KB금융, 현대위아, LG화학) |
| Zero-valued notes facts (can't be cited by value) | 25% of notes facts, so about 65% of all notes facts get a chunk citation |
| Numeric note-table cells that some fact explains | 73–96% per filing |
| Note tables with no fact at all (free-form, mostly per-entity summaries) | 1–4% |
| Notes-number test sources that exist as facts | 3 of 4 (the 4th is in an untagged table) |
| Rank of those 3 by label search: question as asked / report terms written after seeing the labels | 1, 1, 48 / 15, 1, 1 |

- **Spot check.** 54 seeded matches were read by eye (saved in the results file): 52 clearly right, 2 plausible, none clearly wrong. That bounds the error rate below about 6%; it doesn't prove there are none.
- **Quirks.**
  - Signs differ for 3–9% of matches: XBRL stores decreases as positive numbers.
  - Four of nine companies tag to the won while their tables are in 천원.
  - Three-month and year-to-date facts carry their own dates.
  - 22% of note-table chunks have no recorded unit.

**What this shows.**
- Facts can be cited reliably when the printed value is large.
- Small values need more than a value match.
- Facts cover most notes numbers, but not all: free-form tables, prose and the 21 statement-only filings are outside them.

**What it doesn't show.** That facts improve answers: only 4 test sources touch notes numbers. cmp-005 is already rank 1 with keyword search, and the Alabama source isn't a fact. That leaves num-007, and un-006 북미 only with a well-written query.

## Decision
**Staged go.** Facts are worth building toward, but the table waits for evidence that they help.

1. **Stage A, at step 6a, with no migration.**
   - Build `get_facts(company, period, query, basis)` as a prototype. It reads the cached XBRL ZIPs (`data/raw/xbrl/`, about a second per filing in the spike) and the citation map below, computed in memory.
   - Build the notes diagnostic set (12–15 questions, half numbers, half prose, written blind; `tasks/plan.md`).
   - Score the step 6a pipeline with and without `get_facts` on that set and on the locked test set's notes questions.
2. **Stage B: the `xbrl_facts` table and ingest, only if stage A shows facts help.**
   - "Help" means more correct, cited answers on the diagnostic set's number questions, and none lost elsewhere.
   - With about 7 number questions, this is a call the owner makes on the paired outcomes, not a significance test.
   - The migration needs the owner's OK and a doubt review (`tasks/plan.md`). It must land before step 7 if the deployed app is to use facts.
   - If stage A shows no gain, `get_facts` is dropped and noted as a finding for the step 9 write-up.
3. **Facts add to search; they don't replace it.** Note-table chunks stay in the keyword index, and in the vector index unless task 4.8 measures otherwise. Search remains the only route to:
   - untagged tables (un-006's subsidiary table, NAVER's associates' summaries);
   - the notes' prose, some of which is stored as one-cell tables;
   - the 21 statement-only filings.
4. **A fact is cited through the note-table chunk that shows it.** The chunk must:
   - be in the same filing and basis;
   - show the fact's value at the table's own unit, ignoring the sign;
   - have a caption that doesn't name the other period (an opening balance in the current table is allowed).

   When several chunks qualify, the fact's labels must pick one clearly. **A printed value under 1,000 needs label agreement even when only one chunk shows it**, because the chance control finds coincidences there. The citation is that chunk's section path and DART viewer link (ADR 0021): the same format as any other citation.
5. **The map is keyed on `(rcept_no, chunk_index)`, not the chunk id.** Re-ingest deletes and reinserts a filing's chunks (`store.replace_filing`), so ids change. In stage B the map is rebuilt in the same transaction as the filing's chunks. A correction filing has a new receipt number, so it needs its own XBRL download: one DART call.
6. **Facts with no clear chunk are cited loosely, extending ADR 0035** (the owner's choice, 2026-11-26). About 35% of notes facts have no clear chunk, counting zeros. ADR 0035 lets `get_financials` statement figures with no chunk be cited by section and filing link, marked as from DART's structured data. **Decided:** the same for notes facts. Such a fact is cited by the notes section for its basis (`연결재무제표 주석` or `재무제표 주석`, known without any mapping) and the filing link, and is marked as from DART's structured data. This is a new extension, not something ADR 0035 already covered. The rejected alternative was a `get_facts` that returns only chunk-cited facts. Stage A's eval still reports how often answers rest on these loosely cited facts.
7. **What the table shows wins over the raw fact.**
   - The unit comes from the cited chunk, not from `decimals`. In a multi-unit table, it is the scale the match was found at.
   - The sign shown is the table's sign.
   - The period comes from the context's dates (three-month vs. year-to-date included).
8. **Search text: concept label plus breakdown labels, ` [구성요소]` stripped.** Adding the cited row label is not decided. It helped one query and hurt three in the spike, so stage A measures it.
9. **The figure-to-chunk mapping is a candidate method, not settled.** The method is value at the table's unit, period check, then labels. Step 6a's number-citations ADR decides it, `get_financials` figures included (ADR 0035). The spike only tested note tables, not statement tables.

**For task 4.8**, as input, not a decision: a variant that skips vectors for all notes tables would also skip prose stored in table chunks. A narrower variant targets only note tables whose cells facts explain (≥ 80%: 91–97% of note tables). It gives those tables labels-only text or no vector, and leaves one-cell prose tables and untagged tables alone. It is closer to what the spike supports, but it only makes sense if stage B goes ahead.

## Alternatives
- **No-go: keep notes numbers reachable by search only.** This is the cheapest option. Not chosen yet: facts explain 73–96% of notes number cells and give a chunk citation for 86% of non-zero facts, and search finds notes passages worst. Stage A tests whether that turns into better answers at the cost of a prototype, not a table. If it doesn't, this alternative wins.
- **Full go now** (table, ingest, tool at once, as `tasks/plan.md` first laid out). Rejected: about a million rows, a migration and a second parser, for a benefit resting on three test facts.
- **Replace the note-table chunks with facts.** This would halve the embedding time. Rejected: untagged tables, prose in table chunks and statement-only filings would become unreachable, and citations need a chunk to show.
- **Cite facts on their own (concept + period, no chunk).** Simpler. Rejected as the default: the user couldn't see the number in the filing. Rule 6 keeps it only as the marked fallback.

## Consequences
- **Step 6a gains a prototype task and a decision point,** where `tasks/plan.md` had the table build. Stage B moves to the step 6a checkpoint, decided on stage A's scores.
- **The stage B table** would hold about 5,500 numeric facts per filing on average: roughly a million rows for the corpus before notes-only filtering (82–95% of facts). Size and ingest time are measured if stage B goes ahead.
- **Limits of the spike that the 6a build must test:**
  - The label check is crude: bigram overlap with a clear-winner rule. It needs its own tests on ambiguous tables, small values and weak-label single matches (0.2–8% per filing).
  - NULL-unit chunks: a money table that lost its unit is missed. The build should take the unit from the caption or try every scale with label agreement.
  - Rounding is assumed half-up, unchecked.
  - Not covered: 1분기 reports, statement-only filings, statement tables.
- **Reproducible:** `uv run python -m research.spikes.xbrl_match` (local stack up, cached ZIPs) rewrites `research/spikes/xbrl_match_results.json`, including the chance control and the spot-check sample.

## Doubt review
A fresh-context reviewer tried to disprove the first draft (a plain "go" on the task's six filings), 2026-11-26.

Acted on:
- Go made staged: prototype and diagnostic set before any table.
- Chance-match control added. It showed small values match by coincidence, so small values now need label agreement.
- Period check added. It removed wrong-period picks, such as a 당기 table for prior-year facts.
- Spot check made reproducible: seeded and saved.
- Shares reported with zeros counted (about 65% of all notes facts cited, not 84%).
- The fallback citation stated as a new policy; the owner chose the loose citation.
- The row label in search text turned into something to measure (it helped 1 query, hurt 3).
- As-asked ranks shown, and the queries flagged as written after seeing the labels.
- Stable map key `(rcept_no, chunk_index)`; corrections need a download.
- Three filings added outside the task's six, covering an older year, a 반기 and more companies.
- NULL-unit tables, multi-unit tables, rounding and the circular `decimals` check recorded as limits.

My own fix: the first chance control nudged won-tagged facts by 3 won, which a 천원 table hides. That inflated the coincidence rate to 24% for LIG, and it was corrected to 3 백만원.

Not acted on: none.

A second opinion from a different AI model was offered; the owner accepted the ADR without one (2026-11-26).

## Outcome
Stage A ran 2026-12-01 (task 6a.15): `get_facts` in `backend/agent/facts.py`, frozen before scoring, two paired runs with and without it on the notes set and the locked set's notes questions. Scores: `evals/results/README.md`, stage A section.
- Against the rule set in advance (at least 2 more number questions right and cited, no losses on prose or the locked set's notes questions): one number question (nt-nn4) is won, cited through its table cell, in both pairs; the second pair-1 win cites no fact. cmp-005, a locked notes question, turned confidently wrong in both runs with facts. The rule is not met on this evidence; stage B is the owner's call at checkpoint 6a.
- Prototype rules that go beyond decision 4, to be written down if stage B goes ahead: a lone match with a stated unit needs label agreement of 0.25 even when large; ratio (PURE) facts are kept only when the label names a rate and the value is a fraction, never exchange rates; shares and per-share amounts never match a table scaled above 원; prior-period cells are skipped by their column, row or caption.
- **Stage B not taken** (owner, 2026-12-02, task 6a.21): the rule was not met, so no `xbrl_facts` table and no ingest. No DART library lowers the cost: dart-fss reads statements only, and Arelle is heavy and reported to fail validation on many DART filings (`research/findings/xbrl-libraries.md`). `backend/agent/facts.py` stays in the repo, wired to nothing, to reproduce stage A (`evals.answer --facts`); revisit only if 6b's notes-set misses trace to search.
