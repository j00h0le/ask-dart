# ADR 0047: Probe and notes sets: test set format with a split, unresolvable names and periods, locked like the test set

Date: 2026-11-30 · Status: accepted · Tasks 6a.2a, 6a.2b · Amends ADR 0031 (format)

## Context
- **Refusals and ask-backs need their own questions.** ADR 0034 adds a probe set of 30–40 questions: companies outside the corpus, periods not covered, false premises, near-miss metrics and ambiguous names. These are scored on outcome (A3, the clarify rate) and on query understanding (6a.3).
- **Notes need a diagnostic set.** ADR 0037 stage A scores `get_facts` on 12–15 notes questions, half numbers and half prose.
- **The test set format couldn't say what a probe expects.** Its `query` names companies by stock code and periods by labels the corpus holds. A probe expects the opposite: "애플" is outside the corpus, "LG" fits two companies, 2026 Q4 has no report yet. The understand eval compares the resolver's output with the gold, so the gold needs the resolver's terms.
- **The cutoff must not be tuned on what it's judged on** (ADR 0041 finding 3): task 6a.13 tunes the score cutoff on half the probes and reads A3 on the other half. Each probe has to say which half it's in.

## Decision
- **Same format, own files.** `evals/probes.jsonl` (`set: "probe"`) and `evals/notes_set.jsonl` (`set: "notes"`) load with `load_testset`. Every check in `evals/testset.py` applies to them.
- **`split`: "tuning" or "judging"**, required on every probe and refused anywhere else. Probes are written in matched pairs from one template, one instance per half, so both halves hold the same mix; the split is set when written, before any system runs on it.
- **`query` gains three optional keys**, mirroring `backend/agent/resolve.py`:
  - `not_covered`: names as written for companies outside the corpus;
  - `ambiguous`: {name as written: [candidate stock codes in the corpus]};
  - `missing_periods`: labels or `YYYY-MM-DD..YYYY-MM-DD` event ranges the corpus doesn't hold.
- **A period is labelled by the report it would need.** A fourth quarter is the FY report (2026 Q4 → `2026FY`, missing). A figure another covered report prints in its comparison columns is not missing, checked item by item: 2021–2022 in the 2023 report's earlier columns (`2023FY`); last year's Q1/H1/Q3 flows in this year's report for that quarter (`2026Q3`). Last year's quarter-end balances are mostly missing (a quarterly balance sheet compares with the prior year end); cash and equity are the exception, printed in the cash-flow and equity statements.
- **`type` on probes:** refuse → `unanswerable`, partial → `partial`, clarify → `query_understanding`, a correction → `unanswerable` (as locked X6), a control → its own type.
- **The split binds every probe-driven change,** not only the cutoff: the understand prompt, `aliases.json` and the evidence rules change only on tuning-half results. The judging half is read, never tuned on.
- **New tags** to report probes by kind: `uncovered_company`, `uncovered_period`, `near_miss`, `ambiguous_name` (`false_premise` exists).
- **Locked like the test set.** The floor guard flags any changed or removed line in either file. Edits need the owner's OK, logged in `evals/README.md`.
- **Written under ADR 0020's rules.** The owner approves templates (`evals/templates.md`, probes and notes sections). A fresh agent, blind to the code, the development questions and the build conversation, writes the questions. The owner checks every expected outcome.

## Alternatives
- **Add the probes to the locked test set.** Rejected in ADR 0034: it would change the locked scores' series.
- **Free-text expectations ("should refuse: Apple not covered").** Simpler to write, but the understand eval couldn't score company and period resolution on probes, and a typo would score as a miss.
- **Label a fourth quarter `2026Q4`.** Closer to how people say it, but the corpus has no quarterly report for Q4: the resolver maps it to the FY report and the eval would need its own translation.
- **Split probes at random at scoring time.** Rejected: a seed is easy to change after seeing results; a split written into the file isn't.
- **Alternate within each kind.** Rejected after the doubt review: in template order, every partial and contested case fell into the judging half.

## Consequences
- Every new field is optional or new, so the locked set and every existing eval still load unchanged.
- `ExpectedQuery.ambiguous` is a tuple of (name, codes) pairs, so the query stays hashable.
- The probe and notes questions themselves, and the doubt review of their templates, are recorded in `tasks/todo.md` (6a.2a, 6a.2b) and the change log in `evals/README.md`.
