# ADR 0013: Add quarterly and half-year reports for the current year

Date: 2026-11-23 · Status: accepted (owner) · Amends ADR 0005 (rule 4) and ADR 0012 (scope) · Out-of-scope list amended by ADR 0019 (주요사항보고서 added)

## Context
DART has ten disclosure types (`pblntf_ty` A–J). Type A, 정기공시 (regular reports), holds the 사업보고서 (A001), 반기보고서 (A002) and 분기보고서 (A003). The corpus in ADR 0012 used annual reports only, so on 2026-11-23 the newest data was FY2025 and the 2026 Q1, half-year and Q3 filings were missing. Questions about "the latest" figures would get answers almost a year old.

## Decision
- **Corpus per company:** the 3 latest final 사업보고서 (FY2023–FY2025), plus every final 분기보고서 / 반기보고서 filed after the latest 사업보고서 (today: 2026 Q1, H1, Q3). About 60 filings for the 10 companies.
- **Rolling rule:** when a new 사업보고서 covers a year, that year's quarterly and half-year reports drop out at the next ingest.
- **"Latest" and "after" go by the period a report covers, never its filing date** (clarified in task 2.1): the 3 annual reports with the newest fiscal years, plus quarterly and half-year reports for a later fiscal year. A corrected report (`[기재정정]`) is re-filed under its correction date, sometimes years later, so filing dates would pick the wrong reports (examples in `research/findings/dart-api.md`).
- **Period metadata:** every filing and chunk gets `fiscal_year` and `period` (`Q1`, `H1`, `Q3`, `FY`), taken from the report name's month, e.g. "(2026.09)" → Q3. This assumes December year-ends, which all 10 companies have; ingestion rejects a filing whose month doesn't match.
- **ADR 0005 rule 4 becomes:** keep reports whose name contains 사업보고서, 반기보고서 or 분기보고서, still filtered by name in our code.
- **Structured financials** are fetched for every filing in the corpus (`reprt_code` 11013 Q1, 11012 H1, 11014 Q3, 11011 FY).
- **Out of scope:** event and other filings (types B–J: major events, offerings, shareholdings, exchange filings), and the audit reports attached to each ZIP (as ADR 0005 says).

## Alternatives
- Annual only, with the coverage shown in the UI: least work, but the data looks dated.
- Also add event filings (B, I): different formats, much more work.
- Every quarterly report since 2023: about 150 filings. Each quarterly already includes the prior-year comparison columns, so this adds little.

## Consequences
- The same parser and chunker work, because quarterly reports use the same XML format. Sections marked "기재하지 않습니다" become short chunks.
- Quarterly income statements show both three-month and year-to-date (누적) figures. Chunks and the numbers tool must keep them apart; the test set includes questions that check this.
- Test set: adds recent-quarter questions, and "latest" questions are answered from the newest period.

## Notes from checkpoint 2 (2026-11-25)
- **Rolling rule implemented:** once every filing of a company loads, the ingest command deletes that company's stored filings that are no longer in its corpus (`store.prune_filings`, with their chunks and financial lines). A company with a failed filing keeps everything until a clean run. First real effect: after the FY2026 사업보고서 (March 2027). Task 3.3 keeps the eval snapshot's filings queryable.
