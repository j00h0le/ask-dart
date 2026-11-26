# Decisions

Every meaningful technology or design choice in Ask DART, one line each. The full record (context, alternatives, consequences) is in the linked ADR. New decisions get a new ADR in `docs/adr/` and a line here; a changed decision gets a new ADR that supersedes the old one.

| ADR | Decision | Date | Status |
|-----|----------|------|--------|
| [0001](adr/0001-uv-for-python-tooling.md) | uv manages Python, the environment and dependencies | 2026-11-23 | accepted |
| [0002](adr/0002-python-3-13.md) | Python 3.13 | 2026-11-23 | accepted |
| [0003](adr/0003-repo-layout.md) | One Python project at the root, `backend/` as the package | 2026-11-23 | accepted |
| [0004](adr/0004-step1-http-env-xml-libraries.md) | httpx, python-dotenv and lxml for the DART client | 2026-11-23 | accepted |
| [0005](adr/0005-dart-ingestion-rules.md) | How we read DART filings (stock-code lookup, annual filter, main document, caching) | 2026-11-23 | accepted |
| [0006](adr/0006-merged-table-cells-on-a-grid.md) | Merged table cells laid out on a grid, text repeated | 2026-11-23 | accepted; amended by 0026 |
| [0007](adr/0007-citation-format.md) | Cite section path + page marker ("page in DART XML") | 2026-11-23 | accepted; amended by 0021, 0025 |
| [0008](adr/0008-astryx-frontend.md) | Astryx (Meta) for the frontend design system | 2026-11-23 | accepted |
| [0009](adr/0009-langchain-skill-and-explicit-graph.md) | `langchain-build-agent` skill; v2 stays an explicit LangGraph graph | 2026-11-23 | superseded by 0014 |
| [0010](adr/0010-development-workflow.md) | Development workflow: ADE playbook adapted for an ongoing personal project (amended: skill-reminder hook, `/test` from step 7, docs sweep every task, doubt-driven review for high-stakes decisions) | 2026-11-23 | accepted |
| [0011](adr/0011-spec-in-agent-skills-format.md) | SPEC.md restructured into the agent-skills format; architecture unchanged | 2026-11-23 | accepted |
| [0012](adr/0012-corpus-scope.md) | Corpus: 10 large KOSPI companies, FY2023–FY2025 사업보고서 | 2026-11-23 | accepted; amended by 0013, 0018 |
| [0013](adr/0013-quarterly-and-half-year-reports.md) | Add current-year quarterly and half-year reports; period metadata on every chunk (amends 0005, 0012) | 2026-11-23 | accepted; amended by 0019; checkpoint 2 notes |
| [0014](adr/0014-one-agentic-system.md) | One agentic system (query understanding, router, bounded research loop, three outcomes) instead of v1 + v2 | 2026-11-23 | accepted; amended by 0035 |
| [0015](adr/0015-evaluation-design.md) | Evaluation on a frozen corpus snapshot, ~100 weighted questions, ablations | 2026-11-23 | accepted; amended by 0020, 0024 |
| [0016](adr/0016-filings-and-chunks-schema.md) | `filings` and `chunks` tables; RLS on, server-only access (no public grants) | 2026-11-23 | accepted |
| [0017](adr/0017-chunking-rules.md) | Chunking rules: sections and tables as boundaries, character limits, unit captions and titles on tables, contextual header | 2026-11-23 | accepted; amended by 0026, 0032 |
| [0018](adr/0018-corpus-thirty-companies.md) | Corpus widened to 30 companies: the 10 large + 20 mid-caps (amends 0012) | 2026-11-23 | accepted |
| [0019](adr/0019-event-filings.md) | Add 주요사항보고서 (major-event reports, type B) to the corpus (amends 0005, 0013) | 2026-11-23 | accepted; task 2.9 and checkpoint 2 notes |
| [0020](adr/0020-test-set-writing-rules.md) | Test questions written blind to the system; ~20-question held-out set; event / cross-document type (amends 0015) | 2026-11-23 | accepted; amended by 0024 |
| [0021](adr/0021-citation-link-to-dart.md) | Every citation links to the filing in DART's viewer (amends 0007) | 2026-11-23 | accepted; amended by 0025 |
| [0022](adr/0022-direct-postgres-connection.md) | Python reaches the database through a direct Postgres connection (psycopg 3), one transaction per filing | 2026-11-24 | accepted |
| [0023](adr/0023-financials-table.md) | Structured financials table: amount columns that each mean one thing (three-month, year-to-date, balance), linked to the filing | 2026-11-24 | accepted; checkpoint 2 notes |
| [0024](adr/0024-test-set-sources-and-reading-results.md) | Test-set sources carry a verbatim quote (recall by containment); layers compared on the same questions; a fresh drafter picks and writes the held-out set, the owner checks it (amends 0015, 0020; amended 2026-11-25) | 2026-11-24 | accepted |
| [0025](adr/0025-page-in-citations-only-where-reliable.md) | Citations show a page only for filings whose page breaks are per page (amends 0007, 0021) | 2026-11-24 | accepted |
| [0026](adr/0026-splitting-oversized-table-rows.md) | Oversized rows split inside long cells, wide tables by column groups; every `<THEAD>` row repeated; long merged cells written once; in-table units; `table_no`/`row_no` on chunks (amends 0006, 0017) | 2026-11-25 | accepted |
| [0027](adr/0027-korean-keyword-search-bm25-in-postgres.md) | Korean keyword search: Kiwi morphemes stored in Postgres (tsvector + GIN), BM25 scored in SQL with the metadata filters | 2026-11-25 | accepted |
| [0028](adr/0028-embedding-model-recorded-per-vector.md) | Every vector records the model that made it; the active embedding model is a setting, so a model change runs side by side | 2026-11-25 | accepted |
| [0029](adr/0029-model-call-timeouts-retries-fallback.md) | Model calls have timeouts, limited retries and a fallback model per role; fallback use is traced and counted | 2026-11-25 | accepted |
| [0030](adr/0030-eval-snapshot-kept-by-protecting-and-filtering.md) | The eval snapshot stays queryable: ingest never prunes its filings, eval searches are limited to them; a quote counts only in its own filing; each layer also reported with period filters (amended 2026-11-25) | 2026-11-25 | accepted |
| [0031](adr/0031-test-set-format-alternatives-and-answer-fields.md) | Test-set sources may list alternatives (same fact elsewhere); questions carry expected figures, missing parts, clarify options, tags and title overlap (amends 0024, 0030) | 2026-11-25 | accepted |
| [0032](adr/0032-caption-only-tables-join-their-table.md) | One-row caption tables (titles, notes) join the table beside them; viewer links dropped (amends 0017) | 2026-11-25 | accepted; amended in task 3.8 (table intros) |
| [0033](adr/0033-numeric-targets.md) | Numeric targets: search targets for steps 4–5 on the period-filtered rows (keep a layer only if paired recall@10 improves; R@20 ≥ 0.60 / R@50 ≥ 0.75 after vector + RRF; R@10 ≥ 0.60 after the reranker); answer targets drafted for step 6 | 2026-11-25 | accepted; amended by 0034 |
| [0034](adr/0034-eval-per-sub-question-and-restated-targets.md) | Retrieval scored per sub-question (row `ps` carries the targets), recall@50 reported, reranker reads the top 50, S2/S3 restated (R@50 ≥ 0.80; reranked R@10 ≥ 0.65 and ≥ 0.80 × hybrid R@50), S4/A7 descriptive, a refusal/clarify probe set, quote guard (amends 0033) | 2026-11-25 | accepted |
| [0035](adr/0035-agent-built-in-two-steps-and-leaner-graph.md) | Agent built in two steps: 6a plain pipeline (baseline) then 6b agent, which must beat it (A10); understand absorbs contextualise and writes report-term queries; rule-first evidence check; section tools; figure-to-chunk number citations; table-embedding and filtered-scan options measured in step 4 (amends 0014) | 2026-11-25 | accepted |
| [0036](adr/0036-embedding-model-bge-m3.md) | BGE-M3 (dense, 1,024 dims, local, revision pinned) is the embedding model: hybrid R@10 0.59 vs keyword 0.39 on 20 questions, KURE-v1 tested and slightly worse, Solar dropped; picks the model only (table-text variant open), kept conditional on the full-set run (task 4.6) | 2026-11-26 | accepted |
| [0037](adr/0037-xbrl-notes-facts-go.md) | XBRL notes facts: staged go. Facts explain 73–96% of numeric note cells and 86% of non-zero notes facts are citable to one note-table chunk (value at the table's unit, period check, labels; small values need label agreement); a `get_facts` prototype and the notes diagnostic set come first at step 6a, the `xbrl_facts` table only if they show a gain; facts with no clear chunk cited by the notes section + filing link, marked as DART data; search stays for untagged tables, prose and statement-only filings | 2026-11-26 | accepted |
| [0038](adr/0038-fusion-equal-rrf-judged-on-the-pool.md) | Hybrid fusion stays equal-weight RRF (k = 60), judged on the reranker's pool (R@50, then R@20), not its own top 10: on 27 questions no tuned merge beat it at R@50 under leave-one-out; one weighted alternative (k = 40, vector × 2) and vector alone tested once at task 4.6 on 54 unseen questions by a rule fixed in advance (amends SPEC §10.2) | 2026-11-26 | accepted |
