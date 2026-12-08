# ADR 0071: Step 6b's Anthropic limit is one total for the step, not a month split

Date: 2026-12-04 · Status: accepted (owner, 2026-12-04) · Amends ADR 0061 decisions 10 and 11

## Context
- ADR 0061 split step 6b's Anthropic limit into $25 for December and $65 for January, and the spending plan (`research/findings/6b-spending-plan.md`) put most runs, 6b.11's development run among them, in January to fit December's share.
- The month split was holding the work back. The project's aim is a working portfolio project as soon as possible (owner, 2026-12-04), and the runs so far have cost far less than planned (re-price 1).

## Decision
1. **One Anthropic limit for the whole step: $90** (the two months' $25 + $65). No run waits for a month to change. The owner sets the console limit to match.
2. **The stop rule reads the step's total:** the work stops for the owner as soon as the re-priced runs left pass what's left of the $90, or the Voyage runs left pass what's left of the step's $30 (unchanged). The cut order stays; its third cut (moving checkpoint 6b's runs to the next month) no longer applies.
3. Voyage $30 over the step and OpenAI $3 a month are unchanged; each run's `--max-spend` is still 1.5 times its own price.

## Alternatives
- **Keep the split:** 6b.11 onwards would wait until January.
- **A higher total:** not needed; measured runs are under the plan.

## Consequences
- The plan's December and January rows are read as one list in build order.
- Runs go ahead now, with spend checked against the step total at each re-price.
