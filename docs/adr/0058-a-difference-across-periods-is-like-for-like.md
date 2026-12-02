# ADR 0058: A difference between two periods compares like with like

Date: 2026-12-02 · Status: proposed (checkpoint 6a review; the owner's OK pending) · Amends ADR 0050

## Context
- ADR 0050 decision 2 applies the like-for-like rule (the same length of time, counted in months; balances at any two period ends) to percent change and CAGR only. A `difference` took any two figures.
- But a difference between two periods records a direction (`trend`, ADR 0053), and the answer states it as a change: "2026년 3분기 누적 매출액은 2025년보다 100조원 감소했습니다" subtracted a full year from nine months and passed both `calculate` and the number check.
- That shape is the most common mid-year question (작년 대비 올해), so the gap is not a rare edge. The checkpoint 6a review, run with fresh context, found it and showed it with a probe.

## Decision
1. **A difference between two different periods** of amounts, per-share figures or share counts is checked like a percent change: both kinds known, the same number of months, or two balances.
2. **Not checked:** a difference within one period (a gap between two companies or two accounts), and a difference of percentages (a 9-month margin against a full-year margin is a fair comparison in %p).
3. **`derive_period` is exempt:** Q2 = H1 − Q1, Q4 = FY − Q3 and H2 = FY − H1 subtract unlike periods on purpose. It passes `derived=True`, which the model's own calculations never set.

## Alternatives considered
- **Let verification catch it.** Rejected for the reason ADR 0050 gives: verification reruns the same code, so it would confirm the number.
- **Allow it and have the answer say "nine months vs a year".** Rejected: a reader takes "감소했습니다" as a change, whatever the caveat says.

## Consequences
- The model must fetch the like period (2025Q3 year to date) to state a change against last year mid-year. Where it can't, the refusal message says so, and the answer quotes both figures without a change.
- Tests are in `tests/test_calculate.py` (the review section). The fix lands in the checkpoint 6a review commit.
