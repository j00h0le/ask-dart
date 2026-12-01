# Decisions

Every meaningful technology or design choice in Ask DART, one sentence each, no numbers (results live in `evals/results/README.md`). The full record (context, alternatives, consequences) is in the linked ADR. New decisions get a new ADR in `docs/adr/` and a line here; a changed decision gets a new ADR that supersedes the old one.

| ADR | Decision | Date | Status |
|-----|----------|------|--------|
| [0001](adr/0001-uv-for-python-tooling.md) | uv manages Python, the environment and dependencies | 2026-11-23 | accepted |
| [0002](adr/0002-python-3-13.md) | Python 3.13 | 2026-11-23 | accepted |
| [0003](adr/0003-repo-layout.md) | One Python project at the root, `backend/` as the package | 2026-11-23 | accepted |
| [0004](adr/0004-step1-http-env-xml-libraries.md) | httpx, python-dotenv and lxml for the DART client | 2026-11-23 | accepted |
| [0005](adr/0005-dart-ingestion-rules.md) | How we read DART filings (stock-code lookup, annual filter, main document, caching) | 2026-11-23 | accepted |
| [0006](adr/0006-merged-table-cells-on-a-grid.md) | Merged table cells laid out on a grid, text repeated | 2026-11-23 | accepted; amended by 0026 |
| [0007](adr/0007-citation-format.md) | Cite section path + page marker ("page in DART XML") | 2026-11-23 | accepted; amended by 0021, 0025, 0052 |
| [0008](adr/0008-astryx-frontend.md) | Astryx (Meta) for the frontend design system | 2026-11-23 | accepted |
| [0009](adr/0009-langchain-skill-and-explicit-graph.md) | `langchain-build-agent` skill; v2 stays an explicit LangGraph graph | 2026-11-23 | superseded by 0014 |
| [0010](adr/0010-development-workflow.md) | Development workflow: the ADE playbook adapted for an ongoing personal project; amended for the skill-reminder hook, `/test` from step 7, doubt reviews, and one home per fact | 2026-11-23 | accepted |
| [0011](adr/0011-spec-in-agent-skills-format.md) | SPEC.md restructured into the agent-skills format; architecture unchanged | 2026-11-23 | accepted |
| [0012](adr/0012-corpus-scope.md) | Corpus: 10 large KOSPI companies, FY2023–FY2025 사업보고서 | 2026-11-23 | accepted; amended by 0013, 0018 |
| [0013](adr/0013-quarterly-and-half-year-reports.md) | Add current-year quarterly and half-year reports; period metadata on every chunk (amends 0005, 0012) | 2026-11-23 | accepted; amended by 0019; checkpoint 2 notes |
| [0014](adr/0014-one-agentic-system.md) | One agentic system (query understanding, router, bounded research loop, three outcomes) instead of v1 + v2 | 2026-11-23 | accepted; amended by 0035 |
| [0015](adr/0015-evaluation-design.md) | Evaluation on a frozen corpus snapshot, 123 weighted questions (103 development + 20 held-out), ablations | 2026-11-23 | accepted; amended by 0020, 0024 |
| [0016](adr/0016-filings-and-chunks-schema.md) | `filings` and `chunks` tables; RLS on, server-only access (no public grants) | 2026-11-23 | accepted |
| [0017](adr/0017-chunking-rules.md) | Chunking rules: sections and tables as boundaries, character limits, unit captions and titles on tables, contextual header | 2026-11-23 | accepted; amended by 0026, 0032 |
| [0018](adr/0018-corpus-thirty-companies.md) | Corpus widened to 30 companies: the 10 large + 20 mid-caps (amends 0012) | 2026-11-23 | accepted |
| [0019](adr/0019-event-filings.md) | Add 주요사항보고서 (major-event reports, type B) to the corpus (amends 0005, 0013) | 2026-11-23 | accepted; task 2.9 and checkpoint 2 notes |
| [0020](adr/0020-test-set-writing-rules.md) | Test questions written blind to the system; 20-question held-out set; event / cross-document type (amends 0015) | 2026-11-23 | accepted; amended by 0024 |
| [0021](adr/0021-citation-link-to-dart.md) | Every citation links to the filing in DART's viewer (amends 0007) | 2026-11-23 | accepted; amended by 0025 |
| [0022](adr/0022-direct-postgres-connection.md) | Python reaches the database through a direct Postgres connection (psycopg 3), one transaction per filing | 2026-11-24 | accepted |
| [0023](adr/0023-financials-table.md) | Structured financials table: amount columns that each mean one thing (three-month, year-to-date, balance), linked to the filing | 2026-11-24 | accepted; checkpoint 2 notes |
| [0024](adr/0024-test-set-sources-and-reading-results.md) | Test-set sources carry a verbatim quote (recall by containment); layers compared as paired runs on the same questions; a fresh drafter writes the held-out set, the owner checks it (amends 0015, 0020) | 2026-11-24 | accepted; amended by 0040 |
| [0025](adr/0025-page-in-citations-only-where-reliable.md) | Citations show a page only for filings whose page breaks are per page (amends 0007, 0021) | 2026-11-24 | superseded by 0052 |
| [0026](adr/0026-splitting-oversized-table-rows.md) | Oversized table rows split inside long cells and wide tables by column groups, header rows repeated, units read from inside tables (amends 0006, 0017) | 2026-11-25 | accepted |
| [0027](adr/0027-korean-keyword-search-bm25-in-postgres.md) | Korean keyword search: Kiwi morphemes stored in Postgres (tsvector + GIN), BM25 scored in SQL with the metadata filters | 2026-11-25 | accepted |
| [0028](adr/0028-embedding-model-recorded-per-vector.md) | Every vector records the model that made it; the active embedding model is a setting, so a model change runs side by side | 2026-11-25 | accepted |
| [0029](adr/0029-model-call-timeouts-retries-fallback.md) | Model calls have timeouts, limited retries and a fallback model per role; fallback use is traced and counted | 2026-11-25 | accepted; amended by 0046 |
| [0030](adr/0030-eval-snapshot-kept-by-protecting-and-filtering.md) | The eval snapshot stays queryable: ingest never prunes its filings, eval searches are limited to them, and each layer is also scored with period filters | 2026-11-25 | accepted |
| [0031](adr/0031-test-set-format-alternatives-and-answer-fields.md) | Test-set sources may list alternatives; questions carry expected figures, missing parts, clarify options and tags (amends 0024, 0030) | 2026-11-25 | accepted; amended by 0047 |
| [0032](adr/0032-caption-only-tables-join-their-table.md) | One-row caption tables (titles, notes) join the table beside them; viewer links dropped (amends 0017) | 2026-11-25 | accepted; amended in task 3.8 (table intros) |
| [0033](adr/0033-numeric-targets.md) | First numeric targets for search and answers (search targets restated by 0034) | 2026-11-25 | accepted; amended by 0034 |
| [0034](adr/0034-eval-per-sub-question-and-restated-targets.md) | Retrieval scored per sub-question with period filters (row `ps` carries the targets); the reranker reads the top 50; targets restated; a refusal/clarify probe set (amends 0033) | 2026-11-25 | accepted; amended by 0040, 0041 |
| [0035](adr/0035-agent-built-in-two-steps-and-leaner-graph.md) | The agent is built in two steps, a plain pipeline (6a) and then the agent (6b), which must beat it; leaner graph with rule-first evidence checks and figure-to-chunk number citations (amends 0014) | 2026-11-25 | accepted; extended by 0037, 0039, 0040, 0041; amended by 0042 |
| [0036](adr/0036-embedding-model-bge-m3.md) | BGE-M3 (dense, local, revision pinned) is the embedding model; KURE-v1 tested and slightly worse, Solar dropped | 2026-11-26 | accepted |
| [0037](adr/0037-xbrl-notes-facts-go.md) | XBRL notes facts, staged: a `get_facts` prototype and a notes diagnostic set at step 6a, the `xbrl_facts` table only if they show a gain | 2026-11-26 | accepted |
| [0038](adr/0038-fusion-equal-rrf-judged-on-the-pool.md) | Hybrid fusion is RRF with k = 40 and the vector list weighted × 2, adopted over equal RRF by a test fixed in advance, and judged on the reranker's candidate pool | 2026-11-26 | accepted |
| [0039](adr/0039-filtered-vector-scan-hnsw-planner-chooses.md) | Filtered vector search uses the HNSW query by default, the planner picks the plan, and an exact scan is the fallback when too few rows come back | 2026-11-26 | accepted |
| [0040](adr/0040-table-embedding-text-stays-full.md) | Table chunks keep their full text for embedding; the labels-only and no-notes variants are rejected; paired gates are read on the Korean questions | 2026-11-27 | accepted |
| [0041](adr/0041-reranker-one-model-keep-rule.md) | Reranker: BGE-reranker-v2-m3 alone over the top 50, kept only if it improves top-5 recall on the rewrite + question pool by a rule fixed before any run (amends 0034) | 2026-11-28 | accepted; model superseded by 0043 |
| [0042](adr/0042-agent-tools-calculate-table-ask-cite.md) | Agent tools gain `calculate` for every derived figure, `get_table` for whole tables, ask-back from the research loop, and citations rendered in code from source ids (amends 0035) | 2026-11-28 | accepted |
| [0043](adr/0043-reranker-voyage-api-with-instruction.md) | Reranker: Voyage rerank-3 over the API with a fixed instruction, replacing local BGE-reranker-v2-m3; chosen over Cohere on price, data retention and limits after a quality tie, with a hybrid-order fallback on any failed call | 2026-11-28 | accepted; amended by 0048 |
| [0044](adr/0044-models-per-role-and-spend-caps.md) | Claude Haiku 5.5 answers, Claude Sonnet 5.5 judges with no fallback, OpenAI gpt-5-mini backs up the pipeline; spend capped per question, per run and at $30 a month split across providers | 2026-11-28 | accepted; amended by 0046 |
| [0045](adr/0045-conversation-memory-and-langfuse-cloud.md) | Conversation memory through LangGraph's checkpointer (in memory in 6a, Postgres in a private schema in 6b); traces on Langfuse Cloud's free plan | 2026-11-28 | accepted |
| [0046](adr/0046-model-call-retries-counted-in-code.md) | The model-call layer turns the SDKs' retries off and makes its own three tries, each limited to the time left in the role's deadline (amends 0029, 0044) | 2026-11-29 | accepted |
| [0047](adr/0047-probe-and-notes-sets-format.md) | Probe and notes sets use the test set format in their own locked files, with a tuning/judging split on probes and expected not-covered, ambiguous and missing periods in the resolver's terms (amends 0031) | 2026-11-30 | accepted |
| [0048](adr/0048-reranker-one-retry-inside-the-deadline.md) | The reranker retries a 429 or 5xx once after a short jittered wait, only inside its 2 s deadline; no retry on a timeout (amends 0043) | 2026-11-30 | accepted |
| [0049](adr/0049-figure-map-cites-the-statement-cell.md) | A statement figure is cited by the statement table cell that prints it, matched on exact normalised label, value at the table's unit and current-period column, else the statement section marked as DART data (settles 0035, 0037 item 9) | 2026-11-30 | accepted |
| [0050](adr/0050-calculate-refuses-unlike-and-sign-changing-inputs.md) | `calculate` takes figures with their kind and basis, compares only like with like, and refuses a percentage across a sign change or over a non-positive denominator (details 0042) | 2026-11-30 | accepted |
| [0051](adr/0051-verify-claims-and-numbers-before-the-outcome.md) | Verify checks each claim's citations with one model call and its numbers in code (value within display rounding, unit, period and sign per amount), then picks answer, partial or refuse (details 0042) | 2026-12-01 | accepted; amended by 0053 |
| [0052](adr/0052-no-page-in-citations.md) | Citations carry the section path and the DART link, never a page; no per-filing page flag (amends 0007, 0025) | 2026-12-01 | accepted |
| [0053](adr/0053-verify-reads-period-and-direction-inside-the-clause.md) | Verify reads an amount's period and, for a change, its direction word inside the amount's clause, on the side its language puts them first, against the change's direction from its periods (amends 0051) | 2026-12-01 | accepted |
| [0054](adr/0054-judge-check-agent-scorer-with-control-claims.md) | The AI judge is checked against a blind agent scorer on 12-answer batches with swapped-source and extra-source control claims, under a use rule fixed before scoring; the human check stays at step 9 | 2026-12-01 | accepted |
