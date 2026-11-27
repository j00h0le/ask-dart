# ADR 0011: SPEC.md in the agent-skills format, architecture unchanged

Date: 2026-11-23 · Status: accepted (owner)

## Context
`SPEC.md` was written during research as a design document: goals, data source, architecture, evaluation, build order. `/agent-skills:plan` and `/build` (agent-skills) expect a spec that also states objective, commands, project structure, code style, testing strategy, boundaries and testable success criteria.

## Decision
Restructure `SPEC.md` into two parts:
- **Sections 1–8, the working contract:** objective with user stories, success criteria, tech stack (with build-step status), commands (current and planned), project structure, code style, testing strategy, boundaries (always / ask first / never).
- **Sections 9–14, the design:** data source, architecture, front end, evaluation, build order and deliverables, carried over without changes in substance.
- Open questions get their own section (15).

Numeric quality targets are deliberately left out until the step 3 baseline exists.

## Alternatives
- Keep the old spec and add a separate contract file: two places to keep in sync.
- Rewrite the architecture at the same time: out of scope; nothing in step 1 called for it.

## Consequences
- `/agent-skills:plan` can turn sections 2, 4, 7 and 8 directly into task acceptance checks.
- Boundaries repeat some rules from `CLAUDE.md`; where they differ, `CLAUDE.md` wins.
