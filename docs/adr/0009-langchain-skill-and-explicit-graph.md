# ADR 0009: `langchain-build-agent` skill; v2 stays an explicit LangGraph graph

Date: 2026-11-23 · Status: superseded by ADR 0014 (v2 design); the skill choice stands

## Context
The four LangChain skills the spec listed (`langgraph-fundamentals`, `langgraph-persistence`, `langchain-dependencies`, `ecosystem-primer`) were retired upstream into pointers to `langchain-build-agent`. That skill recommends Deep Agents (the model chooses its own next steps) as the default for new agents.

## Decision
Install `langchain-build-agent` and remove the retired four. v2 is an explicit LangGraph `StateGraph` (router → decompose → tools → grade → retry ≤2 → generate → citation check) with caps enforced in code. No Deep Agents or `create_agent` for v2.

## Alternatives
- Follow the skill's default and build v2 on Deep Agents: less code, but the agent's path varies run to run.

## Consequences
- The v1-vs-v2 comparison stays a controlled experiment: fixed, inspectable steps, so score differences come from the designed loop.
- The skill defers to explicit project requirements; CLAUDE.md states this one.
