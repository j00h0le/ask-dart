# ADR 0024: Test-set sources carry a verbatim quote; results read as paired comparisons; held-out set kept apart (drafting amended below)

Date: 2026-11-24 · Status: accepted (owner) · Amends ADR 0015 and ADR 0020 · Amended 2026-11-25 (held-out drafting, below) · Amended by ADR 0040 (paired gates read on the Korean questions, English reported beside)

## Context
A design review before step 3 found three weak spots in how the test set and its scores were planned.

1. **Sources were planned as "filing + section + page"** (ADR 0020, task 3.3), and search is scored by passage recall@k: did the expected passage reach the top k. Three things make that location too loose to score against:
   - Page breaks are one per printed page in only about 30 of the 180 regular filings. SK하이닉스's FY2025 report has 19 "pages", so one page can hold dozens of chunks.
   - A section can hold hundreds of chunks (II. 사업의 내용).
   - The match also depends on the chunking, which changes in task 3.0 and possibly later ("search small, read big").

   A hit on the wrong table in the right section would count as found.
2. **Per-type counts are small.** About 110 questions over ten types gives 8–20 per type (8 for events). With 8 questions, one more hit moves recall by 12 points, so per-type gains between layers can be noise.
3. **"Blind to the system" has a weak link.** If the agent that built the parser, chunker and search drafts the questions, it knows the system's blind spots and may steer around them without meaning to.

## Decision
- **Every expected source records a short verbatim quote** from the filing, next to the filing, section and page: a sentence, or a figure with its row label (e.g. `매출액 | 3,336,059`). A retrieved chunk counts as a hit when its text contains the quote, after whitespace is normalised. Quotes are copied from the filing (DART's viewer or the parsed report), never from search results, and the owner checks them with the answers.
- **Layer and ablation comparisons are paired:** each question is scored under both settings, and the difference is tested on the same questions (e.g. a paired bootstrap or sign test), on the whole development set. Headline claims use those paired results. Per-type numbers are reported with their counts as description, not as proof of a gain. These reading rules go into `evals/README.md` before the first scores exist, so the comparison can't be chosen after seeing the numbers.
- **The owner writes the ~20 held-out questions** and picks or approves the question templates per type before any development questions are drafted. The agent may draft development questions from those templates under ADR 0020's rules. The owner checks every answer, source and quote (unchanged).

## Alternatives
- **Location only (filing + section + page):** cheaper to write, but too loose to score against, and it shifts with every chunking change.
- **Gold chunk ids:** exact today, broken by any re-chunking (task 3.0 included).
- **Larger per-type counts:** the honest fix for power, but each question costs the owner's checking time. Paired comparisons get much of the benefit for free.
- **The agent writes everything, the owner only checks:** least owner time, weakest claim to blindness.

## Consequences
- Task 3.3's test-set format and scorer change: quote containment, paired comparison output. Task 3.4 adds the owner's held-out questions and template sign-off.
- Recall stays comparable when the chunking changes, because the gold is text, not a location or an id.
- Writing a quote per source adds a few minutes per question to the owner's checking block.

## Amendment (2026-11-25, owner)
A fresh drafter both chooses the held-out slots (type fixed by the mix; company and topic or template its own pick, steered toward under-used companies and unused templates) and writes the questions. It is a new agent given only `evals/README.md`, `evals/templates.md`, the format, the slot sheet and the list of type × company pairs the development set uses: never the search code, the development questions or the build conversation. The owner checks every held-out answer, source and quote as before. Reason: the owner asked for it to save their time. The agent that built the system still neither picks nor writes a held-out question, so the set stays blind to the system. What is given up: the owner's own judgement in choosing the slots.
