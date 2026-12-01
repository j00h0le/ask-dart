# ADR 0053: Verify reads an amount's period and direction words inside its clause, on the side its language puts them

Date: 2026-12-01 · Status: proposed (owner review at checkpoint 6a-D) · Checkpoint 6a-D review · Amends ADR 0051

## Context
- ADR 0051 checks each amount's period against "the nearest period phrase before the amount" and its sign against a loss word before it.
- The checkpoint 6a-D review showed both miss where the word comes after the number. Korean puts the verb after the amount ("42조원 감소"), and English puts the period after it ("KRW 300 trillion in 2024").
  - A rise written as a fall passed the code check. "42조원 감소" was kept although revenue rose 42조.
  - An English claim with the wrong year passed unchecked.
  - A correct English claim naming two years was dropped, because the first amount's year was read as the second amount's.

## Decision
- **Period:** an amount's period is the nearest period phrase before it or after it, within its clause. A clause ends at a comma, a semicolon, a full stop, "and", 및, or a Korean connective such as 이며 or 했고, and at the next amount. Korean reads the phrase before the amount first, English the one after. Either language falls back to the other side.
- **Direction, for a change only:** a change is a calculated difference, growth rate or CAGR between periods. A minus sign or a fall word (감소, 줄, fell, lower…) says down; a rise word (증가, 늘, rose, higher…) says up. The nearest word in the clause counts: after the amount first in Korean, before it first in English. A negative change needs "down", a positive one must not say "down", and a minus beside a rise word is refused.
- A level (a figure, a ratio, a derived quarter) keeps ADR 0051's loss-word check. A verb after a level ("300조원으로 감소") describes the change that led to it, not its sign.
- `check_numbers` takes the answer's language.

## Alternatives
- **Read both sides with no preference:** a word in the previous clause would contradict the verb that belongs to the amount.
- **Leave direction to the verify model:** ADR 0051 puts numbers in code because the model is the weaker check.

## Consequences
- Generate writes a fall as "-42조원 감소", a double negative that the check accepts. Rewording it is on the generate carry list.
- An amount followed straight away by another amount in brackets ("42조원(16.28%) 증가") gets no direction from its own clause. A positive value is then accepted, as before this ADR.
- Tests: `tests/test_verify.py` (direction, English periods, bracketed Korean periods).
