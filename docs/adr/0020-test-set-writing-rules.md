# ADR 0020: How test questions are written, and a held-out set

Date: 2026-11-23 · Status: accepted (owner) · Amends ADR 0015 (test set) · Amended by ADR 0024 (sources carry a verbatim quote; held-out set drafted by a fresh agent blind to the system and checked by the owner, per ADR 0024's own amendment) · Amended by ADR 0080 (the held-out set is scored once, at step 9, on the local stack)

## Context
We write the test set (task 3.4) after building the parser, chunker and keyword search, so questions can drift toward what our system already handles well: phrased like our section titles, about tables our chunker keeps whole. The scores would then flatter the system. And every component is tuned against the same questions it's scored on (steps 4–6), so later scores can overfit them.

## Decision
- **Write questions blind to the system.** Draft them from each report's table of contents and from analyst-style question templates per type, before running any search on them. Answers and source locations (filing + section + page) come from the filing itself (DART's viewer or the parsed report) and from the structured financials, never from our search results.
- **AI may draft; the owner checks every answer and source by hand** (unchanged from ADR 0015).
- **A held-out set:** about 20 questions, spread over the types and written by the same rules, are kept apart. They aren't used while building or tuning anything. They're scored only at the step 7 run on the deployed system and the step 9 final run, and reported separately, so a gap between the development set and the held-out set shows overfitting.
- **A new type, event / cross-document** (about 8 questions), for questions that need a 주요사항보고서 and a regular report together (ADR 0019).
- **Size:** about 110 questions in all (about 90 development + about 20 held-out), plus about 15 English duplicates of development questions, scored separately.
- **These rules are written into `evals/README.md` before drafting starts**, next to the lock rule (edits need the owner's OK, with the reason recorded).

## Alternatives
- **No held-out set:** every question informs tuning, but no evidence against overfitting.
- **Questions from real users:** the most honest, but there are no users before the demo exists.
- **A larger held-out set:** stronger evidence, but each held-out question is one fewer for the per-type counts the ablation needs.

## Consequences
- Tasks 3.3 and 3.4 implement the split (the harness can run the development set, the held-out set, or both).
- The layer-by-layer table (steps 3–5) and tuning use the development set only.
- The write-up reports both sets' scores side by side.
