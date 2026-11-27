# XBRL coverage: DART serves it for every regular filing; the notes for 159 of 180

Date: 2026-11-26 · Check only; the decision is ADR 0037 · Scripts: `research/spikes/xbrl_coverage.py`, `research/spikes/xbrl_match.py` (task 4.3a) (ZIPs cached in git-ignored `data/raw/xbrl/`, 127 MB) · Per-filing results: `research/spikes/xbrl_coverage_results.tsv`

## Question
Today the numbers in the notes to the financial statements (재무제표 주석) are read off the filing's XML tables. These are the widest tables in the corpus: 25–316 columns and 3–4 header rows, which the chunker cuts into column groups (`corpus-stats.md`). DART also publishes the statements as XBRL, where every number carries its own labels: account id, period, consolidated or separate, unit and breakdown. Does DART serve XBRL for our filings, and does it include the notes?

## The API
`GET https://opendart.fss.or.kr/api/fnlttXbrl.xml`, with `crtfc_key`, `rcept_no` and `reprt_code` (사업 11011, 반기 11012, 1분기 11013, 3분기 11014). It returns a ZIP on success and a status message otherwise. The group page scopes it to listed companies' regular reports filed with IFRS XBRL, so 주요사항보고서 are not covered. Source: https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS003&apiId=2019019 (read 2026-11-26).

Each ZIP holds 7 files:
- the instance (`.xbrl`): the facts;
- the schema (`.xsd`);
- linkbases: Korean labels (`_lab-ko.xml`), presentation (`_pre.xml`, the statement and note layout), calculation and definition.

## Results (all 180 regular filings: 30 companies × 6 reports)

| Report | Filings | XBRL served | With notes | Statements only |
|---|---|---|---|---|
| 2023 사업보고서 | 30 | 30 | 17 | 13: CJ CGV, JB금융지주, JYP Ent., KB금융, 리가켐바이오, 삼양식품, 세아베스틸지주, 에이피알, 제주항공, 클래시스, 한미반도체, 한섬, 휴젤 |
| 2024 사업보고서 | 30 | 30 | 24 | 6: JB금융지주, JYP Ent., KB금융, 리가켐바이오, 에이피알, 클래시스 |
| 2025 사업보고서 | 30 | 30 | 29 | 1: JB금융지주 |
| 2026 1분기 | 30 | 30 | 29 | 1: JB금융지주 |
| 2026 반기 | 30 | 30 | 30 | 0 |
| 2026 3분기 | 30 | 30 | 30 | 0 |
| **Total** | **180** | **180** | **159** | **21** |

- **"With notes"** means more than 12 presentation sections. Statement-only files have 8; files with notes have 50–90. Banks use their own section codes (DX…, U…), so sections are counted rather than matched by code.
- **Size:**
  - 743 numeric facts at the low end (제주항공 2023, statements only);
  - 18,529 at the high end (KB금융 2025, with notes);
  - 5,507 on average.
- **What a fact looks like.** From 삼성전자 2025: `TransferOfAmountRecognisedInOtherComprehensiveIncome…` = −49,887,000,000 KRW, decimals −6, tagged consolidated and with an equity-component breakdown. Almost every context carries a breakdown (1,636 of 1,637 for 삼성전자 2025).
- **Standard vs. company ids.** About 15–27% of facts use company-specific ids (`entity00126380:…`). These have Korean labels but don't line up across companies.
- **Little text.** Each file has 0–45 text blocks, all short (the longest seen is 1,415 characters). The notes' explanations stay in the XML filing.
- **Corrected filings work.** KB금융 2025 is a `[기재정정]` final and was served under its own receipt number.

The gaps fall on older 사업보고서 of mid-caps and the two banks. That fits notes tagging being phased in by company size and sector, but the rule and its dates are **unverified**.

## How much of the eval this touches
Development questions with sources, bucketed by where their sources sit (97 questions, 200 sources):

| Where the sources are | Questions | Sources |
|---|---|---|
| Outside III. 재무에 관한 사항 (business, text, events, governance) | 52 | 123 |
| III, other (요약재무정보 and similar) | 27 | 54 |
| III, the statements (연결/별도 재무제표) | 13 | 13 |
| **III, the notes (주석)** | **5** | **10** |

- Only 5 of 97 development questions cite the notes. The test set was written blind to the system (ADR 0020), so this is a fair guess at how often users ask about the notes.
- The statements are already covered as typed numbers by the `financials` table (task 2.7, from the 단일회사 전체 재무제표 API, which is XBRL-derived).

## How well search finds the notes today (keyword, row 1ps)
- **Notes passages are the hardest to find.** The 10 notes sources are found less often than the 190 others:

  | | Sources | Top 10 | Top 20 | Top 50 |
  |---|---|---|---|---|
  | Notes (주석) | 10 | 0.10 | 0.30 | 0.30 |
  | Everything else | 190 | 0.35 | 0.46 | 0.63 |

