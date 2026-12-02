# ADR 0031: Test-set sources may list alternatives; questions carry expected figures, missing parts, clarify options and tags

Date: 2026-11-25 · Status: accepted (owner, task 3.4) · Amends ADR 0024 and ADR 0030 (a quote counts only in its own filing) · Amended by ADR 0047 (probe and notes sets)

## Context
An independent review of the draft question templates (task 3.4) found that the format from task 3.3 couldn't score several question types fairly:
- Each 사업보고서 repeats the previous two years' figures, and a corrected event filing sits beside its original in the snapshot. With quotes matched only in their own filing (ADR 0030), finding the same fact in another filing scored as a miss.
- The scorers for later steps need the expected number and unit, what a partial answer is missing, and the readings a clarify question asks between. None had a field.
- Keyword search gets questions that reuse section-title words almost for free, which would understate what vector search adds in step 4.

## Decision
- A source may list `also`: the same fact in other filings. Finding any one of them finds the source. The gold stays the filing for that year (or the final corrected version); the others are alternatives.
- New optional fields: `figures` (label, value, unit), `missing` (required for partial answers only), `clarify_options` (two or more, clarify only), `tags` (a fixed list: ds002, tempting, false_premise, injection, unit_trap, negation, bank, separate_basis, no_period).
- `title_overlap` (high / low) is required on every question with sources; results record it, so step 4 can split its gain by it.
- Writing rules for restated figures, ratios, corrections and questions with no period are in `evals/README.md`.

## Alternatives
- **Any filing counts:** simpler, but a match in last year's text would count as a correct citation for this year.
- **Sources as any-of groups at the top level:** more general, but harder to read than one gold source with alternatives.

## Consequences
- All additions are optional or new, so the task 3.3 harness and sample questions still work (the samples gained `title_overlap`).
- Writing a source takes a little longer when a fact repeats across filings.
