# ADR 0008: Astryx (Meta) for the frontend design system

Date: 2026-11-23 · Status: accepted (owner)

## Context
The frontend is a Next.js three-column app (filings / chat / source viewer with retrieval trace).

## Decision
Use Astryx (`@astryxdesign/core` + `@astryxdesign/cli`, 0.7.x at time of writing). The `astryx` skill is installed in `.claude/skills/`. Pages start from Astryx templates and components, not hand-written CSS.

## Alternatives
- shadcn/ui + Tailwind: popular and flexible, but every screen is assembled by hand.
- Hand-written components: most control, most work.

## Consequences
- Installed with the frontend in build step 7 (was step 6 before the renumbering); the CLI is pinned to the same exact version as Core.
- Pre-1.0, so minor versions can break things: pin, and upgrade on purpose.