- **The notes are most of the corpus.** 82,575 of 151,413 chunks (55%) are in the notes, and 93% of those are tables. Finding one passage means picking it out of hundreds of similar tables in the same filing.
- **6 of the 10 are prose about risk management** (text-008, cmp-010). XBRL has almost no notes text, so it can't help these; vectors and the reranker might.
- **4 are numbers in tables**, the kind XBRL tags:
  - treasury shares (num-007: not in the top 50);
  - debt ratio (cmp-005: rank 1);
  - the 북미 segment revenue and the Alabama subsidiary (un-006: neither in the top 50).

  un-006's quote (`북미 | 기업 전체 총계 합계 | … | 631,573`) is a column-group slice of a wide table, hard both to find and to read.
- **How far to trust this.** 5 questions with keyword search only. num-007 and cmp-010 are in task 4.3's embedded slice (삼성전자, KB금융), so tasks 4.4 and 4.5 give a vector and hybrid reading for free.

## Do the facts match the note tables? (task 4.3a spike, 2026-11-26)
Script: `research/spikes/xbrl_match.py` (reads the cached ZIPs and the stored chunks; reruns in seconds). Results: `research/spikes/xbrl_match_results.json`.
- **The task's six filings:** 삼성전자 2025 사업 and 2026 3분기, KB금융 2025, 클래시스 2026 3분기, 현대위아 2025, LG화학 2025.
- **Three added after the doubt review:** NAVER 2024 사업, LIG디펜스앤에어로스페이스 2023 사업, 롯데정밀화학 2026 반기. They cover an older year, a 반기 and more companies.
- **Pooled numbers** are over all nine. The task-six figures differ by at most a point.

**Method.**
- A **notes fact** is a numeric fact whose concept sits in a notes section of the presentation file. DART's section codes starting with 8 are the notes: D8…, DX8… for banks, U8… for company-made sections. D2–D6 are the statements. This rule finds exactly the 21 statement-only filings among the 180. 82–95% of a filing's facts are notes facts. Most of the rest belong to the statement tables, outside the notes.
- A fact **matches** a chunk when the chunk's table shows its value at the table's own unit (a KRW fact of 25,570,974,000,000 shows as 25,570,974 in a 백만원 table). The chunk must be a note table of the same filing with the same basis (연결 / 별도).
- **Matching ignores the sign.** XBRL stores decreases and outflows as positive numbers (사용된 충당부채), while the tables print them in parentheses.
- **A period check** drops a candidate whose caption names the other period (a 당기 table for a prior-year figure). An opening balance in the current table is allowed.
- When several chunks remain, a **label check** picks one. It needs a clear winner on overlap between the fact's labels (the concept's and its breakdown members') and the chunk's row labels, caption and column headers. This is a crude stand-in for the mapper step 6a would build.
- **Chance control.** Every fact is matched a second time with its value nudged: KRW by 3 백만원, ratios by 0.0137, other units by 3 of the last digit. How often the nudged value still gets "cited" estimates how often a value finds a chunk by coincidence.

**Citation: 86% of non-zero notes facts land in one chunk; for small numbers that is weak evidence.** Pooled over 44,344 non-zero notes facts:

| Outcome | All non-zero | Printed value ≥ 1,000 | Nudged value (chance), ≥ 1,000 |
|---|---|---|---|
| Value appears in exactly one chunk | 67% | 70% | 1.0% |
| Several chunks, label check picks one | 19% | 17% | 0.3% |
| Several chunks, still ambiguous | 11% | 10% | 0.3% |
| No chunk shows it | 2% | 3% | 98% |

- **Per filing**, one chunk or label-picked ranges from 83% (KB금융) to 91% (삼성전자 2026 Q3, 롯데정밀화학).
- **Large values are reliable.** A nudged value of 1,000 or more is cited by coincidence 0–2.3% of the time per filing.
- **Small values are not.** For values under 1,000 as printed (counts, rates, small amounts), a nudged value is still cited 18–22% of the time in KB금융, 현대위아 and LG화학, and 0.3–4% elsewhere. A small value found in one chunk needs label or period agreement before it counts as a citation.
- **Weak labels.** 0.2–8% of single-chunk matches have weak label overlap with their chunk (below 0.2; 653 of 8,461 in KB금융). Some are fine (segment tables labelled 기업 전체 총계); the rule can't tell them apart.
- **Zero values** (15,006 facts, 25% of notes facts) can't be cited by value at all. Counting them, about 65% of all notes facts get a chunk citation and 35% would not.
- **Spot check.** A seeded sample of 54 matches (6 per filing, saved in the results file) was read by eye:
  - 52 sit on the row that shows the fact;
  - 2 are plausible but can't be confirmed from the row label (a `합계` row and an `자산 합계` row);
  - none is clearly wrong.

  With no error found in 54, the error rate is below about 6% at 95% confidence (rule of three). That is a bound, not a proof.
