# ADR 0056: A caveat is a note, not a missing part: only what the question asked and the answer lacks makes it partial

Date: 2026-12-02 · Status: proposed (the owner accepts it with checkpoint 6a) · Task 6a.18 · Amends ADR 0051 decision 5 (the outcome rule's input)

## Context
- Verify marks an answer partial when its missing list has anything in it (ADR 0051). Generate filled that list with every gap the model saw, including caveats the question never asked about: "audit report body not in sources" (text-003), "basis not stated" (text-007, cmp-005, num-005-en), "41.34% is as of the filing date" (my-006).
- In checkpoint 6a's oracle run, 43 expected answers came back partial and the judge marked 20 of them correct. Partial is the main reason A4 is missed (`evals/results/README.md`).

## Decision
1. Generate's structured output has two lists. **`missing`**: a part of the question (a figure, period, company, reason) that no claim gives. It makes the answer partial, as before. **`notes`**: at most 3 caveats that qualify the claims. Shown under a "참고:" / "Note:" heading, never counted toward the outcome.
2. Code-known gaps (periods not covered, figures not found, searches the cap skipped), verify's dropped-claim line and the not-covered-company line stay missing.
3. A note is cited by nothing, so code limits it. No note stands beside a refusal. Every amount a note states must be one a kept claim states, so a dropped claim's figure can't come back as a note. Line breaks are folded. A note repeating a missing line, or an empty or repeated note, is left out silently. A note dropped for markup, the cap, a refusal or an amount is recorded as a drop (`target: note`). No dropped note changes the outcome.
4. The eval counts a gap filed as a note: `gap.terms_in_notes` per question and `gap_in_notes` in the summary (expected partials published as whole answers with the gold gap named in a note).

## Alternatives
- **Drop caveats entirely (no notes field).** Rejected: dates and bases are useful to the reader, and the model would push them back into missing.
- **Classify the gap lines in code (keywords such as "기준").** Rejected: no keyword separates "the reason isn't stated" (missing, when the question asked why) from "the basis isn't stated" (a caveat).

## Consequences
- The split rests on the model's reading of the question. A real gap filed as a note makes an incomplete answer look whole. The prompt says a reason, cause or plan the question asked for is missing however it is worded, and `gap_in_notes` measures the leak. A note can still state an uncited fact without an amount; the prompt forbids it, and nothing checks it.
- The judge reads notes as part of the answer text, labelled. Notes are not scored for support or confidently-wrong.
- Doubt review (2026-12-02): 12 findings; the acted-on ones are in task 6a.18's done note. Results: `evals/results/README.md`.
