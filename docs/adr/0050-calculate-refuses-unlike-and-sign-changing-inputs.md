# ADR 0050: `calculate` checks like against like and refuses sign changes instead of printing a percentage

Date: 2026-11-30 · Status: accepted (owner, 2026-11-30, checkpoint 6a-C); amended by ADR 0058, 0063 · Task 6a.7 · Details ADR 0042's `calculate`

## Context
- ADR 0042 makes `calculate` the only source of derived figures: the model picks an operation and input ids, code does the arithmetic with exact decimals and named unit conversions. It left open which inputs an operation may take.
- Two fresh-context doubt reviews (task 6a.7) found ways a valid-looking number comes out of valid-looking inputs: a period label alone doesn't say whether a Q3 figure is the quarter or the nine months to date, so Q4 = FY − Q3 or a growth rate could silently compare nine months with a year; 연결 and 별도 figures could mix; a Q4 result kept the inputs' "year to date" kind; growth into a loss printed −150 %, and a loss over negative equity printed a positive return.
- Korean filings and analysts don't express these cases as percentages: they say 흑자전환, 적자전환, 적자지속, 자본잠식.

## Decision
1. **Figures carry what a label doesn't:** `figure()` takes an optional kind (`three_month`, `six_month`, `ytd`, `balance`) and basis (`연결`, `별도`). `get_financials` fills both.
2. **Like with like:** `q4` takes the FY and Q3 year-to-date figures of one year only. A percent change or CAGR needs both kinds and the same length of time, counted in months: a quarter alone 3, a half alone 6, a year to date from January (Q1 3, H1 6, Q3 9, FY 12). So quarter on quarter (Q3 → Q4, Q4 → next Q1) and H1 → H2 are allowed; nine months against a year, or a quarter against a half, are not. Balances may compare any two period ends. A CAGR spans whole years, so its two figures also end in the same quarter. The base period may not end after the new one; one period for both is a comparison across companies and is allowed. Any input with a basis means all must have the same one.
3. **A result describes itself:** a period worked out inside a report (`derive_period`: Q4 = FY − Q3, Q2 = H1 − Q1, H2 = FY − H1, from one year's year-to-date figures) is that period, `three_month` for Q2 and Q4 and `six_month` for H2, so two of them compare like with like; other results keep the period and kind only when every input shares them, never for a growth rate, so chained steps meet the same checks.
4. **Signs:** percent change from a base ≤ 0 or into a new value < 0, a ratio over a denominator ≤ 0, and a CAGR with a non-positive end are refused; the message names the word the answer should use.
5. **One rounding:** shown values round half up; `Calculation.rounded(places)` is what answers and the 6a.9 number check both use. Inputs above 10²⁰ 원 are refused, so every value shows exactly within 34 digits.

## Alternatives considered
- **Compute everything and let verification judge.** Rejected: verification recomputes with the same code, so it would confirm the misleading number.
- **Infer the kind from the period label.** Rejected: "2025Q3" is both the quarter and the nine months to date in the same report.
- **Compare period labels (Q3 with Q3).** Rejected at checkpoint 6a-C: it refused quarter-on-quarter growth (전분기 대비), a quarter is three months whatever its label. Answers should name a quarter-on-quarter change as such, since it carries the season.
- **Print growth across a sign change (e.g. −150 %).** Rejected: readers of Korean filings expect 적자전환; a percentage misleads.

## Consequences
- Only `get_financials` figures enter the ledger (they carry kind and basis), so a figure quoted from filing text (e.g. 연구개발비) can't be calculated with yet: the answer can only quote a rate the filing states. A later task decides how text figures enter. And when a sign change is refused, the model writes 흑자전환/적자전환 from the prompt; code knows the signs and could write that wording itself (6a.9 or 6b).
- Not checked (accepted): mixing companies (comparisons across companies are legitimate), a sum over overlapping periods, and one number entered under two source ids (ADR 0049 gives each figure one id). The 6a.9 number check compares against the stored financials.
- Results are in `tests/test_calculate.py`; the review findings are in task 6a.7's done note.
