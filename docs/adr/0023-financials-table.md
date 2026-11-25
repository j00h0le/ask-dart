# ADR 0023: Structured financials table with amount columns that each mean one thing

Date: 2026-11-24 · Status: accepted (owner, task 2.7)

## Context
The numbers tool (`get_financials`, step 6) and the automatic answer keys for number questions (ADR 0020) both read DART's structured financials: the full financial statements API, `fnlttSinglAcntAll` ([docs](https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS003&apiId=2019020)). The 60 real responses for the first 10 companies showed:
- **One field, three meanings.** `thstrm_amount` means a different thing in each statement and report:
  - Income statements in a quarterly or half-year report: the quarter alone. Samsung 2026 H1 revenue is 171.5조, which is Q2 only.
  - Income statements in an annual report: the full year.
  - Cash flow: year to date.
  - Balance sheet: the balance at period end.
  
  `thstrm_add_amount` holds the year-to-date figure, but only for income statements in quarterly and half-year reports (Samsung H1: 305.4조).
- **No natural key.** In the equity statement (SCE) one account repeats once per equity column, and even (statement, account name, detail) can repeat, e.g. two "기타" cash-flow lines.
- **Names drift, ids don't.** Account names change between years and reports (매출액 / 영업수익, 당기순이익 / 반기순이익 / 연결당기순이익). The XBRL `account_id` stays the same: every non-bank company has `ifrs-full_Revenue` in all six of its filings.
- Five companies have no `IS` and report revenue in the comprehensive income statement (`CIS`). KB금융, a bank, has no revenue line at all.
- Every row's `rcept_no` is the filing's own receipt number. All amounts are whole numbers in won (strings, `""` when blank).

## Decision
Migration `20261124024257_financials.sql` creates `financials`, one row per statement line of a filing:
- **Three amount columns, each with one meaning.** Ingestion translates DART's fields into them:
  - `three_month_amount`: the quarter alone. Income statements (IS, CIS) in Q1, H1 and Q3 reports only.
  - `ytd_amount`: the year from its start. Income statements, cash flow (CF) and equity changes (SCE); in an annual report, the full year.
  - `balance`: the balance sheet (BS) at period end.
  
  Check constraints make each column hold only what its name says.
- **Linked to its filing.** `rcept_no` references `filings` with `on delete cascade`, so re-ingesting a filing replaces its financials too. The ingest command writes the chunks and the financial lines in the same per-filing transaction (ADR 0022). Each row is keyed by `(rcept_no, line_no)`, where `line_no` is DART's order. Company, fiscal year and period are copied onto each row for filtering, with an index on them.
- **Consolidated statements (연결) first, separate (별도) only as a fallback.** All 60 filings have consolidated ones. `basis` uses the same labels as `chunks.basis`.
- **Kept as DART gives them:** the XBRL `account_id` (null when DART has none), `account_name`, `account_detail` (equity column), and `currency` (KRW, amounts in won).
- **Access: server only,** the same as ADR 0016. pgTAP tests cover access, constraints and the cascade.

## Alternatives
- **Store DART's two raw fields** (`amount`, `add_amount`): simpler to load, but every reader would need to know what the fields mean per statement and period. "Revenue for H1" read from `amount` would silently give Q2 alone.
- **Key by (company, year, period, statement, account)**, as the task first said: the real data repeats those, so it can't be a unique key.
- **Separate statements too**: twice the rows for figures we only need when consolidated ones are missing, which happens for none of the current companies.

## Consequences
- `get_financials` should match accounts by `account_id`, fall back to names, and look in `CIS` when a company has no `IS`. A bank needs its own accounts: 순이자이익 instead of 매출액.
- A Q4 three-month figure isn't stored: compute it as the annual `ytd_amount` minus Q3's.
- Prior-year columns (`frmtrm_*`) aren't stored, because the earlier years come from their own filings. FY2022 figures are therefore not in the database.
- About 255 rows per filing: ~15k for the first 10 companies, ~46k for all 30.

## Notes from checkpoint 2 (2026-11-25)
- **Receipt check:** every line DART returns names its receipt (`rcept_no`). The cache is keyed by period, so after a correction it can hold the original's numbers. An answer for another receipt is fetched again; if it still doesn't match, the filing fails rather than store another version's numbers. All 180 stored reports matched when checked.
