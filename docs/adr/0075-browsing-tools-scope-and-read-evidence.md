# ADR 0075: Browsing tools: scoped to the question's filings, and a section read graded as evidence

Date: 2026-12-04 · Status: accepted (owner, 2026-12-04); the staged agent's record (ADR 0078) · Task 6b.12 · Tier 2, with the evidence rule at Tier 1 (answer/partial/refuse logic) · Builds on ADR 0035, 0042, 0060, 0065, 0067

## Context
- SPEC §10.3 gives the research loop `list_filings`, `list_sections` and `read_section`: see what is covered, browse a report's standard contents (I–XII), and read a section whole ("search small, read big", SPEC §15 item 4). ADR 0065 set the scope rules for the search tools; the browsing tools name filings by receipt number, which those rules didn't cover.
- The evidence check (ADR 0067) passes a sub-question on a passage at or above the search's cutoff or on a figure, and sends band and fallback passages to a grader. A section read has no search and no scores, so none of those rules fits it.
- Sections run from 1 chunk to over 500 (a notes section is ~160,000 characters); a tool result is capped at 6,000 characters.

## Decision
1. **Scope.** `list_filings` takes a scope company and lists its filings on file (the eval's snapshot only), newest first, marking those in scope and naming the asked periods the resolver found missing (`PeriodResolution.missing`). `list_sections` and `read_section` open a filing only when it is a scope company's and either the report for one of the scope's search periods or an event filing dated in its event range; when the scope names neither periods nor dates, any of the company's filings, unless every asked period is off file. Anything else is refused with the reason. In an oracle run they see only the gold sources' filings, and every read is logged (ADR 0060 decision 6).
2. **A read.** The section path is a prefix (the section and its subsections), read in chunk order, at most 10 chunks, with a basis the question wrote (its chunks and those with none, as search filters); a longer section says how many chunks were left unread and points to a subsection or a search. Each chunk keeps its `rcept_no#chunk_index` id. Only chunks read become evidence.
3. **Carried as a search result** with `read` set to the path, no queries and unscored passages, under the filing's target, so generate numbers and cites it, verify checks it and the complex route labels it like any search. The cutoff rule's eval (`agent_scores`) skips reads; the trace counts them apart (`sections_read`); the loop's search cap doesn't count them.
4. **The evidence check grades a read's chunks like a fallback search's passages** (ADR 0067): unscored, after any band passage, within the grader's cap of 12. A chunk graded out leaves the evidence and is logged at stage "evidence" ("section read"). A read alone passes a sub-question only when the grader finds a chunk that states what it asks; a read never stops band passages from being graded.

## Alternatives
- **Pass on any read with chunks, ungraded** (this ADR's first draft): the model picked the section, as it picks a figure. Rejected after the doubt cycle: a read of the wrong section, or the first 10 chunks of a 200-chunk one, would pass, so the sub-question would be neither retried nor reported missing; a figure is keyed by account and period, a section is any text.
- **Leave reads out of the evidence check:** a loop that found its answer by reading would fail, retry and report the part missing while the evidence reached generate, contradicting itself; rejected.
- **Read the whole section whatever its size:** would blow the loop's prompt cap on any notes section; rejected for the 10-chunk read with the remainder named.

## Consequences
- A grade call more when a loop's only evidence is a read (one per check, as for a fallback).
- Known limits:
  - When a cutoff passage or a figure passes the check, or the check is ungraded (both grader models failed, or no loop time was left), a read's chunks reach generate ungraded, as a fallback search's do (ADR 0067); verify checks every claim drawn from them.
  - Read chunks queue last for the grader: past its cap of 12 they leave the evidence for good (the model must read again), while band passages past it wait for the next check.
  - In an oracle run a read of a gold filing still brings that filing's other chunks; and a gold filing outside the scope's periods, which the oracle's search would return, is refused here.
  - `list_sections` counts every chunk, while a read under a written basis counts only that basis's chunks and those with none. Each chunk the model sees is cut to 1,500 characters and fitted within the 6,000-character result; generate gets the chunk whole.
  - A call that differs only in whitespace is not caught as a repeat. Reads don't count toward the loop's search cap; the turn, per-turn call and prompt-size caps bound them.
- Doubt cycle (one, fresh context): 8 findings. Taken: the ungraded pass (blocker), the oracle reading non-gold filings (blocker), band passages hidden by a read, opening a filing when every asked period is missing, the basis. Noted: fallback passages ungraded beside a pass (as before), whitespace repeats. Not taken: read chunks trimmed first on the complex route (the trim is round-robin within each loop, so a loop's own best evidence is never crowded out by another's). Second cycle (the first found blockers; ADR 0074): 8 findings, no blocker. Taken: the oracle's reads refuse non-gold filings themselves and log what they touched; a read in a scope with no periods takes the scope's target; the tool no longer says "whole". The rest are the known limits above, except the grade reason's label drifting between checks (minor). Cross-model offered; the owner skipped it.
- Checkpoint 6b's leave-one-out read needs the agent without these three tools at the same commit; there is no switch yet (the indicative read ran the previous commit as the arm without them).
- Results: the indicative read is in `evals/results/README.md` (task 6b.12).
