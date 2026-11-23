# Decisions

Every meaningful technology or design choice in Ask DART, one line each. The full record (context, alternatives, consequences) is in the linked ADR. New decisions get a new ADR in `docs/adr/` and a line here; a changed decision gets a new ADR that supersedes the old one.

| ADR | Decision | Date | Status |
|-----|----------|------|--------|
| [0001](adr/0001-uv-for-python-tooling.md) | uv manages Python, the environment and dependencies | 2026-11-23 | accepted |
| [0002](adr/0002-python-3-13.md) | Python 3.13 | 2026-11-23 | accepted |
| [0003](adr/0003-repo-layout.md) | One Python project at the root, `backend/` as the package | 2026-11-23 | accepted |
| [0004](adr/0004-step1-http-env-xml-libraries.md) | httpx, python-dotenv and lxml for the DART client | 2026-11-23 | accepted |
| [0005](adr/0005-dart-ingestion-rules.md) | How we read DART filings (stock-code lookup, annual filter, main document, caching) | 2026-11-23 | accepted |
| [0006](adr/0006-merged-table-cells-on-a-grid.md) | Merged table cells laid out on a grid, text repeated | 2026-11-23 | accepted |
| [0007](adr/0007-citation-format.md) | Cite section path + page marker ("page in DART XML") | 2026-11-23 | accepted |
| [0008](adr/0008-astryx-frontend.md) | Astryx (Meta) for the frontend design system | 2026-11-23 | accepted |
| [0009](adr/0009-langchain-skill-and-explicit-graph.md) | `langchain-build-agent` skill; v2 stays an explicit LangGraph graph | 2026-11-23 | superseded by 0014 |
| [0010](adr/0010-development-workflow.md) | Development workflow: ADE playbook adapted for an ongoing personal project | 2026-11-23 | accepted |
| [0011](adr/0011-spec-in-agent-skills-format.md) | SPEC.md restructured into the agent-skills format; architecture unchanged | 2026-11-23 | accepted |
| [0012](adr/0012-corpus-scope.md) | Corpus: 10 large KOSPI companies, FY2023–FY2025 사업보고서 | 2026-11-23 | accepted |
| [0013](adr/0013-quarterly-and-half-year-reports.md) | Add current-year quarterly and half-year reports; period metadata on every chunk (amends 0005, 0012) | 2026-11-23 | accepted |
| [0014](adr/0014-one-agentic-system.md) | One agentic system (query understanding, router, bounded research loop, three outcomes) instead of v1 + v2 | 2026-11-23 | accepted |
| [0015](adr/0015-evaluation-design.md) | Evaluation on a frozen corpus snapshot, ~100 weighted questions, ablations | 2026-11-23 | accepted |
| [0016](adr/0016-filings-and-chunks-schema.md) | `filings` and `chunks` tables; RLS on, server-only access (no public grants) | 2026-11-23 | accepted |
| [0017](adr/0017-chunking-rules.md) | Chunking rules: sections and tables as boundaries, character limits, unit captions and titles on tables, contextual header | 2026-11-23 | accepted |
