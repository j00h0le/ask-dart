# ADR 0063: Figures read by code from three standard DART tables

Date: 2026-12-03 · Status: accepted (owner, 2026-12-03); build deferred (owner, 2026-12-03, `tasks/plan.md`); readers superseded by 0068 (decision 9 kept) · Tasks 6b.3a (decision), 6b.3b (build) · Amends ADR 0050 (its first consequence), ADR 0042, ADR 0051 (amounts in 명 and 주); builds on ADR 0058

## Context
- Under ADR 0050 a calculation input may only be a `get_financials` figure. A number in a filing's text table can be cited but not computed with. In my-002 the answer had all three headcounts and couldn't state the increase.
- Three doubt reviews (2026-12-03) shaped this decision:
  - **The model quotes a number with its period and unit.** Rejected: numbers repeat inside a chunk, and a quarterly table has four in-range columns. A wrong column reached only the verify model, which ADRs 0050 and 0058 rule out.
  - **Code pins any cell the model names.** Rejected: our stored markdown loses table structure. Merged cells are copied into every position, header rows look like body rows, interim prior-year columns are full years, and staff tables declare 백만원 above the headcount column.
  - **Code reads three standard forms** (this decision). Accepted, with stricter readers. The third review showed that even the fixed forms hold subtotal rows, filer typos, totals that don't add up, correction copies, and values that change between filings.

## Decision
1. **Readers run when gather builds the evidence.** Each takes only the cells below. Each read cell becomes a figure with:
   - an ASCII id (`<passage id>:<key>`);
   - the form's own row name as its label;
   - a period, kind, unit and basis fixed by this decision.

   It is listed in `<figures>`, cites its passage, and is used by its figure id. The draft schema doesn't change.
2. **Which passages a reader takes.** The form's title (직원 등 현황, 주식의 총수 현황, 주요배당지표) must come before its header rows, with at most a 기준일/단위 line or a section heading in between. A passage is skipped when:
   - it contains `정정 전` (the version before a correction);
   - it is a continuation chunk without the header rows;
   - its header rows differ from the form's.
3. **직원 등 현황:** one figure, the company total: the 합 계 column under 직 원 수, on the `합 계 | 합 계` row. Key `staff_total`, unit 명, kind balance, no basis. The table is skipped unless:
   - every other row's 성별 is 남 or 여;
   - no 사업부문 and 성별 pair repeats;
   - the body rows' 합 계 cells add up to the total.
4. **주식의 총수 현황:** three figures from the 합계 column only:
   - Ⅳ 발행주식의 총수 (`shares_issued`);
   - Ⅴ 자기주식수 (`shares_treasury`);
   - Ⅵ 유통주식수 (`shares_outstanding`).

   Unit 주, kind balance, no basis. The table is skipped unless Ⅳ − Ⅴ = Ⅵ. Rows Ⅰ and Ⅱ and the class columns are not read, because their columns often don't add up and Ⅱ is easily taken for Ⅳ.
5. **주요배당지표:** 현금배당금총액 only. Keys `dividend_total_cur`, `_prev` and `_prev2`, unit 백만원, no basis.
   - **Kind:** the year to date. In an annual report that is the full year. In an interim report 당기 is the period to date, and 전기 and 전전기 are full years.
   - **Columns:** the second header row must give each column a 기수 or a year (`제N기`, `제 N 기`, `제N기 (YYYY년)`, `제N기 N분기`/`반기`, `YYYY년`), counting down by one. When a year is shown, 당기's year must be the filing's fiscal year. Otherwise the table is skipped.
   - **Rows not read:** 당기순이익 and 주당순이익 (`get_financials` gives them), the repeated per-share rows (the stored markdown no longer says which is 보통주; a converter fix for later), and 주당액면가액.
6. **Period of a balance:** the table's single 기준일 (`YYYY년 MM월 DD일` or `YYYY.MM.DD`) must be the end of the filing's own period (03-31 Q1, 06-30 H1, 09-30 Q3, 12-31 FY of its fiscal year), or nothing is read.
7. **Sign:** cells are plain unsigned numbers. A lone `-` or anything else is not read.
8. **One value per company, key and period.** If two filings in the evidence give different values (a dividend changed at the shareholders' meeting), the later filing's value is the figure. The earlier one is not added.
9. **Claims are held to these figures in code.** `명` becomes a dimension (people), wired into display, `calculate` and the number check. A 명 or 주 amount in a claim that cites a passage a reader took figures from must match one of that passage's figures, or the claim is dropped (`number_value`). It is never passed to the model. A 명 amount in any other claim is read as words, as today.

## Alternatives considered
- **The model quotes the number,** or **the model names a cell for code to pin.** Rejected for the reasons in Context.
- **Store table structure at ingest,** then read any table. Deferred by the owner: a Tier 1 ingest change plus another re-chunk.
- **Keep refusing passage numbers.** Rejected by the owner (2026-12-03).

## Consequences
- **Covered:** total headcount (my-002), issued, treasury and outstanding shares, and total cash dividends, across years. **Not covered:** per-division headcount, per-share dividends, segment sales and R&D. These stay quotable but can't be computed with.
- **Residual risks:**
  - a filer's stale numbers under a correct 기준일;
  - a claim naming the wrong concept for a right figure ("발행주식" for 유통주식수).

  Labels are the form's exact row names, and verify reads them.
- The build writes a findings note with how many form tables each reader takes and skips across the corpus. Its tests use the reviewed cases: NC's 성별합계 and duplicate rows, 셀트리온 H1, 리가켐바이오 and 하이브 shares, SK하이닉스 FY2025 dividends in two filings, NC's 정정 전 copy, POSCO's dotted 기준일, JB금융 year columns, 제주항공's blank 기수, and my-002.
- At acceptance, the status lines of ADRs 0042, 0050 and 0051 say "amended by 0063".
