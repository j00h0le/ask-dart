# ADR 0051: Verify checks each claim's citations with one model call and its numbers in code, then picks answer, partial or refuse

Date: 2026-12-01 · Status: accepted (owner, 2026-12-01); amended by ADR 0053, 0056, 0063, 0064, 0076 · Task 6a.9 · Details SPEC §10.3 step 6 and ADR 0042's verification

## Context
- Generate (task 6a.8) keeps only claims whose ids are known and writes every derived number through `calculate` (ADR 0042, 0050), but nothing checks that the cited sources say what the claim says, or that a number the model typed is the figure it cites. Its outcome is provisional.
- ALCE (`research/findings/agentic-rag-references.md` §4): citation recall (the cited set together supports the claim) and precision (each citation needed), at most 3 citations per claim. TAT-QA and FinanceBench count scale and sign errors apart and allow rounding; the tolerance is fixed here, before the first run.
- Claims cite statement figures and calculations (values code holds exactly) and passages (text whose numbers are in the table's own unit, which code can't read reliably).

## Decision
`backend/agent/verify.py`, a node after generate (`understand → search → generate → verify`):
1. **Calculation inputs fold in:** ids that are inputs of a calculation the claim also cites are removed from the claim (the citation list shows them as that calculation's inputs).
2. **Numbers, in code,** for each claim citing a figure or calculation. An amount is a number followed by a unit (원, 천원, 백만원, 억원, 조원, 조/억 alone, `N조 M억원`, ₩/KRW with trillion/billion/million, `… won`, %, 퍼센트, %p, percentage points, 주/shares, 원/주, per share; a money amount after 주당 is per share). Years, quarters, counts, 주년 and 52주 are not amounts. Each amount must match a value the claim cites (a figure, a calculation, or a calculation's inputs) of its dimension:
   - **Tolerance:** the value rounded half up, or (amounts only) truncated, to the claim's last shown digit equals the amount, *and* the gap is at most 0.5 % of the value (amounts) or 0.05 %p (percentages). So `300.65조원`, `300.7조원` and `300조원` match 300.65조; `3조원` doesn't match 2.6조, nor `10%` 10.46 %.
   - **Period, per amount:** the nearest period phrase before the amount (a year, with 분기/반기/Q/H/FY, a month range such as 1~9월 or 7~9월, and 누적/누계 where written; English forms alike) must be the matched figure's: same year (a growth rate's: one of its inputs' years), the same quarter or half when one is named, a year alone only for an FY figure or a year-end balance, and a year-to-date figure past Q1 named 누적 (a quarter alone not). A claim naming no period skips this check.
   - **Sign, per amount:** a minus written must match a negative value. A negative level (money, shares) needs a minus or a loss word just before it (손실, 적자, 유출, 마이너스, loss, deficit, outflow, negative); a negative change (%, %p) also accepts 감소, 하락, 줄, decrease, decline, fell, down. A positive level with a loss word just before it is a sign error too.
   - **Classes:** `number_unit` (matches only at 10¹, 10², 10³, 10⁴, 10⁶, 10⁸ or 10¹² off either way), `number_sign`, `number_period`, `number_value` (matches nothing). Any of them drops the claim. In a claim that also cites a passage, an unmatched amount is not dropped here but sent to the model flagged ("amount not among the cited figures"), and checked again in code if the passage is dropped (5).
   - Percent as a fraction (`23.18%` vs a passage's `0.2318`, notes set `nt-nn4`): the same value; code only meets percentages it computed, so the rule is in the verify prompt.
3. **Derived figures recomputed:** each cited calculation is rerun through `calculate` from the ledger's figures (op, inputs, a CAGR's given years); a different value drops the claim (`calc_mismatch`, a bug guard).
4. **Claims, by the model:** one structured call on the verify role (ADR 0044) over the claims left, each with only its cited sources (passage text as generate saw it, figure lines, a calculation's basis, period, formula, result and input figure lines) and any flagged amounts; claims and sources are both wrapped as data. Per claim: `supported` (the cited sources together state it, not merely share its words) and `unneeded` ids (one that supports no part of the claim alone and whose removal leaves it supported).
5. **Code acts on the verdicts:** unsupported → dropped (`unsupported`); no verdict → dropped (`unverified`); two verdicts for one claim → the stricter; unknown claim numbers and ids ignored. Unneeded ids are dropped (`unneeded_citation`) while the claim stays, unless none would be left or the id is the figure or calculation an amount matched; then step 2 runs again on what's left. A claim still citing more than 3 ids is dropped (`citation_cap`).
6. **Companies covered:** each company the question resolved to must be among a kept claim's sources; otherwise a missing line names it.
7. **Outcome:** refuse when no claim is left; partial when claims are left and anything is missing (code's gaps, the model's "missing", a company not covered, or any claim dropped by generate or verify, which adds "some statements could not be confirmed in the filings"); answer otherwise. Citations are renumbered after the drops.
8. **Every drop on the run's state** with its stage and reason: the reranker cutoff (`cutoff`), generate (`generate`), verify (above); logged as `answer_verified` with counts per class.
9. **Failure is closed:** a verify call that fails or meets a cap ends the question as an error (the graph's `model_error`, `spend_cap`, `time_cap`); unverified claims are never published.

## Alternatives
- **Code checks only.** Rejected: most claims cite passages, which code can't judge.
- **The model checks numbers too.** Rejected: models misread scale; values code holds exactly are checked exactly.
- **One call per claim (ALCE's NLI per statement).** Rejected for 6a: up to 12 calls against the 60 s cap; one call with numbered claims keeps verdicts per claim.
- **A relative tolerance alone (rtol 3 %, Kobeissi).** Rejected: 3 % of 300조원 is 9조원; display rounding, capped at 0.5 %, is the only slack.
- **Keep the first 3 ids before checking.** Rejected (review): it can cut the figure a number needs.
- **On a failed verify call, publish code-checked figure claims.** Not now: an error is simpler and never wrong; revisit if verify failures show up in the eval.

## Consequences
- One more Haiku call per answered question: worst case about 40K input tokens, under $0.01 at ADR 0044's prices; the outcome now comes from verify.
- Not checked in code: numbers in claims citing only passages (the model's job), the account a figure is called, a sign word far from its number. The A2 judge (task 6a.12) measures what slips through.
- Results: `tests/test_verify.py`; the first answer-level run (task 6a.14) reports drops by class.

## Hand run
Before acceptance, 13 development questions run end to end (2026-12-01) found two false drops, both fixed above: month ranges weren't read as periods, and a calculation shown without its basis and inputs read as unsupported. Generate's concluding comparisons then cited figures without the ratio; its prompt now repeats the calculations as placeholders.

## Doubt review
A fresh-context reviewer tried to disprove the first draft (2026-12-01), 12 findings. Taken: the tolerance contradicted its own example and let coarse rounding through (now capped at 0.5 % / 0.05 %p); years were checked per claim, not per amount, and kinds not at all; the sign check worked one way, from any word in the claim; no company coverage check; generate's drops no longer made a partial; a passage citation let a wrong number skip code and then be dropped unchecked; units missing (₩, 퍼센트, 주당, 52주, 주년); 10¹ and 10² scale slips; claim text not wrapped as data, duplicate verdicts; capping before checking. Not taken: a different fallback on verify failure (decision 9 already never publishes unverified claims); the cost estimate used the wrong price.
