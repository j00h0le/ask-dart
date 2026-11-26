# XBRL coverage: DART serves it for every regular filing; the notes for 159 of 180

Date: 2026-11-26 · Check only, no decision · Script: `research/spikes/xbrl_coverage.py` (ZIPs cached in git-ignored `data/raw/xbrl/`, 127 MB) · Per-filing results: `research/spikes/xbrl_coverage_results.tsv`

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

## Not checked
- **Whether every note table in a filing has a counterpart in its XBRL.** The test would match XBRL facts against parsed table cells for a few filings.
- **How to cite an XBRL fact.** A fact has no position in the document. A citation would still have to map it to the note table's chunk, like `get_financials` figures (ADR 0035).
