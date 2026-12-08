# ADR 0074: A leaner task process: one doubt cycle, small tasks in fresh sessions, a shorter CLAUDE.md

Date: 2026-12-04 · Status: accepted (owner, 2026-12-04); decisions 1 and 2 dropped by 0078 · Amends ADR 0010 and 0062

## Context
- Task 6b.10e used about half of the owner's 5-hour usage window. Every model step re-reads the whole conversation, so the cost is about steps × conversation size: 150 steps at a median of 230k tokens (33.8M cache reads), plus 12.6M in three doubt-review subagents.
- The planning docs were a small share: about 25k tokens read, and CLAUDE.md re-read on every step under 4 % of the total. The cost came from the session's length (one compaction), the code printed whole, and three review cycles whose many minor findings were all fixed, each fix another step on a large conversation.

## Decision
1. **Tier 1 gets one doubt cycle** on the risky part only (the rule, the scoring, the migration), with cross-model offered. A second cycle only if the first found a blocker. Blockers and what a test can pin are fixed; the rest is listed as known limits.
2. **Small tasks:** about 600 changed lines of code and tests at most; a bigger task is split when planned. **Each task runs in a fresh session**, started after the previous task's commit.
3. **CLAUDE.md is shorter:** the full command list moves to `docs/COMMANDS.md` (its one home); CLAUDE.md keeps install, tests, lint and the checks.
4. **Fewer, shorter records:** an ADR only for a decision a future reader would question (mostly Tier 1); a done note is 1–2 lines, with the detail in the commit message.
5. **Read narrowly:** find code with `rg`, then read the lines needed; no whole files or docs printed.

## Alternatives
- **Delete or merge the planning docs:** they are rarely loaded, so this saves little and loses the record a portfolio reviewer reads.
- **Keep three cycles, use a cheaper reviewer model:** cuts the subagents' cost but not the fix rounds in the main session, which were the larger share.
- **Lower every task's tier:** loses the review on number and scoring logic, the checks that caught real errors (two in 6b.10e).

## Consequences
- More edge cases ship as listed limits instead of fixes; the checkpoint `/review` and the eval runs remain the backstop.
- More, smaller tasks in `tasks/todo.md` and more sessions; each starts with only CLAUDE.md, `.ade/state.md` and the task.
- Connectors this project doesn't use (Drive, the simulator, computer use) still add their tool definitions to every step; switching them off is the owner's setting, outside the repo.
