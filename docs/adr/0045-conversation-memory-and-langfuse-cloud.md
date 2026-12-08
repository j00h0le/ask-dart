# ADR 0045: Conversation memory through LangGraph's checkpointer (in memory in 6a, Postgres in a private schema in 6b); traces on Langfuse Cloud's free plan

Date: 2026-11-28 · Status: accepted (owner, 2026-11-28); amended by 0078 (memory tables by LangGraph's `setup()`, no scheduled cleanup for now) · Build step 6a, task 6a.0 · Settles SPEC §3's "conversation memory" and "observability" rows · Amends SPEC §3, §10.3 (short-term and conversation memory), §10.4

## Context
- **Memory.** Follow-ups ("그 전 해는?") need the thread's earlier turns, and ask-back pauses the graph with a LangGraph `interrupt` that must resume from the same point. Both need a LangGraph checkpointer keyed by `thread_id`. SPEC §3 left the store open: a checkpointer, or a Supabase table of our own.
- In 6a every conversation lives inside one process: the CLI answers a thread and exits, and the eval replays each follow-up's earlier turns within one run. Nothing must survive a restart until 6b's FastAPI server.
- LangGraph's Postgres saver creates its tables, and a `checkpoint_migrations` version table, when its setup step runs. That would put tables in `public` without RLS, which ADR 0016 forbids.
- **Traces.** SPEC §10.4 wants a trace per question: every node, model call, cost, latency and the run record. The owner chose Langfuse (2026-11-28). Its Cloud Hobby plan (langfuse.com/pricing, 2026-11-28): 50k units a month (each trace, observation and score is one unit), 30 days of data access, 2 users, regions US, EU or Japan; what happens past 50k on Hobby isn't stated. A question likely makes 25–40 units (a span per node and per model call, plus judge scores), so a full eval run is about 4–6k.

## Decision
1. **Memory: LangGraph's checkpointer interface everywhere.**
   - **6a:** the in-memory saver. Nodes, follow-ups and ask-back are built against the interface, and a round-trip test pushes the real graph state through the library's serializer, so state that can't be saved fails now, not in 6b.
   - **6b:** the Postgres saver, its tables in a **private schema** (not `public`, not exposed through Supabase's API) created by **our migration** (owner's OK, RLS on, no policies, pgTAP test). The migration seeds `checkpoint_migrations` so the library never re-runs its DDL, and a test compares our schema with the library's migrations for the pinned version. 6b also tests concurrency and resuming across processes, and sets the pool for Supavisor (prepared statements off).
   - **Retention:** threads are anonymous and kept 30 days, then deleted by a scheduled cleanup (6b). Saved state holds passages' source ids, not their text, so checkpoints stay small.
2. **Traces: Langfuse Cloud, Hobby plan, one project for development and evals, another for the deployed app (step 7).** Region: Japan unless the owner picks US or EU at sign-up. Either way it is a transfer of questions abroad (point 4).
3. **What a trace holds:** the question, query form, passages' source ids and text (public filings), model ids, prompt version, cost, latency, outcome. Never: API keys, request headers, IP addresses or other visitor identifiers. Keys in `.env`.
4. **Tracing is switched by an explicit `LANGFUSE_TRACING_ENABLED` flag**, forced off in the test suite's setup so tests and CI never send data even when `.env` holds keys. With the flag on and keys missing, the deployed app's startup check fails. Trace failures and dropped data never block a question or an eval run; the CLI flushes traces before it exits. Unit use is measured on the first 10-question run, and runs stay well under the 50k.
5. **Privacy before any public traffic (step 7):** a notice in Korean and English that questions go to Anthropic, OpenAI (fallback), Voyage and Langfuse, outside Korea (cross-border transfer under PIPA), how long threads and traces are kept, and not to type personal information. Step 7's security pass decides whether free text is masked before tracing.

## Alternatives
- **A Supabase table of our own for threads.** Full control of the schema, but `interrupt` and resume would be ours to write.
- **The Postgres saver already in 6a.** Nothing in 6a needs persistence; the serializer test catches the main surprise early, and 6b runs the rest.
- **Self-hosted Langfuse.** No unit limit and data stays local, but it needs Docker services (Postgres, ClickHouse, Redis) beside the Supabase stack and a host in step 7. Revisit if the free plan runs out.
- **Only our own JSON logs.** No viewer or per-node timing; SPEC §10.4 asks for Langfuse.

## Consequences
- New dependencies with the owner's OK: `langgraph` and `langfuse` (main). The Postgres saver package waits for 6b.
- 6a's eval doesn't depend on Langfuse: scores, cost and latency go to `evals/results/` either way; traces are for reading single questions.
- Hobby's 30-day data access means old traces fade; scores never depend on them.
