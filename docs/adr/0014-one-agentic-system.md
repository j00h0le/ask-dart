# ADR 0014: One agentic system instead of v1 Fast + v2 Agent

Date: 2026-11-23 · Status: superseded by ADR 0078 (two pipelines, v1 and v2) · Supersedes ADR 0009 (its v2 decision; the skill choice stands) · Amended by ADR 0035 (built in two steps, leaner graph)

## Context
The spec planned two modes: a linear v1 "Fast" pipeline and a v2 LangGraph agent, compared head to head behind a Fast/Agent toggle. The owner wants one production-grade agentic product that demos well. Research on current practice (Adaptive RAG, Corrective RAG, Self-RAG, plan-and-execute; finance agents) shows production systems are one pipeline whose router decides how much work a question gets, not two apps. Review also found the v1/v2 comparison wasn't controlled: only v2 had the numbers tool. And no step turned a question into the company/period filters that search depends on.

## Decision
- **One system:** a fixed shell (contextualise → understand → route → … → generate → verify) around a bounded research loop in which the model chooses tools (`search_filings`, `get_financials`, `list_filings`).
- **Query understanding is its own step:** the LLM fills a typed form; code resolves companies (alias list from `corpCode.xml` + nicknames), periods (against the corpus "as of" date) and statement basis (consolidated by default). Ambiguous → ask back; outside the corpus → refuse.
- **Three outcomes:** answer, partial (states what's missing), refuse, decided by claim-level verification.
- **Sub-questions run in parallel:** one research loop per sub-question via LangGraph `Send`, so comparisons cost about the time of one lookup.
- **Ask back with a LangGraph `interrupt`:** the graph pauses with options and resumes from the same point with the user's reply.
- **A dedicated best-effort step** runs when a loop hits its caps: it writes up only what was found and names what's missing.
- **The eval judge is a different model** from the answer model (ADR 0015).
- **Built as an explicit LangGraph `StateGraph`**; the research loop is a node with step, retry (≤2 per sub-question), time and cost caps enforced in the graph. No Deep Agents or `create_agent`: we want every step inspectable, testable and ablatable.
- **The Fast/Agent toggle is replaced** by live step streaming; simple questions stay fast through the router.
- **Answers follow the question's language** (Korean or English).

The parallel loops, the `interrupt` ask-back, the best-effort step and the separate judge model are borrowed from GiovanniPasq/agentic-rag-for-dummies (MIT, reviewed 2026-11-23). Its retrieval code is not: it uses LangChain vector-store abstractions.

## Alternatives
- Keep v1 + v2: a clean A/B story, but it doesn't match production systems, and the comparison wasn't controlled.
- Deep Agents (the `langchain-build-agent` default): less code, but the path varies per run and is harder to ablate and cap.
- A pure tool-calling loop with no fixed steps: flexible, but query understanding and verification become optional for the model.

## Consequences
- Build order: steps 2–5 unchanged; step 6 is the agent, step 7 UI + deployment, step 8 the eval gate, step 9 ablations and write-up.
- Evaluation proves each component by switching it off (ADR 0015), instead of v1 vs. v2.
- Every chunk carries period, statement basis and unit metadata; the numbers tool returns the report location of each figure so it can be cited.
