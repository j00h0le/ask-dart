# ADR 0010: Development workflow: the ADE playbook, adapted for an ongoing personal project

Date: 2026-11-23 · Status: accepted (owner)

## Context
The hyundai project (a 4-day competition build) used ADE + addyosmani/agent-skills: a session state file, spec → plan → task list, checkpoints with owner review, a written quality bar enforced by hooks and CI, and ADRs. It worked, but it had drawbacks:
- The state file grew to 333 lines of appended handoffs, all loaded every session.
- Each finished task was ticked in three files, and 21 commits were bookkeeping only.
- The task list reached 480 lines.
- The quality bar treated any edited test assertion as weakening, which produced 11 long exception entries for routine wording changes.
- There were many overlapping documents, plus a deliverables track and an export script that ongoing work doesn't need.

## Decision
- **Kept:**
  - `.ade/state.md` read at session start;
  - SPEC → `tasks/plan.md` → `tasks/todo.md`;
  - checkpoints with `/review` and the owner's review;
  - `CONSTRAINTS.md` checked per edit, per task and in CI;
  - ADRs;
  - owner-run `/constraints`, `/review`, `/code-simplify`, `/ship`.
- **Changed:**
  - `state.md` holds current status only (≤40 lines) and is replaced, not added to.
  - `tasks/todo.md` is the single place things get ticked; `plan.md` lists phases.
  - Done notes are 1–3 lines plus a commit reference.
  - A test assertion replaced in the same commit by an equal or stricter one is allowed, noted in the commit message; Exceptions are for real loosening only.
- **Added:**
  - checkpoints after build steps 3, 4, 5, 6 and 8 include the eval run;
  - the eval test set is locked: edits need the owner's OK;
  - basic CI right after `/constraints`, with the eval gate added in step 7.
- **Dropped:** the deliverables track, deadlines and the export script.
- **Tooling:**
  - addyosmani/agent-skills comes from the pinned ADE plugin `agent-skills@ade` (`.claude/settings.json`), which also brings `/spec`, `/agent-skills:plan`, `/build`, `/review`, `/ship` and the reviewer agents;
  - all other skills are project copies in `.claude/skills/`, pinned in `skills-lock.json`: `supabase`, `supabase-postgres-best-practices`, `astryx`, `langchain-build-agent`, `accessibility-engineering`;
  - the Supabase skills are copies, not ADE's `supabase@ade` / `postgres-best-practices@ade` plugins. Each plugin is a full copy of the Supabase repo, so together they duplicated both skills and each added a docs-only Supabase connector beside the owner's signed-in claude.ai Supabase connector. No setting disables only a plugin's connector. The copies are pinned to the same commit (`c9be0e9`).
- **Decisions:** one ADR per decision in `docs/adr/`; `docs/DECISIONS.md` is the readable index.
- **Process is public:** the planning files stay in the public repo, so it shows how the project was built; personal details never go in the repo.

## Consequences
- Less to read at session start, and fewer bookkeeping commits.
- The plugin's agent-skills (0.6.15) is a little older than the upstream repo, so upgrades are deliberate.
- Build steps run on their own branch and merge to `main` at the checkpoint.

## Amendment (2026-11-25): skills wired in by a hook; `/test` from step 7; docs swept every task
An audit against skills.addy.ie found three gaps. Claude Code picks skills from their descriptions only, and the plugin's session-start router is off on Claude Code on purpose, so CLAUDE.md's "Skill moments" relied on Claude remembering them (the step 4 plan was first written without the planning skill). The site's Verify phase (`/test`) was missing from the workflow. And the owner had to ask for stale docs to be fixed at the end of most sessions.
- **Hook:** `scripts/skill_reminder.sh` runs on every message (`UserPromptSubmit`) and, when a message starts with `/build`, `/agent-skills:plan` or `continue`, reminds Claude which skills to load and what ends a task. Since 2026-11-27 (owner) it also blocks a bare `/plan`: that name is Claude Code's built-in plan mode, no setting turns a built-in command off, and planning here is `/agent-skills:plan`.
- **`/test`** joins each checkpoint from build step 7, before `/review`, once there is a UI to check in a browser. Its test-first part is already covered by the `/build` pair.
- **Docs-freshness sweep** is a standing rule at the end of every task, every checkpoint and every session that changed files (CLAUDE.md).
- **Doubt-driven development** (`agent-skills:doubt-driven-development`) for high-stakes or hard-to-undo decisions: a fresh-context reviewer tries to disprove them before they stand. It was never used before; the only automatic route to it was `/build auto`, which this project doesn't use.
- **Kept:** one commit per task, not the skills' ~100-line commits (the owner's call).