- **The period is in the chunk.** Tables are split by period with the period in the caption (당기 / 전기 / 당분기말), so a prior-year fact points at the prior-year table of the same filing.

**Coverage: 73–96% of numeric note-table cells have a fact.**
- By filing: 삼성전자 2025 82%, 2026 Q3 81%; KB금융 85%; 클래시스 93%; 현대위아 92%; LG화학 85%; NAVER 2024 73%; LIG 2023 94%; 롯데정밀화학 2026 H1 96%.
- 91–97% of note tables have at least 80% of their cells explained by a fact.
- **1–4% of tables have no fact at all** (2–17 per filing). These are free-form tables. The main gap is per-entity summaries:
  - 현대위아's summary of subsidiaries' figures holds un-006's Alabama source (`2) 당기말 및 전기말의 연결대상 종속기업의 요약재무정보`). The value 154,449 is in no fact at any scale.
  - NAVER 2024's associates' summaries and 지분법 평가 내역 hold most of its uncovered cells.

  Search over the chunks stays the only way to these tables.
- **Coincidence barely affects coverage.** A fact set from a different filing explains at most 2.7% of the large cells (doubt reviewer's check).

**Finding a fact by its labels: 3 of the 4 sources exist as facts.**
- Search used plain BM25 over character pairs. Each fact's text was its Korean concept label plus its breakdown labels. The pool was limited to the fact's basis and the current period, which the agent would have to work out itself.
- The report-term queries were written after seeing the labels, so they flatter the search.

| Source | Fact | Question as asked | Report terms | Report terms + the table's row label |
|---|---|---|---|---|
| num-007 (자기주식수) | yes | 1 | 15 (`자기주식수 보통주`) | 5 |
| cmp-005 (부채비율 1.1450) | yes | 1 | 1 (`부채비율`) | 1 |
| un-006 북미 매출 631,573 | yes | 48 | 1 (`지역 북미 매출액`) | 2 |
| un-006 Alabama 154,449 | **no** (untagged table) | — | — | — |

- **Standard labels can miss the filing's wording.** The IFRS label for treasury shares reads "발행주식 중 당해 기업, 종속기업 또는 관계기업이 소유하고 있는 주식수", while the filing writes 자기주식수.
- **Adding the row label is a wash.** It helped once (15 → 5) and cost ranks three times (48 → 168, 1 → 2, 1 → 2).
- **Keyword search already handles one.** cmp-005 is rank 1 with keyword search today, so of the four, num-007 is the clearest case where facts could help.
- **"미국" vs. 북미** needs query understanding; it is also a partial-answer question.
- With 3 facts this is anecdote, not a measured rate.

**Other questions the task asked.**
- **Company-specific ids are well labelled.** They make up 3–27% of facts (롯데정밀화학 3%, 삼성전자 8–14%, KB금융, LG화학 and NAVER 26–27%). Every one has a Korean standard label, and the labels read like the filing's row labels (`자기주식 지급주식수`, `유동 금융기관 차입금(사채 제외)`). Some lose their table's context (`순전입(환입)` without the provision's name), but the breakdown labels and the cited chunk give it back. Breakdown labels end in ` [구성요소]`, which should be stripped.
- **Quarterly periods are unambiguous.** Quarterly and half-year filings tag three-month and year-to-date facts with their own dates. For 삼성전자 2026 Q3: 211 facts for 7–9월 2026, 969 for 1–9월 2026, plus the same for 2025. Period resolution can rely on the dates.
- **Units come from the table, not `decimals`.**
  - Five filings tag in the table's unit (−6 ↔ 백만원).
  - 클래시스, NAVER, LIG and 롯데정밀화학 tag some or all facts to the won (`decimals` 0) while their tables are in 천원 (130–548 single matches each).
  - The check only covers facts that matched at the table's unit, so it can't find a mismatch that also blocks the match.
- **Units the spike can't handle.** 22% of note-table chunks in the corpus have no unit (NULL). KRW facts in such a table match only at the won, so a money table that lost its unit is missed. Tables with several units (`주, 천원`) are tried at each.
- **Rounding** is assumed half-up and was not checked.
- **Signs differ for 3–9% of single-chunk matches.** Some of that is coincidence, not a true flip. Citations and number checks must show the table's sign.
- **Notes prose often sits in table chunks.** Notes chunks are 93% tables, and some are prose in one-cell tables: 2 of cmp-010's 3 sources (`위험관리 개요`, `시장위험 관리`). A task 4.8 variant that skips vectors for notes tables would skip that prose too.

**Not checked.**
- **Statement tables:** only notes chunks were loaded, so the same method on `get_financials` figures is untested.
- **Statement-only filings:** 21 of 180 (older mid-cap 사업보고서 and JB금융지주) would have no notes facts. None was in the nine.
- **A 1분기 report** is not in the nine.
- **The cost of a fact table:** about 5,500 facts per filing on average, so roughly a million rows for the corpus. Not measured.
