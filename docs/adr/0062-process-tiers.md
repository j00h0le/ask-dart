# ADR 0062: Process tiers: rigor scaled to what a mistake can break

Date: 2026-12-02 · Status: accepted (owner, 2026-12-02; no doubt review, by the owner's choice); amended by 0074 · Amends ADR 0010

## Context
- ADR 0010 and its amendments apply one process to every task: the doubt-driven skill on anything
  the CLAUDE.md high-stakes list names, a full docs sweep, an ADR for any meaningful choice.
- Task 6b.1 (one ADR) took three fresh-context review cycles and 34 findings. That rigor paid off:
  the first draft's keep rule would have kept a useless component about 4 times in 10. But the same
  weight on plumbing, endpoints or packaging would stretch steps 6b–9 for little gain.
- The checks that caught real problems are the ones on scores, eval rules, answer logic and data
  (ADR 0010, 2026-11-28 amendment: "the cost was in the copies, not the checks").

## Decision
1. **Three tiers, by what a mistake could break.** Every task in `tasks/todo.md` carries a `Tier:`
   line beside its `Skills:` line.
   - **Tier 1, full rigor:** anything a score or a stored fact rests on, or hard to undo. That is the
     CLAUDE.md high-stakes list (models, schema and migrations, eval and scoring design,
     answer/partial/refuse and number-check logic, agent caps, security, deletes), plus the locked
     sets and the corpus.
   - **Tier 2, light:** a normal feature or interface that tests can pin down (tools, endpoints,
     streaming, caching, most UI).
   - **Tier 3, routine:** plumbing, renames, logging, prompt wording that changes no rule, small
     fixes.
2. **What each tier runs:**

   | | Tier 1 | Tier 2 | Tier 3 |
   |---|---|---|---|
   | Doubt review (fresh-context) | required, at most 3 cycles; cross-model offered | at most 1 cycle, only where something is unclear | none |
   | ADR | as now (≤ ~60 lines) | only if a future reader would ask "why?"; ~10–20 lines | none |

   Every tier keeps the following unchanged:
   - a failing test first;
   - `scripts/check.sh task`, `CONSTRAINTS.md` and the floor guard;
   - the docs-freshness sweep (update the fact's home, grep for copies);
   - one commit per task;
   - the eval lock;
   - the owner's commands and checkpoints.
3. **Assigning tiers:**
   - `/agent-skills:plan` sets the tier.
   - When unsure, the higher tier.
   - Claude may raise a task's tier, saying why in the done note, but only the owner lowers one.
   - If a Tier 2 or 3 task turns out to touch a Tier 1 subject, that part is done at Tier 1.
4. **Asking the owner:** CLAUDE.md's "explain the options and ask" before a large or hard-to-reverse
   choice stays for every tier. On Tier 2 and 3 tasks, other choices are made and noted in the done
   note, for the checkpoint review.

## Alternatives
- **Keep one process:** safe, but the slowest path through steps 6b–9, and most of the added cost
  falls on work where the checks find little.
- **Drop doubt reviews outside eval work:** too far. Agent caps and security belong in Tier 1 too.
- **Let Claude pick the tier freely:** risks drifting down. Only the owner lowers a tier.

## Consequences
- Fewer review cycles and shorter ADRs on Tier 2 and 3 work. Tier 1 work keeps today's cost, and in
  step 6b that is most tasks, since much of the step is agent caps, answer logic and data.
- One more line per task in `tasks/todo.md`, and a tier column for the checkpoint review to check.
- The skill-reminder hook names the tier when a task starts (`scripts/skill_reminder.sh`).
