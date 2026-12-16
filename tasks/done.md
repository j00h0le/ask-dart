# Done tasks

Finished build steps, moved here from `tasks/todo.md` at each checkpoint (CLAUDE.md, "One home per fact"). Kept verbatim as the record; facts here may be superseded by later ADRs.

---

## Build step 1: Fetch one filing (done)

- [x] Task 1.1: DART key + test script: one company's latest 사업보고서 → readable sections
  - Done: `backend/ingest/step1_fetch_one.py`, Samsung FY2025 parsed (59 sections, ~1,960 tables). Commit 5daaa0f.

---

## Phase 0: Setup (done)

### Task 0.1: Scaffold tests and lint
- [x] pytest and ruff added as dev dependencies; ruff config in `pyproject.toml`
- [x] `tests/fixtures/` holds a small hand-trimmed DART XML sample (sections, a merged-cell table, a unit table, `<PGBRK>`, a bare `&`)
- [x] Tests for `parse_report` (sections, tables, merged cells, page count, "R&D" kept) and `pick_main_document` pass offline
- Verify: `uv run pytest` and `uv run ruff check .` pass
- Files: `pyproject.toml`, `uv.lock`, `tests/test_dart_xml.py`, `tests/test_dart_client.py`, `tests/fixtures/*`
- Depends on: none · Size: M
- Done: pytest + ruff (rules E, F, I, B, UP, SIM; `.claude/` skills excluded); fixture `tests/fixtures/report_small.xml`; 13 offline tests pass. Unit tables still come out on their own (task 2.2 fixes that).

### Task 0.2: The owner runs `/constraints`
- [x] `CONSTRAINTS.md` exists
- [x] Its fast check runs as a post-edit hook in `.claude/settings.json`
- [x] Its task check is part of the end of every `/build` task
- Depends on: 0.1 · Size: S
- Done: all checks block. Floor guard, ruff, pytest, coverage (changed lines ≥ 80%, project ratchet 76.3%), semgrep, gitleaks, osv-scanner via `scripts/check.sh fast|task|full` (~4 s). Added pytest-cov and diff-cover; tests for the step 1 script and both check scripts (48 tests).

### Task 0.3: CI on every push
- [x] Before the first push, the owner decides on personal details (commit author email, the description in `CLAUDE.md`; see `.ade/state.md`) and they're applied
- [x] GitHub remote exists (Claude creates it with `gh`, private for now)
- [x] `.github/workflows/ci.yml` runs `uv sync` and the full check from `CONSTRAINTS.md` (`scripts/check.sh full`) on every push
- [x] A push shows the workflow green
- Verify: `gh run list` shows a passing run
- Files: `.github/workflows/ci.yml`
- Depends on: 0.2 · Size: S
- Done: private repo `j00h0le/ask-dart`; CI pins uv, semgrep, gitleaks and osv-scanner to the local versions (checksums verified). Owner's name and personal line removed from all files and history; commit email kept. Post-edit hook now skips files outside the repo.

---

## Build step 2: Ingestion (branch `step2/ingestion`; done, merged to `main` 2026-11-25)

### Task 2.1: Select and fetch every filing in the corpus
- [x] Corpus list (ADR 0012) in one config module: stock code, name
- [x] `DartClient` returns a company's corpus filings (ADR 0013): the 3 latest final 사업보고서 plus every final 분기·반기보고서 filed after the latest one, each with fiscal year, period (Q1/H1/Q3/FY) and filing date kept apart
- [x] Tests on recorded `list.json` responses (no live calls) cover the name filter, corrected reports, the period parse (and rejecting a non-December month) and the rolling rule
- Verify: `uv run pytest tests/test_dart_client.py`; manual: one live run downloads Samsung's 6 filings into `data/raw/` (2 already cached)
- Files: `backend/ingest/corpus.py`, `backend/ingest/dart_client.py`, `tests/test_dart_client.py`, `tests/fixtures/*`
- Skills: `agent-skills:source-driven-development` (DART `list.json` behaviour)
- Depends on: 0.1 · Size: M
- Done: `corpus.py` (10 companies, `select_corpus_filings`) + `DartClient.corpus_filings`. Selection goes by the period in the report name, not filing date: corrections are re-filed later (현대차, KB금융, 카카오; ADR 0013 clarified, finding in `dart-api.md`). Live run: Samsung's 6 filings in `data/raw/`, 5 DART calls.

### Task 2.2: Parser keeps units and page numbers per block
- [x] A one-cell unit table ("(단위 : 억원)") is attached to the table that follows it, not emitted on its own
- [x] The parser returns a list of blocks (text or table), each with its section path and page number, alongside the markdown
- [x] Tests on fixtures; Samsung FY2025 sanity value still found under "II. 사업의 내용 › 4. 매출 및 수주상황"
- Verify: `uv run pytest tests/test_dart_xml.py`
- Files: `backend/ingest/dart_xml.py`, `tests/test_dart_xml.py`
- Skills: none beyond the `/build` pair
- Depends on: 0.1 · Size: M
- Done: `ParsedReport.blocks` (kind, text, section path, page, unit); markdown is built from the blocks. Small borderless tables mentioning 단위 (1–5 rows: plain unit, 기준일 + 단위, statement titles) become the next table's caption and unit, or plain text if no table follows. Real Samsung FY2025 and 2026 3Q filings: no caption left alone, 467/836 tables get a unit, sanity value found with unit 억원. Ratchet raised to 89.3%.

### Task 2.3: Section- and table-aware chunker
- [x] Chunks never cross a section boundary; a table stays whole unless too large, in which case it splits by rows with its header row repeated
- [x] Each chunk carries corp_code, company, fiscal year, period, filing date, report type, rcept_no, section path, page (start–end), chunk kind (text/table), statement basis (연결/별도/none, from the section path) and unit (tables)
- [x] Size limits are constants in one place; tests cover long text, a huge table and a tiny section
- [x] A quarterly-report fixture chunks correctly, including short "기재하지 않습니다" sections
- Verify: `uv run pytest tests/test_chunker.py`
- Files: `backend/ingest/chunker.py`, `tests/test_chunker.py`, `tests/fixtures/report_quarterly_small.xml`; parser fix in `backend/ingest/dart_xml.py`
- Skills: none beyond the `/build` pair
- Depends on: 2.2 · Size: M
- Done: `chunk_report(report, filing)` → `Chunk`s; limits 1,500 chars (text) / 3,000 (tables), a single row is never cut. Parser now walks into borderless layout tables (the notes), treats a unit-only paragraph as a caption, and records a block's end page. Short title lines right before a table (≤150 chars, not a finished sentence, or an intro ending in 다음과 같습니다) go on top of the table's chunk. Samsung FY2025: 1,216 chunks, chunks under 40 chars down from 217 to 67; none over the limit but one 2,935-char row. Ratchet raised to 91.9%.

### Task 2.4: Contextual header on every chunk
- [x] Each chunk has a header like `[삼성전자 · FY2025 사업보고서 · II. 사업의 내용 › 4. 매출 및 수주상황]` or `[삼성전자 · 2026 3분기보고서 · ...]`, stored apart from the raw text so citations show the raw passage
- [x] Tests check the header for text and table chunks
- Verify: `uv run pytest tests/test_chunker.py`
- Files: `backend/ingest/chunker.py`, `tests/test_chunker.py`
- Skills: none beyond the `/build` pair
- Depends on: 2.3 · Size: S
- Done: `Chunk.header` from `contextual_header(filing, section_path)` (FY2025 사업보고서 / 2026 반기보고서 / 2026 1·3분기보고서; no path → company and report only), kept apart from `Chunk.text`. Samsung FY2025: 47 distinct headers, median 53 chars.

### Task 2.5: Local Supabase and the first migration
- [x] `supabase init` committed; local stack starts (`supabase start`, Docker running)
- [x] Schema shown to the owner and approved, then a migration in `supabase/migrations/` creates `filings` and `chunks` (metadata columns, indexes for company/year filters), RLS on with a read-only policy for the public role
- [x] ADR for the schema; `supabase db reset` applies it cleanly
- Verify: `supabase db reset`; Supabase advisors show no security warnings
- Files: `supabase/config.toml`, `supabase/migrations/*`, `supabase/tests/*`, `docs/adr/*`, `docs/DECISIONS.md`
- Skills: `supabase`, `supabase-postgres-best-practices` (schema, indexes, RLS), `agent-skills:documentation-and-adrs` (schema ADR), `agent-skills:source-driven-development` (Supabase CLI)
- Depends on: 2.4 · Size: M
- Done: schema approved by the owner, who chose server-only access over the planned public read policy (ADR 0016): RLS on, no policies, grants revoked from anon/authenticated, service_role reads and writes. 20 pgTAP tests (`supabase test db`) pass and fail when public read is granted; advisors: no warnings (2 expected info notes).

### Task 2.6: Ingest command
- [x] `uv run python -m backend.ingest` loads the whole corpus (or given stock codes) into local Supabase; re-running replaces a filing's rows instead of duplicating them, and uses the cache (0 document downloads on a rerun)
- [x] Logs per filing: sections, tables, chunks, pages, time; a failing filing is reported and the rest continue
- [x] Integration test against the local stack, marked `integration` and deselected by default (not skipped: the floor guard forbids skip markers)
- [x] The first 10 companies' regular reports (~60 filings) ingested; per-filing stats saved to `research/findings/` with anything odd (e.g. KB금융 layout). Tasks 2.8 and 2.9 add the rest of the corpus with the same command
- Verify: `uv run pytest -m integration`; row counts in Supabase match the log
- Files: `backend/ingest/__main__.py`, `backend/ingest/store.py`, `backend/ingest/dart_xml.py`, `tests/test_store.py`, `tests/test_ingest_command.py`, `tests/test_dart_xml.py`, `research/findings/corpus-stats.md`, `docs/adr/0022-*`
- Skills: `agent-skills:observability-and-instrumentation` (unattended job), `supabase-postgres-best-practices` (bulk upserts), `agent-skills:source-driven-development` (psycopg 3, ADR 0022)
- Depends on: 2.1, 2.5 · Size: M
- Done: psycopg 3 direct connection (ADR 0022), one transaction per filing: delete old rows (same receipt or same period), insert, COPY chunks. JSON log lines with run id. 60 filings, 70,449 chunks, 0 failures; reruns download nothing. Two parser bugs it surfaced are fixed (text like `<기후변화>` read as tags; broken `ENG=""` quotes cut documents short). Open: page numbers only real for Samsung; 754 oversized single-row table chunks (`research/findings/corpus-stats.md`).

### Task 2.7: DART structured financials
- [x] Fetch the full financial statements (consolidated, with separate as fallback) for each corpus filing, annual and quarterly (`reprt_code` 11011/11012/11013/11014), cached in `data/raw/`
- [x] Stored in a `financials` table (migration approved by the owner) keyed by filing and line number (the real data repeats company/period/statement/account, ADR 0023), with three-month and year-to-date amounts (and balance-sheet balances) in separate columns
- [x] Tests on a recorded response; Samsung FY2025 revenue matches the sanity value
- Verify: `uv run pytest`; spot-check 3 companies in Supabase
- Files: `backend/ingest/financials.py`, `backend/ingest/dart_client.py`, `backend/ingest/store.py`, `backend/ingest/__main__.py`, `supabase/migrations/*`, `supabase/tests/*`, `tests/test_financials.py`, `tests/fixtures/financials/*`, `docs/adr/0023-*`
- Skills: `agent-skills:source-driven-development` (DART financial statements API), `supabase`, `supabase-postgres-best-practices` (migration)
- Depends on: 2.6 · Size: M
- Done: `financials` table (ADR 0023): `three_month_amount` / `ytd_amount` / `balance`, translated from DART's fields per statement and period, linked to `filings` (cascade). Loaded by the ingest command in the same per-filing transaction. 60 filings → 15,293 lines, all consolidated. Spot checks: Samsung, SK하이닉스 (CIS only), KB금융 (bank, no revenue line). Account names drift; `account_id` is stable. DB tests now start from empty tables, so they pass with data loaded. Ratchet 92.4%.

### Task 2.8: Add 20 mid-cap companies
- [x] 20 companies proposed against ADR 0018's criteria, each checked on DART (listed on KOSPI or KOSDAQ, December year-end, three final 사업보고서 for FY2023–FY2025), with industry and why it was picked; the owner approves the list
- [x] `backend/ingest/corpus.py` lists all 30; `tests/test_corpus.py` updated to the new list (count, unique stock codes)
- [x] Their regular reports and structured financials ingested with the ingest command (`uv run python -m backend.ingest <codes>`, which loads both); per-filing stats added to `research/findings/corpus-stats.md` with anything odd, including a check that every raw section and table reaches the parse tree
- Verify: `uv run pytest`; row counts in Supabase match the log
- Files: `backend/ingest/corpus.py`, `tests/test_corpus.py`, `research/findings/corpus-stats.md` (+ `backend/ingest/dart_xml.py`, `backend/ingest/dart_client.py`, `backend/ingest/__main__.py` and their tests, for the two fixes below)
- Skills: `agent-skills:source-driven-development` (DART company and `list.json` lookups)
- Depends on: 2.6, 2.7 · Size: S
- Done: owner-approved 20 (8 peers of the first 10 + 12 new industries, incl. 삼양식품, 에이피알, 하이브, 리가켐바이오), all checked on DART. 30 companies → 180 filings, 171,824 chunks, 41,509 financial lines, 0 failures; DB matches the log. Two fixes: `<` escaped unless it starts a known DART tag (ASCII labels like `<JB금융지주`, `<Ataturk>` had swallowed JB금융's and CJ CGV's reports, and 21 sections of KB금융 FY2023); a final version with no document (제주항공 `[첨부정정]`, DART 014) falls back to the newest earlier version (owner's call). Every section and body table now reaches the parser in all 180 filings.

### Task 2.8a: Parser coverage check in the ingest command
- [x] `parse_report` reports `coverage_gaps`: raw `<SECTION-n>` and `<TABLE>` tags inside `<BODY>` that the walk never reached (cover-page tables sit outside `<BODY>`; unit, layout and data tables all count as reached)
- [x] The ingest command fails such a filing (`IncompleteParse`, logged as `filing_failed`) and doesn't write it, so a partial parse never replaces a stored one
- [x] Tests: trapped section, trapped table, cover-page tables, a complete report; the ingest command skips the incomplete filing and continues
- Verify: `uv run pytest`; a full ingest of all 30 companies has no failures
- Files: `backend/ingest/dart_xml.py`, `backend/ingest/__main__.py`, `tests/test_dart_xml.py`, `tests/test_ingest_command.py`
- Skills: `agent-skills:observability-and-instrumentation` (unattended job)
- Depends on: 2.8 · Size: XS
- Done: owner's OK after 2.8. All 180 filings pass (run `85cb5bce9e79`, counts unchanged). With task 2.6's old escape rule it flags JB금융 FY2025 (4 of 56 sections), CJ CGV FY2023 (9 of 52) and KB금융 FY2023 (42 of 63); the cached event filing passes.

### Task 2.9: Add 주요사항보고서 (event filings)
- [x] `DartClient` returns a company's final 주요사항보고서 (`pblntf_ty=B`, filtered by the name in our code, `last_reprt_at=Y`) filed from 1 January of the oldest annual report's fiscal year to the as-of date, each with its event type (correction prefixes such as `[기재정정]`, `[첨부정정]` removed) and filing date (ADR 0019)
- [x] Tests on recorded type-B `list.json` responses: name filter, correction prefixes, event-type parse, window start
- [x] Migration shown to the owner and approved, then applied: report type 주요사항보고서, an event-type column, fiscal year and period only for regular reports, the one-report-per-period rule only for regular reports; pgTAP tests updated, ADR 0016's access rules kept
- [x] Event chunks get their header (`[회사 · 2026-08-21 주요사항보고서(자기주식취득결정) · 섹션]`) and basis "none"; tests on a trimmed event-filing fixture
- [x] All 30 companies' event filings ingested with the ingest command (event filings have no structured financials: the command must skip that fetch for them); counts and anything odd added to `research/findings/corpus-stats.md`
- Verify: `uv run pytest`; `supabase test db`; row counts in Supabase match the log
- Files: `backend/ingest/dart_client.py`, `backend/ingest/corpus.py`, `backend/ingest/chunker.py`, `supabase/migrations/*`, `supabase/tests/*`, `tests/*`, `tests/fixtures/*`
- Skills: `agent-skills:source-driven-development` (DART `list.json` type B), `supabase`, `supabase-postgres-best-practices` (migration), `agent-skills:api-and-interface-design` (the `Filing` and chunk interfaces other code depends on)
- Depends on: 2.8 · Size: M
- Done: 306 event filings (24 types; ADR 0019 guessed 600–900) → 486 filings, 175,639 chunks, 0 failures; DB matches the log. Migration approved by the owner (`event_type`; year/period only for regular reports, enforced by a check). All 13 `[첨부정정]` events had no document; the fallback now takes the same event's earlier version marked `정`. Open: 724 tiny one-cell heading tables (19% of event chunks) and 358 oversized split-decision rows (`corpus-stats.md`).

### Checkpoint 2
- [x] All tests, lint and the `CONSTRAINTS.md` task check pass
- [x] The owner spot-checks a few chunks (header, units, page) per company, including a mid-cap and an event filing
- [x] `/review` run; `/code-simplify` on flagged files if it found unnecessary complexity, then the full test suite
- [x] The owner approves; `step2/ingestion` merged to `main` (2026-11-25)
- Done (review, 2026-11-25): no unnecessary complexity, so no `/code-simplify`. Three fixes, each test-first: the DART key no longer reaches error messages or logs (`DartHttpError`); financials cached for an earlier version of a report are fetched again, and a filing fails rather than store another receipt's numbers; filings that left the corpus are deleted once every filing of the company loads (ADR 0013, 0019's rolling rule; `prune_filings`). Also tested: company lookup by stock code, the fallback not retrying the final. 214 unit + 9 integration tests pass, coverage 95.4%.
- Skills: `/review` (`agent-skills:code-review-and-quality`), `/code-simplify` (`agent-skills:code-simplification`)
- Run 2026-11-27: 489 unit + 46 integration tests, pgTAP, ruff and `scripts/check.sh task` pass. All 10 rows rerun on `b6d3861` (`2026-11-27T213437_*`–`213741_*`), every question's ranks equal its earlier run; row 2ps R@10 0.61, R@20 0.78, R@50 0.90, search median 23 ms / p95 39 ms: S1, S2, S5 met; English R@10 0.19. New row Haiku + question: R@10 0.76, R@50 0.97 (vs 2ps R@10 +0.156 [+0.086, +0.230]). Size: 1.76 GB local, ~1.3–1.4 GB fresh; free tier no, Pro (8 GB) yes (`research/findings/corpus-stats.md`). - Review (2026-11-27, `/review`, tasks 4.8–4.9 read by a fresh-context reviewer with 8 mutation tries; the rest of step 4 by me): approve, one required fix, done: the embed job's vector copy had no test that it never copies across models (dropping `o.model_id = %s` passed every test); new integration test with a second model writing `labels`, which kills that mutant. Optional, done: rewrite caches pinned to their method (`PINNED_METHODS`: a hash of prompt, schema, effort and limits; editing one without a new `PROMPT_VERSION` is refused by both writing and loading; both cached files still load); `dirty` no longer counts `evals/results/`; the rewrite rows' latency caveat in the results README. No `/code-simplify` (nothing flagged). Left as nits: `<` not escaped in the question tag, SDK errors end a rewrite run, `△` cells in `labels` text. Integration tests run only by hand (no DB in CI).

---

## Build step 3: Keyword search + eval harness + test set + baseline (branch `step3/keyword-search`; done, merged to `main` 2026-11-25)

### Task 3.0: Split oversized table rows
- [x] Rule (shown to the owner, then an amendment to ADR 0017): a table row over `TABLE_MAX_CHARS` is split inside its long cell, at sentence ends (a hard cut only for a single sentence over the limit); every piece repeats the table's caption, header row and the row's short label cells, so each piece still says which row it belongs to
- [x] Every piece records the table and row it came from, so "search small, read big" (SPEC §15 item 4) can later hand the agent the whole row or table without re-chunking. A new column needs an approved migration; otherwise document how the parent is worked out from existing columns
- [x] Multi-row headers (found at checkpoint 2): the parser keeps every `<THEAD>` row as the table's header, and every split piece repeats all of them, not only the first. Example: 카카오 FY2025 사업보고서 chunk 831 lost `지분율 | 취득원가 | 장부금액`; ~5,900 continuation chunks affected (rough count)
- [x] Units inside tables (found at checkpoint 2): a unit written as a merged row inside the table (`| (단위:천원) | (단위:천원) | … |`) or with a prefix (`(원화 단위: 백만원)`) fills the `unit` field; that row is not mistaken for the header. Today 8,008 unit-less table chunks hold 7+ digit amounts
- [x] Tests: a long prose cell split by sentences with labels repeated; a single over-long sentence; a row just under the limit left whole; pieces keep their order and parent; a two-row `<THEAD>` repeated in every piece; a table with no `<THEAD>` keeps today's behaviour; both unit forms above captured
- [x] Corpus re-ingested from the cache (0 downloads); `research/findings/corpus-stats.md` gives before/after counts (today 1,808 chunks over 3,000 chars, the largest 23,976) and what's left over the limit, if anything
- Why here: the keyword baseline (3.5) and every later layer must score the same chunks; splitting in step 4 would mix a chunking change into the vector layer's gain. It also lands before the test set (3.4) records its source passages.
- Verify: `uv run pytest`; no chunk over the limit except documented single sentences
- Files: `backend/ingest/chunker.py`, `backend/ingest/dart_xml.py`, `tests/test_chunker.py`, `tests/test_dart_xml.py`, `docs/adr/0017-*`, `research/findings/corpus-stats.md` (+ `backend/ingest/store.py`, `supabase/migrations/*`, `supabase/tests/*` if a column is added)
- Skills: `agent-skills:api-and-interface-design` (the chunk interface search depends on), `agent-skills:documentation-and-adrs` (ADR 0017 amendment), `supabase-postgres-best-practices` (only if a migration)
- Depends on: Checkpoint 2 · Size: M
- Done: ADR 0026 (amends 0017, 0006). Rule approved by the owner, plus column-group splitting for wide XBRL notes tables (owner left that call to Claude) and new `chunks.table_no`/`row_no` (migration + pgTAP). Re-ingest from the cache: 0 chunks over 3,000 (was 1,808, largest 23,976); 215 rows split into 731 pieces; unit-less big-number table chunks 8,008 → 4,768. The 14 `[첨부정정]` re-asks are the only DART document calls, as before.

### Task 3.1: Spike: Korean keyword search
- [x] Compare on ~10 real Korean questions against the ingested corpus: Korean tokenising in Python stored as Postgres text search, PGroonga, BM25 in Python
- [x] Finding in `research/findings/`, options explained to the owner in plain language, the owner's choice recorded in an ADR
- Verify: the finding shows top-5 hits per option for each question
- Files: `research/findings/korean-keyword-search.md`, `docs/adr/*`, `docs/DECISIONS.md`
- Skills: `agent-skills:source-driven-development` (Kiwi, PGroonga), `supabase-postgres-best-practices`, `agent-skills:documentation-and-adrs`
- Depends on: 3.0 · Size: M
- Done: five options on 10 questions over the full corpus (finding + `research/spikes/`). BM25 found a useful passage for 8/10 questions, Postgres ranking and PGroonga 1–2/10. Owner chose D: Kiwi morphemes in Postgres, BM25 in SQL (ADR 0027), and approved `kiwipiepy` (added in 3.2). Kiwi needs ~600 MB in the API server.

### Task 3.2: Keyword search with metadata filters
- [x] `search_keyword(query, filters, k)` returns ranked chunks with scores; filters on company, fiscal year, period, statement basis, section, and report type or filing-date range (for event filings, ADR 0019)
- [x] Any schema change via an approved migration
- [x] ADR 0027: `uv add kiwipiepy` (approved); Kiwi morphemes written at ingest (tsvector + GIN), term statistics refreshed after each ingest, BM25 scored in SQL in the same query as the filters; query time measured (spike: ~240 ms untuned)
- [x] Unit tests for filter building; integration test returns the Samsung revenue section for "삼성전자 2025년 매출액"
- Verify: `uv run pytest`
- Files: `backend/search/keyword.py`, `backend/ingest/store.py` (tokens, stats refresh), `supabase/migrations/*`, `supabase/tests/*`, `tests/test_keyword_search.py`
- Skills: `agent-skills:api-and-interface-design` (the agent's search tool interface), `supabase-postgres-best-practices`, `agent-skills:source-driven-development` (Kiwi)
- Depends on: 3.1 · Size: M
- Done: migration `20261125100000_keyword_search` (owner approved: `tokens` text + generated `tsv` + GIN, `token_count`; stats as materialized views refreshed at the end of every ingest; a basis filter keeps basis-neutral chunks). `backend/search/keyword.py`: `SearchFilters`, `Hit`, `search_keyword`; one SQL query, ties to the newer filing. Re-ingest: 486 filings in 124 s, refresh 1.9 s. Spike questions within their company: median 16 ms, max 44 ms (each candidate's tsvector cut to the question's words first). 280 tests pass.

### Task 3.3: Eval harness
- [x] Corpus snapshot committed: `evals/corpus_snapshot.json` lists the filing IDs (`rcept_no`, all 30 companies' regular and event filings) and the "as of" date (ADR 0015)
- [x] Test set format: question, language, type, set (development / held-out, ADR 0020), expected outcome (answer / partial / refuse / clarify), expected answer, one or more source passages (filing + section + page + a short verbatim quote: a sentence, or a figure with its row label, ADR 0024), expected query form (companies, periods or date range, basis), conversation turns for follow-ups
- [x] `uv run python -m evals.run` scores passage recall@k (a hit = a top-k chunk containing the source's quote, whitespace normalised) per question type (with counts and a confidence interval) on the snapshot, for the development set by default (the held-out set only when asked), and writes a dated result to `evals/results/` that records what produced it: git commit and search settings (later also models, embedding model, reranker; SPEC §12.5)
- [x] The snapshot's filings stay queryable after a rolling ingest: since checkpoint 2, an ingest deletes filings that left the corpus (first after the FY2026 사업보고서, March 2027). Decide how the eval keeps them (e.g. a flag that skips pruning, or scoring against a stored copy), shown to the owner
- [x] Two runs can be compared on the same questions (paired: per-question differences and a paired bootstrap or sign test on the whole development set, ADR 0024)
- [x] Tests for the scorer on a tiny hand-made set, incl. quote matching across a chunk split and the paired comparison
- Verify: `uv run pytest tests/test_evals.py`; a run on 3 sample questions writes a snapshot
- Files: `evals/run.py`, `evals/scoring.py`, `evals/corpus_snapshot.json`, `tests/test_evals.py`
- Skills: `agent-skills:api-and-interface-design` (test set format), `agent-skills:source-driven-development` (any eval library used)
- Depends on: 3.2 · Size: M
- Done 2026-11-25: `evals/` (testset format, scoring, snapshot of 486 filings, `evals.run`, `evals.compare`); snapshot kept by never pruning it and filtering eval search to it (owner's pick, ADR 0030). Smoke run on `evals/sample_questions.jsonl` (3 questions): recall@20 1.00. Floor guard flags edits to the locked files; coverage now includes `evals/`.

### Task 3.4: Test set (~110 questions)
- [x] Before drafting: `evals/README.md` states ADR 0020's writing rules (questions from each report's table of contents and analyst-style templates, before any search runs on them; answers, sources and quotes from the filing and the structured financials, never from our search results) and ADR 0024's reading rules (headline claims from paired comparisons on the whole development set; per-type numbers are description)
- [x] The owner picks or approves the question templates per type; the agent drafts development questions only from those templates; the ~20 held-out questions come from a fresh agent blind to the system, at the owner's request (ADR 0024 amendment)
- [x] Ten types in the SPEC §12.2 mix (text, number, comparison ~20, multi-year ~15, recent quarter, query understanding, partial, unanswerable, follow-up, event / cross-document ~8), spread across the 30 companies; ~90 development + ~20 held-out (spread over the types); ~15 English duplicates of development questions
- [x] ~8 of them on topics DART's structured report data (DS002) also covers: dividends, share counts, largest shareholders, employees, buybacks. Still written from the filing like the rest, so step 9 can compare a structured lookup with search over the text (`research/findings/dart-api.md`)
- [x] Number answers taken from the `financials` table; every answer, source location and quote checked by the owner
- [x] Locked: `evals/README.md` states edits to the test set or snapshot need the owner's OK, with the reason recorded
- Verify: the owner's sign-off noted in the done note
- Files: `evals/testset.jsonl`, `evals/README.md`
- Skills: none beyond the `/build` pair
- Depends on: 3.0, 3.3 · Size: M
- Done: 123 questions (103 development: 87 Korean, 1 English, 15 English duplicates; 20 held-out), every quote script-checked in its own filing. Owner approved templates v2; development set drafted by subagents, independently reviewed, fixed. Held-out slots picked and written by a fresh blind drafter at the owner's request (ADR 0024 amendment). Owner signed off both sets (2026-11-25). Format additions: ADR 0031.

### Task 3.5: Baseline run (keyword layer)
- [x] Full eval run on the keyword layer (development set); snapshot in `evals/results/` and the first row of the layer-by-layer table
- [x] Near-duplicates measured: how often the top k holds the same passage from several filings, per question type; the owner decides whether to collapse to the newest filing or use MMR (SPEC §15 item 6)
- [x] Notable failures logged for the write-up
- Verify: the result file exists and the table shows recall@k per question type
- Files: `evals/results/*`, `evals/results/README.md`
- Skills: none beyond the `/build` pair
- Depends on: 3.4 · Size: S
- Done: keyword baseline R@10 0.15 [0.08–0.22] on 81 Korean development questions (R@5 0.07, R@20 0.22; English 0), table and failures in `evals/results/README.md`. Near-duplicates: 10% of top-10 slots, 42% of questions; owner's call: no change now, re-measure after step 5. Caption-only chunks (26% of top-10 slots) → task 3.6, owner's call.

### Task 3.6: Caption-only chunks join their table
- [x] A chunk that is only a table caption or unit line cut off from its table (e.g. `(단위 : 백만원)`, `[△는 부(-)의 값임]`, one-cell `【...】` headings in event filings) is joined to the chunk of the table it belongs to; a test per pattern
- [x] Re-ingest from the cache (no new DART document calls beyond the 14 `[첨부정정]` re-asks); every test-set quote still found in its filing; snapshot filings unchanged
- [x] Baseline rerun saved to `evals/results/`; layer table row 1 updated with the paired comparison against the 3.5 run; share of top-10 slots under 150 characters reported
- Why here: every later layer must score the same chunks (as in task 3.0); the 3.5 baseline found 26% of top-10 slots were such pieces
- Verify: `uv run pytest`; `uv run python -m evals.compare <3.5 run> <new run>`
- Files: `backend/ingest/chunker.py`, `tests/test_chunker.py`, `evals/results/*`, `research/findings/corpus-stats.md`, `docs/adr/0032-*`, `docs/DECISIONS.md`, `SPEC.md`
- Skills: `agent-skills:api-and-interface-design` (the chunk interface search depends on), `agent-skills:documentation-and-adrs` (ADR 0032)
- Depends on: 3.5 · Size: M
- Done: one-row caption tables join their neighbour table, notes under and titles on top (ADR 0032); viewer links dropped. Re-ingest: 151,753 chunks (was 175,503), under 150 chars 27,401 (was 50,831), every test-set quote still found. Baseline rerun: R@10 0.16, paired +0.014 [0.000, +0.034], 3 better, 0 worse; short chunks in the top 10 26% → 17%.

### Task 3.7: Period-filtered eval row
- [x] `evals.run --periods`: search also limited to the question's expected periods (regular reports) or filing dates (event questions); a question with both keeps the company filter only; the result file and its settings say which filters ran
- [x] Keyword layer run with it; row 1p in the layer table with the paired comparison against row 1
- Why here: about a third of the keyword misses were the wrong year; later layers' gains should not be confused with what step 6's period filters add (owner's call after 3.6)
- Verify: `uv run pytest tests/test_evals.py`; `uv run python -m evals.compare <row 1> <row 1p>`
- Files: `evals/run.py`, `tests/test_evals.py`, `evals/README.md`, `evals/results/*`, `docs/adr/0030-*` (amendment), `docs/DECISIONS.md`
- Skills: `agent-skills:api-and-interface-design` (the test set's query form drives the search filters)
- Depends on: 3.6 · Size: S
- Done: keyword + period filters R@10 0.27 [0.19–0.37] (row 1: 0.16), paired +0.098 [+0.046, +0.155], 13 better, 0 worse; event, partial, text and follow-up gain most, recent quarter and number barely move (wording, not the year).

### Task 3.8: Table intros go with the table they introduce
- [x] An intro ending in "아래와 같습니다" (as well as "다음과 같습니다") goes on top of the next table, as a caption-only table or as a text line before it
- [x] An intro wins over a note marker: "(\*) …계산내용은 다음과 같습니다." goes to the next table, not under the one before
- [x] Re-ingest from the cache; rerun rows 1 and 1p with paired comparisons against the task 3.6/3.7 runs
- Why here: found by the checkpoint 3 `/review`: 114 table chunks ended in an intro that belonged to the next table (70 "아래와 같습니다.", 44 note-marked "다음과 같습니다.")
- Verify: `uv run pytest tests/test_chunker.py`; `uv run python -m evals.compare <before> <after>`
- Files: `backend/ingest/chunker.py`, `tests/test_chunker.py`, `evals/results/*`, `docs/adr/0032-*` (amendment)
- Skills: none beyond the `/build` pair
- Depends on: 3.7 · Size: S
- Done: 114 misplaced intros moved to the table after them (ADR 0032 amendment); re-ingest 151,413 chunks, all 290 test-set quotes found. Row 1 R@10 0.16 (+0.000), row 1p 0.28 (+0.008, my-010 better, 0 worse); 1p vs 1: +0.106 [+0.052, +0.163], 14 better.

### Checkpoint 3
- [x] All tests, lint and the `CONSTRAINTS.md` task check pass
- [x] Full eval run (development set) saved to `evals/results/` (layer table rows 1 and 1p, tasks 3.6–3.8); numeric targets agreed with the owner (SPEC §2, ADR 0033: search targets set, answer targets drafted for step 6)
- [x] `/review` run (one fix: task 3.8); `/code-simplify` not needed
- [x] The owner approves; `step3/keyword-search` merged to `main` (2026-11-25)
- Skills: `/review` (`agent-skills:code-review-and-quality`), `/code-simplify` (`agent-skills:code-simplification`)

---

## Build step 4: Vector search + RRF (branch `step4/vector-search`)

Tasks 4.0–4.1 come from the outside review after checkpoint 3 (ADR 0034, 0035). Tasks 4.2–4.9 are the vector-search work (`/plan` with `planning-and-task-breakdown`, 2026-11-25), sliced vertically: a model test, then one complete path (vectors → vector search → hybrid → eval row) on a three-company slice, checked by the owner **before** the full corpus is embedded; then the full corpus, filtered-search speed and the two measured options. Every layer keeps the `SearchFilters` interface and `Hit` shape the eval and the agent already use.

### Task 4.0: Retrieval scored per sub-question
- [x] `evals.run --split`: one search per company (and, with `--periods`, per period or event) of a question's expected sources, each source ranked within its own search; the result says how many searches ran
- [x] Recall@50 reported (the reranker's candidate pool); rows 1, 1p, 1s, 1ps rerun with paired comparisons
- [x] Every run first checks that each test-set quote is still in its stored filing and stops if not; the same check as an integration test (`tests/test_testset_quotes.py`)
- Why here: the outside review found the layer table scored one search per question, while the agent searches per sub-question (SPEC §10.3, §12.3); step 4's keep/drop rule should be decided on the search the agent will run
- Verify: `uv run pytest tests/test_evals.py`; `uv run pytest -m integration tests/test_testset_quotes.py`; `uv run python -m evals.run --periods --split`
- Files: `evals/run.py`, `evals/scoring.py`, `evals/snapshot.py`, `tests/test_evals.py`, `tests/test_testset_quotes.py`, `evals/results/*`
- Skills: `agent-skills:api-and-interface-design` (the eval result format later steps compare against)
- Depends on: checkpoint 3 · Size: S
- Done: row 1ps (period filters, per sub-question) R@10 0.37 [0.27–0.47], R@50 0.65; against row 1p +0.070 [+0.034, +0.113], 13 better, 0 worse (comparison and multi-year); row 1s against row 1 +0.022. Rows 1 and 1p unchanged.

### Task 4.1: Design changes from the outside review
- [x] Targets restated on the per-sub-question rows, reranker over the top 50, English and held-out made descriptive, refusal/clarify probe set planned (ADR 0034)
- [x] Agent built as 6a plain pipeline then 6b agent (A10: must beat 6a); understand absorbs contextualise and writes report-term queries; rule-first evidence check; batched financials; section tools; figure-to-chunk number citations; table-embedding and filtered-scan options for step 4 (ADR 0035)
- [x] SPEC (§2, §3, §4, §5, §7, §10.2–§10.3, §11–§13, §15), CLAUDE.md, plan and results notes updated; OpenDART terms researched (`research/findings/opendart-terms.md`) with the demo must-dos planned for step 7; one-page `README.md`
- Why here: an independent reviewer read the project cold after checkpoint 3; the owner asked for its high, medium and low findings to be acted on before step 4, and for SPEC to change where it was wrong
- Verify: docs only; `scripts/check.sh task`
- Files: `SPEC.md`, `CLAUDE.md`, `README.md`, `docs/adr/0033-*`, `docs/adr/0034-*`, `docs/adr/0035-*`, `docs/DECISIONS.md`, `tasks/plan.md`, `evals/results/README.md`, `research/findings/opendart-terms.md`
- Skills: `agent-skills:documentation-and-adrs`
- Depends on: 4.0 · Size: M
- Done: two ADRs, SPEC and plan updated; step 6 is now 6a and 6b, each with a checkpoint; step 4 gains two measured options and a query-rewrite row (needs a model and the owner's OK on spend).

### Task 4.2: Embedding model test (spike → ADR 0036 → the owner picks)
- [x] Two or three multilingual candidates checked against current docs (BGE-M3 local; Upstage Solar Embedding 2, since Solar 1 retires 2026-12-31; one more only if docs show a strong Korean model): dimensions, max input vs. our 3,000-char chunks, price, query-time hosting (step 7), licence
- [x] Each embeds the snapshot filings behind ~20 development questions into a throwaway table; exact-scan recall@20 per sub-question (row `ps` form) beside keyword on the same questions
- [x] Full-corpus cost and wall-time estimate per candidate; ADR 0036 with the numbers; the owner picks
- Why first: the riskiest unknown (does any model help on Korean tables, at what cost) is settled before any schema or spend; the table's vector size depends on it
- Verify: `research/findings/embedding-spike.md` holds the numbers; ADR 0036 accepted
- Files: `research/findings/embedding-spike.md`, `research/spikes/embedding_model.py` (+ results), `docs/adr/0036-*`, `docs/DECISIONS.md`, `SPEC.md`, `CLAUDE.md` (script moved into the repo after the doubt review, so the numbers can be rerun)
- Skills: `agent-skills:source-driven-development` (embedding APIs), `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (the model choice is costly to undo once the corpus is embedded)
- Depends on: 4.1 · Size: M
- Done: BGE-M3 picked (ADR 0036). On 20 questions (row `ps` form, exact scan), hybrid R@10 0.59 vs keyword 0.39 (+0.20 [+0.05, +0.38], 5 better, 0 worse), R@20 0.67, R@50 0.88. KURE-v1 tested and slightly worse (hybrid 0.57 / 0.62 / 0.81). Solar dropped by the owner before testing. Full corpus ≈ 4.5–6.5 h locally, $0; question embedding 43 ms on the M5 CPU.

### Task 4.3: Slice gets vectors (migration, the owner approves)
- [x] `chunk_embeddings` keyed by (chunk, model, text variant) with a `halfvec` vector, model version and date (ADR 0028), an HNSW index per model, RLS on with no policies or grants (ADR 0016); the active model + variant is one setting
- [x] `backend/search/embed.py` (header + content embedded; timeouts, limited retries, ADR 0029) and `python -m backend.ingest.embed [stock_code ...]`: fills missing vectors only, so it resumes after a crash; logs progress, failures and cost
- [x] Run on a three-company slice (one large, one mid-cap, one bank, with their event filings): every slice chunk has one vector
- Verify: `supabase db reset`; `supabase test db` (RLS pgTAP); `supabase db advisors --local`; `uv run pytest tests/test_embed.py` (fake embedder: batching, resume, retry)
- Files: `supabase/migrations/*_chunk_embeddings.sql`, `supabase/tests/chunk_embeddings_test.sql`, `backend/search/embed.py`, `backend/ingest/embed.py`, `backend/ingest/store.py` (vectors kept across a re-ingest), `tests/test_embed.py`, `tests/test_store.py`, `pyproject.toml` + `uv.lock` (`embed` group: sentence-transformers), `docs/adr/0036-*` (storage note amended)
- Skills: `supabase`, `supabase-postgres-best-practices`, `agent-skills:source-driven-development` (pgvector `halfvec`/HNSW, the model's API), `agent-skills:observability-and-instrumentation` (unattended job), `agent-skills:doubt-driven-development` (table design before the migration)
- Depends on: 4.2 · Size: M
- Done: table design approved by the owner after a doubt review (2026-11-26). The review found that ingest replaces filings with new chunk ids, which would have dropped every vector on a rerun, so `replace_filing` now re-attaches vectors by text hash. Also added: a model registry (`embedding_models`), an untyped `halfvec` with a partial HNSW index per model (amends ADR 0036's storage note), vector checks, a one-job lock, and FK-safe upserts. The slice (삼성전자, 클래시스, KB금융: 21,100 chunks) embedded in 51 min (6.9 chunks/s, MPS) with 0 failures and 0 cut-off texts; 113 MB with the index; a rerun found 0 missing. Full corpus ≈ 6.1 h at that rate. Applied with `supabase migration up`, not `db reset`, to keep the 151,413 ingested chunks; pgTAP 16/16, advisors clean. Model calls are in-process, so there's no network timeout: a failed batch is retried once, then embedded one chunk at a time.

### Task 4.3a: XBRL spike: do the notes facts match the filing's tables? (check only)
- [x] `research/spikes/xbrl_match.py` on 6 filings (삼성전자 FY2025 and 2026 Q3, KB금융 FY2025, 클래시스 2026 Q3, 현대위아 FY2025, LG화학 FY2025) from the cached ZIPs: each numeric fact matched to the note-table chunks of the same filing that show its value at the table's unit
- [x] Coverage (share of numeric note-table cells that have a fact), citation (share of facts that land in exactly one chunk), and finding (whether a search over the facts' Korean labels returns the right fact for the 4 notes-number sources: num-007, cmp-005, un-006 ×2)
- [x] Also answered: label quality for company-specific ids (15–27% of facts), 3-month vs. year-to-date periods in quarterly reports, decimals vs. the tables' units
- [x] Findings added to `research/findings/xbrl-coverage.md`; an ADR (the next free number) with go or no-go and how facts are cited; the owner decides
- Why now: cheap, no schema; its answer feeds task 4.8 (whether the notes tables, about half the embedding time, need vectors) and step 6a's number-citation ADR. The build (`xbrl_facts`, ingest, `get_facts`, notes diagnostic set) is in step 6a (`tasks/plan.md`)
- Verify: the spike reruns from the cache; numbers in the findings note; ADR written
- Files: `research/spikes/xbrl_match.py` (+ results), `research/findings/xbrl-coverage.md`, `docs/adr/*`, `docs/DECISIONS.md`, `tasks/plan.md`
- Skills: `agent-skills:source-driven-development` (XBRL instance and linkbase format), `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (the go/no-go decision)
- Depends on: 4.3 (and the XBRL coverage check, 2026-11-26) · Size: S
- Done 2026-11-26: on 9 filings (the 6 + 3 added after the doubt review), facts explain 73–96% of numeric note cells and 86% of non-zero notes facts land in one chunk (chance control: 1.3% for values ≥ 1,000, up to 22% under 1,000); 3 of 4 notes sources are facts (Alabama's table is untagged). ADR 0037 accepted by the owner: staged go, a `get_facts` prototype + diagnostic set at 6a, the table only if they show a gain; facts with no clear chunk cited by notes section + filing link. Doubt review acted on in full; cross-model offered, not taken.

### Task 4.4: Vector search on the slice
- [x] `search_vector(conn, query, filters, k)` returns the same `Hit` shape as `search_keyword`, with every `SearchFilters` field applied
- [x] `evals.run --layer vector` (keyword stays the default) and `--companies` to score only questions whose sources are all in embedded companies; the result records model, variant and scan settings
- [x] Slice row (`ps` form) for vector vs. keyword on the same questions, with the paired comparison
- Verify: `uv run pytest tests/test_vector.py tests/test_evals.py`; `uv run python -m evals.run --layer vector --periods --split --companies <slice>`
- Files: `backend/search/vector.py`, `evals/run.py`, `tests/test_vector.py`, `tests/test_evals.py`
- Skills: `supabase-postgres-best-practices` (vector queries), `agent-skills:api-and-interface-design` (the search function the agent calls)
- Depends on: 4.3 · Size: S
- Done 2026-11-26: `backend/search/vector.py` with two scans, `exact` (default; can't use the HNSW index, always returns k rows) and `hnsw` (iterative `relaxed_order`, ef_search 100, materialized CTE), checked against the pgvector 0.8.2 README and both plans confirmed by EXPLAIN without filters (with filters the planner may scan sequentially; checkpoint 4a review); task 4.7 picks the default. Slice (10 Korean questions): vector R@10 0.55 vs. keyword 0.23, paired +0.35 [+0.10, +0.67], 5 better, 1 worse (my-009); num-007 (notes table) rank 6. `evals.run --layer/--scan/--companies`.

### Task 4.5: Hybrid search with RRF on the slice
- [x] `rrf(lists, k=60)` pure function, unit-tested (ties, a chunk in one list only, empty lists)
- [x] `search_hybrid`: keyword and vector top 100 each under the same filters, merged by RRF; each hit keeps its per-list ranks for the retrieval trace (step 7)
- [x] `evals.run --layer hybrid`; slice row with paired comparisons against keyword and vector
- Verify: `uv run pytest tests/test_rrf.py`; `uv run python -m evals.compare <slice keyword> <slice hybrid>`
- Files: `backend/search/rrf.py`, `backend/search/hybrid.py`, `evals/run.py`, `tests/test_rrf.py`, `tests/test_hybrid.py`, `tests/test_evals.py`
- Skills: `agent-skills:api-and-interface-design` (`search_hybrid` is what the agent will call)
- Depends on: 4.4 · Size: S
- Done 2026-11-26: `rrf` (ties: better single rank, then earlier list) and `search_hybrid` returning `HybridHit` (a `Hit` with `keyword_rank`, `vector_rank`; score = RRF). Slice (10 Korean questions): hybrid R@10 0.33, R@50 **0.90** (vector 0.55 / 0.68, keyword 0.23 / 0.50). Paired vs. vector: R@10 **−0.27 [−0.54, −0.02]**, 4 worse (vector-only finds near the top sink below chunks both lists rank in the middle), R@50 +0.15; vs. keyword R@50 +0.42 [+0.17, +0.67]. Follow-up fusion spike on 27 questions (`research/findings/fusion-spike.md`, doubt review acted on): the drop is mostly the slice's sample (−0.04 vs. vector on 27); no tuned merge beats equal RRF's R@50 under leave-one-out. ADR 0038 (accepted): keep equal RRF k = 60, judge it on the pool, one pre-registered test at task 4.6.

### Checkpoint 4a: the path works on the slice
- [x] Tests, lint and `scripts/check.sh task` pass
- [x] Slice rows (keyword / vector / hybrid) and a full-corpus cost and time estimate shown to the owner
- [x] The owner OKs embedding the full corpus (and its spend, if an API model)
- Review (2026-11-26, `/review`, backend read by a fresh-context reviewer): approve with one required fix, done: `embedding_models`' id counter never moved past the seeded row, so a second model would have collided with id 1; new migration `20261126130000_embedding_models_id_sequence.sql` (`setval`, applied with `migration up`) and a pgTAP check. Also done: the small-slice test runs both scans, and a plan test checks that the HNSW scan reads the model's index and the exact scan doesn't (a mutation dropping the cast fails it). Open, for later tasks: with filters the planner reads `chunk_embeddings` sequentially even for `hnsw` (task 4.7 records the plan on the full corpus); embed job hashes in Python and can crash on an FK race with a concurrent ingest (rerun recovers); hybrid search has no keyword-only fallback if vector search fails (step 6b). Full corpus embed started 2026-11-26 12:45 (130,313 chunks, owner's OK).

### Task 4.6: Full corpus embedded; rows 2–2ps
- [x] All 151,413 chunks embedded with the active model; the main ingest embeds new chunks too; a count check finds no chunk without a vector
- [x] Rows 2, 2p, 2s, 2ps (hybrid) and 2ps-v (vector only, description) saved with paired comparisons against rows 1–1ps; S1 and S2 read on row 2ps; English R@10 reported (S4)
- [x] ADR 0038's pre-registered fusion test on the 54 Korean questions no spike used: B (RRF k = 40, vector × 2) replaces A (equal RRF k = 60) only if paired R@20 interval > 0 and mean R@50 ≥ 0; C (vector alone) replaces A only if paired R@50 interval > 0; S1/S2 also reported on the 54
- Verify: `uv run pytest`; SQL count of chunks without a vector = 0; `uv run python -m evals.compare <row 1ps> <row 2ps>`
- Files: `backend/ingest/__main__.py`, `backend/ingest/embed.py`, `backend/search/rrf.py`, `backend/search/hybrid.py`, `research/spikes/fusion_test.py`, tests, `evals/results/*`, `evals/results/README.md`
- Skills: `agent-skills:observability-and-instrumentation` (long unattended run)
- Depends on: checkpoint 4a · Size: S
- Done 2026-11-26: full embed 130,313 chunks in 4.5 h, 0 failed; 0 of 151,413 chunks without a vector. The ingest now embeds its companies' new or changed chunks and exits 1 if any is left without (`vectors_checked`; `--no-embed` to skip), tried on 클래시스 with 5 vectors deleted. ADR 0038's test: B (RRF k = 40, vector × 2) beat A on the 54 unseen questions (R@20 +0.12 [+0.04, +0.22], 8 better, 1 worse; R@50 +0.05, 4 better, 0 worse), C did not; doubt review rebuilt B exactly; B adopted (`rrf()` weights, tie to the stronger single term). Row 2ps: R@10 0.61, R@20 0.78, R@50 0.90; vs 1ps R@10 +0.24 [+0.15, +0.34] (S1 met, S2 met; with equal RRF R@20 was 0.649); English R@10 0.19 (vector alone 0.38).

### Task 4.7: Filtered vector search: enough rows, fast enough (S5)
- [x] On the full corpus, filtered searches return k rows even on the smallest company-period slices: pgvector iterative scans (`hnsw.iterative_scan`) vs. an exact scan below a slice-size threshold; the choice and threshold recorded (ADR 0035)
- [x] Median and p95 latency for vector and hybrid on the eval's searches, against S5 (median ≤ 150 ms, p95 ≤ 400 ms); rows 2ps rerun if the setting changes results
- Verify: `uv run pytest tests/test_vector.py` (a test that a small filtered slice returns k rows); latency printed by the eval run
- Files: `backend/search/vector.py`, `tests/test_vector.py`, `evals/run.py`, `evals/results/README.md`
- Skills: `supabase-postgres-best-practices` (iterative scans, EXPLAIN), `agent-skills:performance-optimization`
- Depends on: 4.6 · Size: S
- Done 2026-11-26: spike over 441 searches in four shapes (`research/spikes/filtered_scan.py`): narrow filters (company, company + period) get identical results from both scans, as the planner skips the index; wide ones (a year, the whole corpus) take ~8 ms with HNSW vs. 80–143 ms exact, and ef_search 1000 keeps 0.99 of the exact top 50 (100 kept 0.93, worst 0.18). ADR 0039 (proposed): HNSW query by default, the planner is the threshold, exact fallback when fewer than k rows. Rows 2ps / 2ps-v rerun: ranks unchanged; S5 met, hybrid per search median 24 ms, p95 42 ms. Eval now records latency per search with embedding timed apart.

### Checkpoint 4b: hybrid layer in place
- [x] Tests, lint and `scripts/check.sh task` pass; rows 2–2ps and latency shown to the owner before the two measured options
- Owner approved checkpoint 4b and accepted ADR 0039 (2026-11-27).
- Review (2026-11-26, `/review`, tasks 4.6–4.7 read by a fresh-context reviewer): product code approvable; two required fixes, both in the evidence scripts, done 2026-11-27: `fusion_test.py` builds merge A itself (the shipped `fuse` is B since 4.6) with the exact scan, and reproduces ADR 0038's numbers exactly; `filtered_scan.py` times the HNSW scan without the exact fallback (still 0 short results; ADR 0039 table refreshed). Optional and nits done: the ingest embeds the companies that resolved (one bad stock code no longer skips the others; none resolved embeds nothing, never the whole corpus); the three HNSW settings in one statement; a registry mismatch is logged (`RegistryMismatch`, not `SystemExit`); tests for embed failures and HNSW settings scoping (fails if made session-wide); exact p95 and 3-list RRF tie tests (each fails under a mutation); `embed_median` tested; one p95 method; ADR 0038 and 0039 notes; the 4.6 done note's "0 worse" corrected.

### Task 4.8: What gets embedded for tables (measured)
- [x] Table-chunk variants stored side by side under their own variant key: `full` (as now), `labels` (header, caption, header row and row labels, number cells dropped), and XBRL notes tables not embedded (keyword still finds them); cost shown first (the owner's OK if an API model)
- [x] Row 2ps per variant with paired comparisons against `full`; a variant becomes active only if it passes S1's rule; an ADR (the next free number) or an ADR 0035 amendment
- Verify: `uv run pytest tests/test_embed.py` (variant text); `uv run python -m evals.compare <full> <variant>`
- Files: `backend/search/embed.py`, `backend/ingest/embed.py`, `tests/test_embed.py`, `evals/results/*`, `docs/adr/*`
- Skills: `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (which variant becomes active)
- Depends on: checkpoint 4b · Size: M
- Done 2026-11-27: `labels` embedded locally for all 124,302 table chunks in 4.1 h ($0, local model, so no spend OK needed); the 27,111 chunks with the same text got their `full` vector copied (new in the embed job: same-model, same-text-hash copy). `no-notes` measured at search time (`skip_notes_tables`), nothing deleted. Hybrid row 2ps, Korean R@10 / R@20 / R@50: `full` 0.61 / 0.78 / 0.90, `labels` 0.53 / 0.63 / 0.85 (rejected, worse at every cutoff, vector-only too), `no-notes` 0.63 / 0.78 / 0.91 (passes S1 on all 97 questions, not on the 81 Korean; English R@10 0.19 → 0.41; loses num-007 and cmp-005's notes answers): held back for the owner. `full` stays active. ADR 0040 (proposed). Doubt review: reading-pool rule, the notes losses and the variant's real scope now in the ADR; `evals.compare --language` added so the splits come from a command; vector-only rows and an HNSW latency recheck run (S5 still met). `labels` vectors (296 MB) kept until the owner decides. Cross-model review skipped (autonomous run). Outcome (owner, 2026-11-27, with 4.9): ADR 0040 accepted, `no-notes` rejected, `labels` vectors deleted.

### Task 4.9: Query-rewrite row (needs a model and the owner's OK on spend)
- [x] The owner picks the model and a spend cap first (one call per question, ~120 questions, estimate shown)
- [x] An LLM writes 1–3 search queries per question in the filings' Korean terms (structured output, question text marked as data), cached once to `evals/rewrites/<model>.jsonl` with the prompt version; the test set is untouched
- [x] `evals.run --rewrites <file>`: each query searched (hybrid), lists merged by RRF; row 2ps-r with the paired comparison against row 2ps; English R@10 reported
- Why here: measures what report-term queries add before step 6a builds query understanding around them (SPEC §10.2, ADR 0035)
- Verify: `uv run pytest tests/test_evals.py`; `uv run python -m evals.compare <row 2ps> <row 2ps-r>`
- Files: `evals/rewrite.py`, `evals/rewrites/*`, `evals/run.py`, `tests/test_evals.py`, `evals/results/*`
- Skills: `agent-skills:source-driven-development` (the model's API), `claude-api` if a Claude model is chosen, `agent-skills:security-and-hardening` (untrusted text in prompts)
- Depends on: checkpoint 4b (after 4.8: both edit `evals/run.py`) · Size: S
- Done: owner picked Opus 5.5 (effort low, $5 cap) with Haiku 5.5 beside it, and OK'd `anthropic` in a new `llm` dependency group. `evals/rewrite.py` (prompt rw-1, question marked as data, figures cut, failed calls billed and saved, loader refuses stale or mixed caches), `evals.run --rewrites [--with-question]`; 97 development questions each model, $0.30 + $0.0075, 0 failures. Korean R@10 0.61 → 0.77 (+0.165 [+0.062, +0.263]) for either model, 0.80 with the question searched too (R@20 +0.10 [+0.03, +0.18]); English 0.19 → 0.78–0.88; S5 still met. Doubt review's 15 findings acted on. Owner's decisions applied: S1 gate read on the Korean questions (eval README), ADR 0040 accepted with `no-notes` rejected, `labels` vectors deleted (`chunk_embeddings` 813 MB).

### Checkpoint 4
- [x] All tests, lint and `scripts/check.sh task` pass
- [x] Full eval run (development set) saved: rows 2, 2p, 2s, 2ps (+ 2ps-v, `no-notes`, 2ps-r/2ps-rq from the cached rewrites; `labels` stays at its task 4.8 run, since its vectors were deleted and re-embedding takes ~4 h); S1, S2, S5 read on row 2ps; English reported; vectors + index size checked against the hosted plan (ADR 0018)
- [x] `/review` run; `/code-simplify` on flagged files if needed (full test suite afterwards)
- [x] The owner approves; `step4/vector-search` merged to `main`
- Owner approved checkpoint 4 (2026-11-27), nits left as they are; merged to `main`.
- Skills: `/review` (`agent-skills:code-review-and-quality`), `/code-simplify` (`agent-skills:code-simplification`)

---

## Build step 5: Reranker (branch `step5/reranker`; done, merged to `main` 2026-11-28)

Planned 2026-11-28 (`/agent-skills:plan` with `planning-and-task-breakdown`), then streamlined the same day after three fresh-context reviews (the keep rule; ADRs against SPEC; docs against code). The reranker is **Voyage rerank-3** over the API with a fixed instruction (ADR 0043; task 5.1 ruled out local BGE-reranker-v2-m3). It reorders the top **50** of hybrid search (fixed in advance; 100 reported) and returns the top k with a score cutoff. The keep rule is fixed in ADR 0041 before any reranker runs. Recall is always scored **before** the cutoff, so tuning the cutoff can't move the score that judges the reranker.

### Task 5.0: Keep rule ADR and docs alignment
- [x] ADR 0041 (accepted by the owner, 2026-11-28): one model; depth 50 fixed (100 reported); deciding row 3ps-rq on the 81 Korean questions, paired against 2ps-rq: R@5 mean > 0, R@5 and R@10 lower bounds ≥ −0.03; row 3ps S1/S3 reported; 3ps-rq decides when the rows disagree (an owner override recorded with its reason); recall before the cutoff; provisional cutoff from the answerable side; S5 proxy on the M5 CPU; if the order fails, the reranker score can still serve the evidence check while generation uses the hybrid order. The doubt review's 12 findings with how each was classified. Amends ADR 0034 (step 5 gate) and SPEC §2, §3, §10.2, §12
- [x] Docs aligned (the two consistency reviews, 2026-11-28): ADR 0038's title and DECISIONS line lead with what was adopted; the DECISIONS line for 0033 marks its numbers as the first targets; ADRs 0024 and 0034 marked amended by 0040 (S1 read on Korean) and SPEC §12.3 says so; stale step numbers and missing "amended by" notes in ADR headers; `evals/README.md` reading rule 3 names step 5's R@5 exception; `tasks/plan.md` (number citations line, step 6a outline gains the four items earlier decisions sent there, stale lines); `README.md` status; SPEC counts, commands and row list
- [x] Process streamlined (owner, 2026-11-28): one home per fact (CLAUDE.md table, ADR 0010 amendment); done steps moved to `tasks/done.md`; plan phases 0–3 one line each, open risks only; `DECISIONS.md` one sentence per ADR; `.ade/state.md` 19 lines; SPEC drops restated measurements and points to CLAUDE.md for commands; recall rows labelled as ceilings (perfect routing)
- Why first: the rule must be fixed before any reranker scores exist, and the docs must agree on what gates step 5
- Verify: docs only; `scripts/check.sh task`
- Files: `docs/adr/0041-*`, `docs/adr/*` (headers), `docs/DECISIONS.md`, `SPEC.md`, `tasks/plan.md`, `.ade/state.md`, `evals/README.md`, `README.md`, `CLAUDE.md`, `tasks/done.md`, `evals/results/README.md`
- Skills: `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (eval and scoring design; review done 2026-11-28; cross-model offered, not taken)
- Depends on: checkpoint 4 · Size: S
- Done 2026-11-28: ADR 0041 accepted with the recommended changes (depth 50 fixed, judged on all 81 Korean questions; cutoff from the answerable side). About 25 doc clashes fixed, then the docs restructured so each fact has one home. Left for the owner: `CONSTRAINTS.md`'s coverage label (the floor guard counts a relabel as a removed rule).

### Task 5.0a: Docs lint (owner's ask, 2026-11-28)
- [x] `scripts/docs_lint.py` enforces CLAUDE.md's "one home per fact" rules: `.ade/state.md` ≤ 25 lines; `DECISIONS.md` lines short and free of results; every ADR indexed; `todo.md` one step, done notes ≤ 500 chars; relative links resolve; accepted ADRs change only their status line or gain an appended `## Outcome`
- [x] Runs in `scripts/check.sh task` and `full`; a Docs row in `CONSTRAINTS.md`; 22 tests, each rule with a violation and a clean control, plus a run over the real docs
- [x] Environment (owner's ask): Homebrew `libpq` for `psql`/`pg_dump`; a local DB backup in `data/backups/` (git-ignored), restore tested into a scratch database; backup command and Studio in CLAUDE.md; the CONSTRAINTS coverage-scope note; reranker revision pin added to 5.1
- [x] Results table generated (owner's ask): `evals/report.py` renders the layer table in `evals/results/README.md` from the runs listed in `evals/results/rows.json` (hand-typed tables removed; numbers unchanged); `--check` runs in `scripts/check.sh` and has a CONSTRAINTS row; Docker build cache cleared (5.5 GB)
- Verify: `uv run pytest tests/test_docs_lint.py tests/test_report.py`; `uv run python scripts/docs_lint.py`; `uv run python -m evals.report --check`
- Files: `scripts/docs_lint.py`, `tests/test_docs_lint.py`, `evals/report.py`, `evals/results/rows.json`, `evals/results/README.md`, `tests/test_report.py`, `scripts/check.sh`, `CONSTRAINTS.md`, `CLAUDE.md`, `.gitignore`, `.ade/state.md`
- Skills: `agent-skills:constraint-driven-development` (a new enforced check), `agent-skills:test-driven-development`
- Depends on: 5.0 · Size: S
- Done 2026-11-28: lint clean on today's docs (54 relative links); the generated table reproduces the hand-typed numbers. Local DB backup 693 MB, restore matched every row count. Parallel 5.1 session shares this checkout: commit staged only these files.

### Task 5.1: BGE-reranker-v2-m3 spike (input length and latency)
- [x] Model checked against current docs (sentence-transformers `CrossEncoder`, already in the `embed` group, so no new dependency): max input vs. our 3,000-char chunks, score range on Korean text, licence, query-time hosting (step 7); the model revision pinned and recorded with every result, as BGE-M3's is (ADR 0028), so a model update can't silently move scores
- [x] `research/spikes/reranker.py` first builds and caches the candidate lists with the production code (`search_hybrid`, and `multi_query_search` for the rewrite pool; top 100 per sub-question, header + content) for the 27 spike questions, since saved eval results keep only ranks; then reranks the top 50 (and 100, reported): R@5, R@10, R@20 against the hybrid order; latency for 50 candidates on the M5 CPU and MPS at the full input length and shorter ones
- [x] `research/findings/reranker-spike.md`; ADR 0041 gains the input length (the longest that keeps the CPU p95 for 50 candidates ≤ 1.5 s); if none fits, the options (shorter input, a smaller model, an API reranker) go to the owner
- Why first: the riskiest unknowns (does it help on Korean tables, can 50 long pairs fit 1.5 s on a CPU) are settled before product code; these 27 questions pick only the input length, never the keep verdict
- Verify: the spike reruns from its cache; numbers in the findings note
- Files: `research/spikes/reranker.py` (+ results), `research/findings/reranker-spike.md`, `docs/adr/0041-*`
- Skills: `agent-skills:source-driven-development` (the model's API), `agent-skills:performance-optimization` (latency), `agent-skills:documentation-and-adrs`
- Depends on: 5.0 · Size: M
- Done 2026-11-28: no input length fits: 50 candidates at 256 tokens take p95 5.0 s on the M5 CPU (2.9 s MPS) against 1.5 s, and cuts of 512 or less drop the rewrite pool's R@5 by about 0.3. Surprise: even uncut, reranking lowers 2ps-rq's R@5 (−0.11, 5 better / 9 worse; it prefers overview prose to tables). Options went to the owner; ADR 0041's Outcome waits for checkpoint 5a.

### Checkpoint 5a: reranker picked
- [x] Spike numbers and the latency proxy shown to the owner (2026-11-28): no input length fit S5, so the owner chose an API reranker; Voyage rerank-3 with a fixed instruction, measured against Cohere Rerank 5 Pro on the 27 spike questions (`research/findings/reranker-api-options.md`, ADR 0043, doubt review done)

### Task 5.2: Rerank module and eval layer
- [x] `backend/search/rerank.py`: `rerank(query, hits, k, cutoff=None)` returns `RerankedHit`s (rerank score and rank, plus the hit's rank in the pool it was given) and, apart, the passages below the cutoff so callers can log what was dropped (SPEC §10.3); a `Reranker` protocol with a fake scorer for tests; a failure or timeout returns the pool order, flagged, never an error (ADR 0029). It sits outside `multi_query_search`, whose returned hits carry one sub-search's ranks, not the merged ones
- [x] `multi_query_search` moves from `evals/rewrite.py` to `backend/search/` with its own tests (step 6a needs it as product code; it returns each chunk's ranks from one sub-search, so the merged rank is recorded instead)
- [x] `evals.run --rerank` on the hybrid layer, with and without `--rewrites`: the reranker sees the original question text (earlier user turns + question, as now); recall@100 scored too; rerank latency timed apart from search latency; the result records the reranker id, the response's model, the instruction and depth
- [x] Tests with a fake reranker cover the new `evals/run.py` branch and `rerank.py` (the coverage floor counts `backend` and `evals`, integration tests excluded); tried with the real API on one company
- Verify: `uv run pytest tests/test_rerank.py tests/test_evals.py`; `uv run --group embed python -m evals.run --layer hybrid --rerank --periods --split --companies <one company>`
- Files: `backend/search/rerank.py`, `backend/search/` (multi-query merge), `evals/rewrite.py`, `evals/run.py`, `tests/test_rerank.py`, `tests/test_evals.py`
- [x] Voyage over HTTPS (ADR 0043): `VOYAGE_API_KEY`, the frozen instruction, a 2 s timeout and no retry on the request path; a fallback is flagged, logged and counted; the model id plus the response's `model` and `usage` recorded on every result
- Skills: `agent-skills:api-and-interface-design` (what `search_filings` will call), `agent-skills:source-driven-development` (Voyage's API), `agent-skills:observability-and-instrumentation` (fallback logging)
- Depends on: checkpoint 5a · Size: S
- Done 2026-11-28: `backend/search/rerank.py` (Voyage over `httpx`, reply checked, fallback flagged and logged as `rerank_fallback`), `backend/search/multi_query.py` (`MergedHit` with merged rank and per-query ranks; `evals.rewrite.rewritten_search` is now a thin adapter, behaviour unchanged), `evals.run --rerank [--rerank-depth 100]` (R@100, rerank latency apart, reranker settings and fallbacks recorded). Real API on 005930: 5 calls, 0 fallbacks, rerank p95 715 ms for 50 candidates.

### Task 5.3: The keep verdict and full rows
- [x] ADR 0041's rule run once: 3ps-rq against 2ps-rq on the 81 Korean questions (R@5, R@10); 3ps S1 and S3 reported; the verdict written into ADR 0041 before anything else is tuned
- [x] Rows 3, 3p, 3s, 3ps and 3ps-rq on the development set, paired against rows 2–2ps and 2ps-rq; depth 100 reported; English reported; S5 proxy read (rerank call p95, 50 candidates, API from this machine)
- [x] The paired result on the 54 Korean questions outside the spike reported beside the rule; if their R@5 mean is ≤ 0, keeping the reranker needs the owner's recorded reason (ADR 0043 decision 6)
- [x] Near-duplicates measured again on the reranked top 10 (carried from step 4, SPEC §15 item 6)
- Verify: `uv run python -m evals.compare <row 2ps-rq> <row 3ps-rq> --k 5 --language ko`; the same at `--k 10`
- Files: `evals/results/*`, `evals/results/README.md`, `docs/adr/0041-*`
- Skills: none beyond the `/build` pair
- Depends on: 5.2 · Size: S
- Done 2026-11-28: keep rule passed, reranker stays: 3ps-rq vs 2ps-rq R@5 +0.100 [+0.002, +0.205], R@10 +0.151; outside the spike R@5 +0.074; 3ps meets S1 and S3; depth 100 adds nothing; rerank p95 691 ms. Surprise: the first run fell back on 16 of 150 calls (rate limits); owner chose a rerun with eval-only retries (`--rerank-retries`), both in ADR 0041. Near-duplicates added to every run: 0 on `ps` rows.

### Task 5.4: Provisional score cutoff
- [x] Rerank scores of each answerable sub-question's expected sources, on rows 3ps and 3ps-rq: distributions saved
- [x] Cutoff = the highest that keeps an expected source above it for ≥ 95% of answerable sub-questions, set on each row; how far it moves between the rows reported; the 6 no-source development questions (3 ask for unfiled years) reported as description only
- [x] Marked provisional and tied to ADR 0043's instruction (changing it shifts scores): step 6a's probe set (30–40 questions) sets the final value and the refusal side
- Verify: `uv run pytest tests/test_rerank.py` (cutoff split); the eval prints the cutoff report
- Files: `backend/search/rerank.py`, `evals/run.py`, `evals/results/*`, `docs/adr/0041-*`
- Skills: `agent-skills:doubt-driven-development` (the cutoff feeds answer/refuse)
- Depends on: 5.3 · Size: S
- Done 2026-11-28: each reranked search saves its sources' ranks and scores; `evals.run --split --rerank` saves and prints `cutoff_report`; `rerank.PROVISIONAL_CUTOFF` 0.6679 (3ps-rq Korean; 3ps 0.6675; 0.6678 after checkpoint 5's rerun, scores move ~0.0002 run to run). Surprise (two doubt passes): read over every answerable sub-question no cutoff reaches 95% on 3ps, so it is set over sub-questions with a source in the top 5, misses counted apart; English sits lower (0.5735).

### Checkpoint 5
- [x] All tests, lint and `scripts/check.sh task` pass
- [x] Full eval run (development set) saved: rows 3, 3p, 3s, 3ps, 3ps-rq; keep verdict; S1, S3, S5 proxy read; English reported
- [x] `/review` run; `/code-simplify` on flagged files if needed (full test suite afterwards)
- [x] The owner approves; `step5/reranker` merged to `main`
- Owner approved checkpoint 5 (2026-11-28); merged to `main`.
- Skills: `/review` (`agent-skills:code-review-and-quality`), `/code-simplify` (`agent-skills:code-simplification`)

---

---

## Build step 6a: Plain pipeline (branch `step6a/pipeline`; done, merged to `main` 2026-12-02)

Planned 2026-11-28 (`/agent-skills:plan` with `planning-and-task-breakdown`), revised the same day after a fresh-context review (18 findings, all taken). The baseline the 6b agent must beat (ADR 0035): understand → one search per sub-question → generate with citations → verify, as an explicit LangGraph `StateGraph` with caps in code (ADR 0014). Order: decisions and pure code first; then the measurable pieces before any answer exists (query understanding, recall with resolved filters, the figure-to-chunk map); then the answer path; then the answer-level eval. The probe set and the notes set need the owner's time, not the code, so they run alongside (6a.2a, 6a.2b). ADRs are numbered when written. Every task that calls a model runs under the per-run spend cap from 6a.0 (enforced in 6a.1). A8's "first streamed step" waits for streaming in 6b; 6a reports full-answer latency.

```
6a.0 decisions ─ 6a.1 model layer ─┐
6a.2 resolvers ────────────────────┴─ CP A ─ 6a.3 understand ─ 6a.4 search ─ 6a.5 figure map ADR ─ CP B
   ─ 6a.6 get_financials ─ 6a.7 calculate ─ 6a.8 generate + graph ─ CP C
   ─ 6a.9 verify ─ 6a.10 memory + ask-back ─ 6a.11 pages (none) ─ CP D
   ─ 6a.12 judge ─ 6a.13 cutoff rule ADR ─ 6a.14 answer runner ─ CP E
   ─ 6a.15 get_facts stage A ─ 6a.16 Langfuse ─ checkpoint 6a
alongside (done 2026-11-30): 6a.2a probe format + probes · 6a.2b notes set
```

### Task 6a.0: Models, spending limit, memory store, traces (decisions)
- [x] ADR: model and fallback per role (understand, generate, verify, judge; the judge differs from the answer model, SPEC §12.3) with prices; the monthly API spending limit, a per-question cost cap and a per-eval-run cap (A9); fallback from another provider (a second key) or another Claude model (ADR 0029)
- [x] ADR: conversation memory store (in-memory, LangGraph's Postgres saver, or a table of our own; a Postgres choice means tables made by a migration with RLS on, ADR 0016) and Langfuse (cloud or self-hosted; what a trace may hold, since visitors' questions leave for a third party)
- [x] Dependencies added with the owner's OK (`langgraph`, `anthropic` into the main list, any second-provider SDK, checkpointer, `langfuse`), versions checked against current docs
- Why first: every later task calls a model, and the spending limit bounds every eval run
- Verify: docs lint + `uv sync`; `scripts/check.sh task`
- Files: `docs/adr/*` (two new), `docs/DECISIONS.md`, `pyproject.toml`, `uv.lock`
- Skills: `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (choosing a model), `agent-skills:source-driven-development` (LangGraph, Anthropic SDK, Langfuse), `agent-skills:security-and-hardening` (trace contents, data sent to providers), `claude-api`
- Depends on: checkpoint 5 · Size: S
- Done 2026-11-28: ADR 0044 (Haiku 5.5 answers, Sonnet 5.5 judges with no fallback, gpt-5-mini backs up the pipeline; ~$0.04 a question with thinking counted; $30 a month split Anthropic $25 / OpenAI $3 / Voyage $2) and ADR 0045 (checkpointer in memory in 6a, Postgres in a private schema in 6b; Langfuse Cloud Hobby). Doubt review: 18 findings, all taken (the first cost table left out thinking). Added `anthropic` (now main), `openai`, `langgraph`, `langfuse`.

### Task 6a.1: Model-call layer
- [x] `backend/llm/`: a call per role with a timeout under the per-question time cap, retries only on errors that can pass (rate limit, 5xx, dropped connection), then the role's fallback; Pydantic structured outputs, a schema failure is an error (SPEC §10.3)
- [x] Prompts in files, fixed part first (cache-friendly); untrusted text wrapped as data with `<`/`>` escaped; each call returns usage, cost, latency, model id, fallback used; a spend budget object stops a question or an eval run at its cap (6a.0)
- [x] A run record (git commit, prompt files' hash, model id per role, embedding model, reranker) for traces and eval results (SPEC §10.4, §12.5); fake-client tests cover retry, fallback, schema failure, timeout, budget stop
- Verify: `uv run pytest tests/test_llm.py`
- Files: `backend/llm/__init__.py`, `backend/llm/call.py`, `backend/llm/prompts.py`, `backend/llm/record.py`, `tests/test_llm.py` (also `backend/llm/settings.py`, ADR 0046)
- Skills: `claude-api`, `agent-skills:source-driven-development` (structured outputs in each SDK), `agent-skills:api-and-interface-design`, `agent-skills:security-and-hardening` (untrusted text), `agent-skills:observability-and-instrumentation`, `agent-skills:doubt-driven-development` (caps)
- Depends on: 6a.0 · Size: M
- Done 2026-11-29: `call(role, prompt, user, schema, budgets)` with fallback, stops and per-role counts; 81 tests on fakes and stand-in HTTP for both SDKs. Surprises: Anthropic's `parse` reads a refusal as a schema error; spend limits arrive as 429s; SDK retries can't hold a deadline (ADR 0046). Doubt review: 24 found, 14 fixed; the hard 60 s stop moves to 6a.8. Review 6a-A: auth stops drop the provider's text (it can echo the key).

### Task 6a.2: Company and period resolvers (pure code)
- [x] Alias list: every corpus company's names from `corpCode.xml` (Korean, English, stock code) plus nicknames (삼전, 하이닉스, NC = 엔씨소프트); an ambiguous name (LG, SK) returns candidates; a name outside the corpus returns "not covered"
- [x] Periods against the snapshot's "as of" date: 작년, 최근, 3분기, 상반기, FY and quarter labels, multi-year spans → corpus period labels; event questions → a date range; a period the corpus lacks is reported missing, never guessed
- [x] A test resolves the company and period words written in each development question to its gold `query`; mismatches listed, unit tests per rule
- Verify: `uv run pytest tests/test_resolve.py`
- Files: `backend/agent/resolve.py`, `backend/agent/aliases.json`, `tests/test_resolve.py`
- Skills: `agent-skills:api-and-interface-design` (the resolved form other nodes read)
- Depends on: checkpoint 5 (parallel with 6a.0–6a.1) · Size: M
- Done 2026-11-29: `find_companies`/`resolve_company` (covered / ambiguous / not covered; Korean particles checked, so LG전자 isn't LG) and `resolve_periods` (labels, or a date range for events; `missing` for what the corpus lacks; notes for defaults, Q4, H2). 91 of 94 non-follow-up dev questions match gold; the 3 left are gold judgement calls, listed in the test. Follow-ups wait for 6a.3's rewrite. 전년 is only a comparison base.
  Checkpoint 6a-A review fixes: a bare quarter or half takes the year named before it (else bare ones share the latest year); two-digit years, 3Q25/1H 2026, months; quarters, halves and months narrow event ranges; unreadable period words come back `unresolved`, not defaulted; pre-corpus years the 2023 report's earlier columns still show resolve to it; possessive particle match (was exponential); atomic, checked alias refresh. The dev-set test now checks `missing` exactly and found `par-003` (gold keeps its gap in prose; listed). 164 tests.

### Task 6a.2a: Probe set (alongside; owner's time)
- [x] Format: `evals/testset.py` accepts a `probe` set, a not-covered company marker, ambiguous-name candidates and out-of-range period labels (2026Q4, 2020FY; 2021–2022 resolve to the 2023 report's earlier columns, task 6a.2); ADR amending ADR 0031; the floor guard locks `evals/probes.jsonl`
- [x] Templates for 30–40 probes (SPEC §12.2: companies outside the corpus, uncovered periods, false premises, near-miss metrics, ambiguous names), with expected outcomes and a tuning/judging split marked per probe (6a.13), approved by the owner in a probes section of `evals/templates.md`
- [x] A fresh agent blind to the code and the development questions writes the probes; the owner checks every expected outcome; locked (`evals/README.md` change log)
- Verify: `uv run pytest tests/test_evals.py tests/test_floor_guard.py`; owner's check recorded
- Files: `evals/testset.py`, `evals/templates.md`, `evals/probes.jsonl`, `scripts/floor_guard.py`, `tests/test_floor_guard.py`
- Skills: `agent-skills:doubt-driven-development` (probe-set design), `agent-skills:api-and-interface-design` (test set format)
- Depends on: checkpoint 5 · Size: M
- Done 2026-11-30: `evals/probes.jsonl`, 40 probes in 20 matched pairs (each half: refuse 7, answer 7, partial 3, clarify 3; 3 English), 26 companies, every quote found; format and split in ADR 0047. Template doubt review (10 findings, all taken): controls and a covered-but-absent kind added, subsidiaries not "uncovered", matched pairs, the split binds every probe-driven change. Surprise: Q3 reports print last year's quarter-end cash and equity; resolver gaps (작년 3분기, 10년 전) moved to 6a.3.

### Task 6a.2b: Notes diagnostic set (alongside; owner's time)
- [x] 12–15 notes questions, half numbers and half prose (ADR 0037), templates approved by the owner in a notes section of `evals/templates.md`, written blind by a fresh agent in the test set format, its own file beside the locked set
- [x] The owner checks every answer; locked like the probes
- Verify: `uv run pytest tests/test_evals.py`
- Files: `evals/templates.md`, `evals/notes_set.jsonl`, `scripts/floor_guard.py`, `evals/README.md`
- Skills: `agent-skills:doubt-driven-development` (scoring design)
- Depends on: 6a.2a (format) · Size: S
- Done 2026-11-30: `evals/notes_set.jsonl`, 15 questions (10 numbers, 5 prose) across 13 companies, 4 on the 별도 basis, every number off the statement face and every quote found. The stage B rule was set before any run (owner: at least 2 more number questions right and cited, no losses on prose or the locked set's notes questions); `get_facts` is frozen before scoring; loose citations counted apart.

### Checkpoint 6a-A: foundations
- [x] Decisions in; model-call layer and resolvers tested; the owner approves before the pipeline is built
- Done 2026-11-29: `/review` (two fresh-context reviewers): 6a.1 approved, 6a.2 changes requested; fixes in 0edd20b. Owner approved.

### Task 6a.3: Understand node
- [x] One structured call returns the query form: standalone question (thread history), companies and periods as written, basis, metric, intent (lookup / comparison / trend / out of scope), language, optional section, 1–3 report-term queries; the resolvers turn it into corp codes and period labels or a date range
- [x] Outcome in code: proceed, ask back (ambiguous company, with options) or refuse (not covered, out of scope), each with its reason
- [x] `evals.understand`: company / period / basis accuracy against the gold `query`, ask-back and refuse decisions, cost; on the development set, and the probe set (A6); saved to `evals/results/`
- [x] Resolver fixes found by 6a.2a: last year's Q1/H1/Q3 flows read from this year's report for that quarter (balances stay missing except cash and equity; owner, 2026-11-30); "10년 전" read as a year, not the latest report; 현대 stays a group name (owner). Probe-driven changes use the probes' tuning half only (ADR 0047)
- Watch (6a.2a review, left for this task): the owner approved the probes' outcomes from a summary, not their gold `query` lines; when `evals.understand` first runs on the probes, a mismatch may be a gold error (fix through the change log, owner's OK; e.g. `pr-e3-j` lacks the "other 현대 companies not covered" option `pr-e1-t` has). Last year's Q3 flows vs balances depends on the item asked, so the period resolver alone can't decide it
- Verify: `uv run pytest tests/test_understand.py`; `uv run python -m evals.understand`
- Files: `backend/agent/understand.py`, `backend/agent/prompts/understand.md`, `evals/understand.py`, `tests/test_understand.py`
- Skills: `langchain-build-agent` (with the ADR 0014 override), `agent-skills:api-and-interface-design`, `agent-skills:security-and-hardening` (visitor text as data)
- Depends on: checkpoint 6a-A · Size: M
- Done 2026-11-30: `understand()` = one Haiku call + pure `interpret()` (proceed / ask back / refuse, reasons in code); single-turn questions resolve from their own words. A6 (143 questions, $0.017): company 1.00, period 0.97 dev / 0.95 probes, basis 0.89 / 0.93, decisions and ask-backs right; every miss left is a gold call (listed in `evals/results/README.md`). Resolver: `prior_year_columns`, N년 전. Doubt review: 8 found, 5 fixed (N년 전통, slow regex on long input, empty rewrites, made-up names).
  Checkpoint 6a-B review fixes: every company name must be written by the visitor (question, or history for a follow-up), so the model can't pick one and the LG in LG화학 isn't a group; "N년 전" takes only particles or a stop after 전 (전체, 전략, 전환 were read as years ago, a regression), unread forms (삼 년 전, 두 해 전) ask back; question and the latest 6 turns cut before the model; eval prints errors. The old run's forms re-interpreted: 0 of 143 outcomes change.

### Task 6a.4: Search node with resolved filters
- [x] One search per resolved company × period over the report-term queries and the question, reranked against the question, top 5 with the provisional cutoff; each passage carries a source id (`rcept_no`, chunk index) and its scores; passages under the cutoff logged as dropped
- [x] Recall row with the pipeline's own resolved filters and rewrites beside the 3ps-rq ceiling, the outer RRF merge read again on this pool (ADR 0038's note); rows in `evals/results/rows.json`
- [x] Voyage rate limits on the request path settled with the owner (pacing, one retry or a higher tier), tested with a fake reranker; reranker fallbacks counted
- Verify: `uv run pytest tests/test_retrieve.py tests/test_resolved_eval.py`; `uv run --group embed python -m evals.run --layer hybrid --resolved --rerank`
- Files: `backend/agent/retrieve.py`, `evals/run.py`, `evals/results/rows.json`, `tests/test_retrieve.py` (also `evals/resolved.py`, `tests/test_resolved_eval.py`, `backend/search/rerank.py`, ADR 0048)
- Skills: `agent-skills:api-and-interface-design` (the `search_filings` shape 6b reuses), `agent-skills:source-driven-development` (Voyage limits)
- Depends on: 6a.3 · Size: M
- Done 2026-11-30: `search_filings` + `retrieve` (top 5, provisional cutoff, source ids, drops logged, ≤ 6 searches); `--resolved` eval. Row 6a-rr vs 3ps-rq: R@5 −0.003, R@10 −0.053 [−0.103, −0.016] (6 worse: 2 gold period calls, 4 short queries). Owner chose one retry inside 2 s (ADR 0048): 23 of 149 calls served by it, 2 fell back (was 10).
- Surprise: the understand node's queries are fewer and shorter than task 4.9's rewrites; basis filters only when written (별도-only companies).
  Checkpoint 6a-B review fixes: a retry that ends in a malformed or miscounted reply is counted as retried (ADR 0048 decision 3); `--resolved` refuses a rerank depth other than the node's and records the node's settings only when reranked; a test that `retrieve` passes `base` to every search.

### Task 6a.5: Number citations ADR and figure map
- [x] ADR: a figure (from `get_financials` or an XBRL fact) maps to the statement or note table chunk that shows it (value at the table's unit, period check, labels; ADR 0035, ADR 0037 item 9); no match → statement section + filing link, marked as DART data, counted apart for A1
- [x] Measured before it stands: hit rate on the development set's expected `figures`; doubt review findings in the ADR
- Verify: `uv run pytest tests/test_figure_map.py`; `uv run pytest -m integration tests/test_figure_map.py`
- Files: `docs/adr/*` (new), `docs/DECISIONS.md`, `backend/agent/figure_map.py`, `tests/test_figure_map.py`
- Skills: `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (number citations)
- Depends on: checkpoint 6a-A · Size: M
- Done 2026-11-30: ADR 0049 (proposed): cite the statement cell on exact label, value at the table's unit, current-period column; else section + DART data. 68/68 dev figures, 99.65% of corpus statement figures; wrong-amount controls ≤ 0.2%. Also `evals/figure_map.py`. Doubt review: 7 findings, all taken (labels gated, cell in the citation, CIS table, titles fail closed).
- For 6a.6: 별도 figures and prior-year quarter columns have no `financials` row (num-008, rq-001).
  Checkpoint 6a-B review fixes: each figure has its own source id (cell `#chunk:rNcM`, or `#finN:kind` for a fallback) beside the chunk id, plus the printed value, unit and a fallback reason; `map_figures` maps several filings, reading each once, and refuses cross-filing figures; figures carry `line_no` and `account_id`; annual income test; dead title exclusion removed. Rerun: same numbers.

### Checkpoint 6a-B: measured before answering
- [x] Query-understanding accuracy, recall with resolved filters and the figure map's hit rate read with the owner; approval before the answer path
- Approved 2026-11-30 by the owner, with ADR 0049, after `/review` (6a.4 passed; 6a.3 and 6a.5 had 2 required findings each, all fixed in the review-fix commit). The quarter-label question it left open was settled in 6a.6 (`PeriodResolution.asked`).

### Task 6a.6: get_financials
- [x] `get_financials(companies, periods, accounts, basis)`: several companies and periods per call, accounts by XBRL `account_id` first, `CIS` when there's no `IS`, banks' own accounts, Q4 = FY − Q3, one unit; each figure carries a source id through 6a.5's map
- [x] Integration tests on the financials table for each rule
- Verify: `uv run pytest tests/test_financials_tool.py`; `uv run pytest -m integration tests/test_financials_tool.py`
- Files: `backend/agent/financials.py`, `tests/test_financials_tool.py`
- Skills: `agent-skills:api-and-interface-design` (tool shape 6b reuses), `supabase`, `supabase-postgres-best-practices` (queries)
- Depends on: checkpoint 6a-B · Size: S
- Done 2026-11-30: 24-account catalog keyed by XBRL ids; Q2 from the half-year report, Q4 and H2 derived with both inputs cited; misses come back with a reason (a bank's revenue points to 순이자이익). New `PeriodResolution.asked`: structured figures keep no prior-year columns, so the tool takes 2025Q3, not the 2026Q3 report. 57 tests; every company's 2025FY core lines found. For 6a.7: share the Q4 op.

### Task 6a.7: calculate
- [x] `calculate(op, inputs)` (ADR 0042): sum, difference, ratio, percent change, CAGR, Q4 = FY − Q3, exact decimals, explicit units; inputs must be figures with source ids (an unknown id is rejected); returns result, formula and input ids
- [x] Unit conversion is explicit: inputs in 억 / 백만 / 천원 are converted to 원 by a named step in the formula, never by the model; tests include 3-step chains (e.g. margin change between two years from four figures) and mixed-unit inputs (FinQA: accuracy falls to 22.78 past 2 steps and 43.88 with constants; `research/findings/agentic-rag-references.md`)
- Verify: `uv run pytest tests/test_calculate.py`
- Files: `backend/agent/calculate.py`, `tests/test_calculate.py`
- Skills: `agent-skills:api-and-interface-design`, `agent-skills:doubt-driven-development` (number logic)
- Depends on: 6a.6 · Size: S
- Done 2026-11-30: `calculate` + a `Ledger` (unknown ids refused, results chain as `calc:N`, ≤ 4 steps); `get_financials` derives Q4/Q2/H2 through it. ADR 0050 (proposed): figures carry kind and basis; like with like; sign changes refused with 흑자전환/적자전환/자본잠식; half-up `rounded()`. Two doubt cycles: 10 + 5 findings, 12 fixed, 3 accepted. 99 tests. For 6a.8: text figures need kind and basis.
  Checkpoint 6a-C review fixes: one `derive_period` (and `Ledger.derive`) works out Q2, Q4 and H2 for both `get_financials` and generation, so the op rule lives once; the result is that period, `three_month` for Q2/Q4 and a new `six_month` for H2 (was labelled 3개월, and a per-share Q4 lost its kind), so H2 vs H2 growth now works. Like with like now means the same number of months, not the same label: quarter on quarter (Q3 → Q4) and H1 → H2 are allowed (ADR 0050 decision 2).

### Task 6a.8: Generate with citations; the graph runs end to end
- [x] Generation in the question's language citing source ids only, figures from `get_financials` for number intents and derived figures from `calculate`; code renders each citation (section path + DART viewer link, ADR 0021, 0042); an unknown id drops its claim
- [x] Near-miss id formats (brackets, spacing, full-width marks, ranges) are repaired to a known id before the unknown-id rule runs; both counts (repaired, dropped) logged on the run's state (RAGFlow needs about seven repair patterns, `research/findings/agentic-rag-references.md`)
- [x] `StateGraph` understand → search (+ financials) → generate, with time and cost caps per question in code (the graph cancels a question at its 60 s cap: a model call's timeout is per httpx phase, not a total, ADR 0046); CLI: `uv run --group embed python -m backend.agent "<question>"`
- [x] Graph tests with fake model calls and a fake search; three development questions answered and read by hand
- Verify: `uv run pytest tests/test_graph.py tests/test_generate.py`
- Files: `backend/agent/generate.py`, `backend/agent/citations.py`, `backend/agent/graph.py`, `backend/agent/__main__.py`, `tests/test_graph.py`, `tests/test_generate.py`
- Skills: `langchain-build-agent` (with the ADR 0014 override), `agent-skills:source-driven-development` (LangGraph), `agent-skills:security-and-hardening` (filing text in prompts)
- Depends on: 6a.4, 6a.7 · Size: M
- Done 2026-11-30: `citations` (7 repair shapes, DART links), `generate` (claims cite ids; numbers not printed come from named `calculate` calls written in as `[[c1]]`; drops kept with reasons), graph with a $0.15 / 60 s budget and a worker-thread hard stop. Hand run: num-001, num-002 right at under $0.002 each; text-001 honestly partial (gold section not retrieved). 106 new tests.
  Checkpoint 6a-C review fixes: any other failure (a database error, a bug) comes back as an `internal_error` result with nothing of the error shown, logged with its type; model-written claims and missing lines with markup (links, images, HTML, URLs, `[1]`-style marks) are dropped, so the page can't show a link the filings never gave. Hand run (8 questions, $0.007): period notes were English in Korean answers, now each has a Korean wording (`Note(en, ko)`); refusals and ask-backs pick 은/는 from the name as read.

### Checkpoint 6a-C: first answers
- [x] All tests pass; the owner reads a handful of CLI answers before verification is added
- Approved 2026-11-30 by the owner, with ADR 0050, after `/review` (2 required and 2 consider findings fixed, quarter-on-quarter growth allowed) and a hand run of 8 questions (English notes and the 은(는) particle fixed).

### Task 6a.9: Verify node and the outcome
- [x] ADR before the code: the claim check and the number check below, with the tolerance; doubt review findings in it
- [x] Each claim checked the ALCE way (structured call): its cited ids together must support it (recall), and each id must be needed (precision); at most 3 ids per claim; an unneeded id is dropped, not the claim (`research/findings/agentic-rag-references.md`)
- [x] Each number compared on value, unit, sign and period against the structured financials, with a tolerance written in the ADR before the first run; each derived figure recomputed with `calculate`; unit errors and sign errors recorded as their own classes
- [x] Answer (all supported), partial (supported claims plus what's missing) or refuse (nothing supported); every drop (cutoff, verification) recorded with its reason on the run's state
- [x] Tests cover the three outcomes, a wrong number, a wrong unit, a flipped sign, an unneeded citation dropped while its claim stays, and a two-company question with one company missing (partial)
- Watch (6a.2b review): a percentage may be printed as a fraction (`nt-nn4`: answer 23.18 %, filing 0.2318); decide whether the number check treats them as equal
- Verify: `uv run pytest tests/test_verify.py`
- Files: `docs/adr/*` (new), `docs/DECISIONS.md`, `backend/agent/verify.py`, `backend/agent/prompts/verify.md`, `backend/agent/graph.py`, `tests/test_verify.py`
- Skills: `langchain-build-agent` (with the ADR 0014 override), `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (answer/partial/refuse and number-check logic), `agent-skills:security-and-hardening` (filing text in prompts)
- Depends on: checkpoint 6a-C · Size: M
- Done 2026-12-01: ADR 0051 (proposed). `verify` after generate: numbers checked in code against cited figures and calculations (rounding capped at 0.5 % / 0.05 %p; period, kind, sign per amount), calculations rerun, one Haiku call for support and unneeded ids, uncovered companies stated; drops by stage. 70 tests. Doubt review: 12 found, 10 taken. Hand run of 13 dev questions: two false drops fixed (month ranges, calculation shown without basis).

### Task 6a.10: Conversation memory and ask-back
- [x] The checkpointer from 6a.0 with a `thread_id` (Postgres: tables by a migration the owner approves, RLS on, pgTAP test); follow-ups ("그 전 해는?") become standalone through understand
- [x] Ask-back pauses the graph with a LangGraph `interrupt` and resumes from the same point with the user's choice
- [x] Tests replay the development set's follow-up turns and its clarify question with fake model calls
- Watch (6a.9): the graph state now also holds `evidence` (a `Registry` and a `Ledger`, plain classes) and `drops`; check the checkpointer serialises them on a resume, or keep them out of the checkpointed state
- Verify: `uv run pytest tests/test_memory.py` (and `supabase test db` if a migration lands)
- Files: `backend/memory/checkpointer.py`, `backend/agent/graph.py`, `tests/test_memory.py`, `supabase/migrations/*` (if Postgres)
- Skills: `langchain-build-agent` (with the ADR 0014 override), `agent-skills:source-driven-development` (checkpointer, `interrupt`), `supabase`, `supabase-postgres-best-practices` (if Postgres)
- Depends on: 6a.9 · Size: M
- Done 2026-12-01: threads via `answer_question(..., thread_id=)` and `deps.memory` (in memory; serializer allows only `Turn`); the latest 6 turns kept; ask-back pauses on `interrupt` and the next message resumes it. Watch item: `Evidence` won't serialise, so a turn's working objects sit in `UntrackedValue` channels; a checkpoint holds question, turns, pending ask. Surprise: English ask-backs listed Korean names, so "LG Chem" was never in the thread; options add the English name. 22 tests.

### Task 6a.11: Page in citations where reliable (ADR 0025)
- [x] Threshold for per-page page breaks set by checking sample filings on both sides of it against DART's viewer
- [x] Per-filing flag by migration: dropped by the owner (2026-12-01, ADR 0052). No filing qualifies, so no migration, backfill or flag; citations show no page
- Verify: `supabase test db`; `uv run pytest tests/test_citations.py`
- Files: `supabase/migrations/*`, `supabase/tests/*`, `backend/ingest/store.py`, `backend/agent/citations.py`, `tests/test_citations.py`
- Skills: `supabase`, `supabase-postgres-best-practices`, `agent-skills:doubt-driven-development` (schema change)
- Depends on: 6a.8 · Size: S
- Done 2026-12-01: DART's viewer shows no pages, and in 4 filings' PDFs our page N was never printed page N (0 of 98 matched passages); the gap grows through each document, even in the densest-break filing (162 breaks, 229 printed pages). The owner chose no page in citations (ADR 0052): no migration, a test guards it. Finding: `research/findings/page-numbers.md`.

### Checkpoint 6a-D: the pipeline complete
- [x] All tests pass; answer, partial, refuse and ask-back each shown on development questions; the owner approves before the answer-level eval (approved by the owner 2026-12-01)
- [x] ADR 0051 (verify) accepted or changed by the owner (accepted 2026-12-01); the generate carry list in `.ade/state.md` fixed or moved to a task
- `/review` 2026-12-01: verify ignored a direction word after the amount ("42조원 감소" kept for a rise) and English periods after it; fixed in ADR 0053 (proposed, the owner accepts it with this checkpoint), with tests for 4 checks no test guarded and the graph docstring corrected.
- Carry list fixed 2026-12-01 (ADR 0053 accepted): code rewrites raw 원/백만원 amounts, says a doubled comparison once, orders citation marks, signs a change by its periods (`trend`: 2024 − 2025 = +2.87조 had been dropped as a rise); prompt rules for uncited amounts and margin vs profit. Hand run: 7 of 7 right.

### Task 6a.12: AI judge
- [x] Own judge prompt on the judge model: claim supported by its passage (A2) and text-answer correctness against the gold answer; structured verdicts with reasons, under the run spend cap
- Doubt review (2026-12-01), 10 found. Taken: score generate's claims before verify (survivors alone leave no unsupported class), seeded random draw skipping English duplicates, batch 2 decides after any prompt change, kappa interval from resampling answers, minority-class floor (5), as-of date in the correctness input, incomplete runs flagged. A fact-check of batch 1 against the raw filings (2026-12-01) found only 2 unsupported claims and no unneeded citations in batch 1, so each answer gets a swapped-source and an extra-source control claim with a known answer, unmarked on the sheet. Batch 1 (agent-scored at the owner's choice; the human check stays at step 9): support pass, correctness inconclusive, real-claim support unreadable; the rounding rule was clarified after it. Rule set before batch 2's results: batch 2 decides where each family has 5+ in its rarer class, else batches 1+2 pooled. Left to 6a.14: refusals counted wrong in correctness, unscored items in the headline, number questions judged and auto-checked apart.
- [x] Checked on more than 10 hand-scored answers before use (scored by blind agents instead, ADR 0054; the count fixed before scoring), reporting Cohen's kappa beside percent agreement, for support (recall-type) and needed-citation (precision-type) verdicts apart; expect the second to agree less (ALCE: kappa 0.70 vs 0.53, `research/findings/agentic-rag-references.md`); Ragas or DeepEval only if they beat it (SPEC §3)
- Verify: `uv run pytest tests/test_judge.py`
- Files: `evals/judge.py`, `evals/prompts/judge.md`, `tests/test_judge.py`
- Skills: `claude-api`, `agent-skills:doubt-driven-development` (eval and scoring design)
- Depends on: checkpoint 6a-D · Size: S
- Done 2026-12-01: `evals.judge` (support and correctness calls on Sonnet, agreement report, collect/check) and ADR 0054. Scored by blind Opus agents at the owner's choice, not by hand; human check at step 9. Pooled 24 answers: support kappa 0.92, correctness 0.80, both past the bar; on real claims alone 0.49 (2–3 failures per side). Cross-model review skipped (owner).

### Task 6a.13: Score cutoff rule, fixed before any probe run
- [x] ADR: how the final reranker cutoff and its refusal side are set (one value or per language, task 5.4's English finding), on the probes' tuning half plus the development set's answerable side, judged on the judging half only (no tuning on what A3 is scored on, ADR 0041 finding 3); the evidence-check rule 6b uses; doubt review findings in it
- Watch (6a.2a review): the probe halves share names (현대 in `e1-t`/`e3-j`, LG in `e1-j`/`e3-t`), so probe-driven fixes must be general rules, never name-specific entries; read the judging half's ask-back rate as optimistic
- Recheck (6a.8 hand run): `text-001` came back partial because only 2 passages cleared the provisional cutoff and the gold section (II. 사업의 내용 > 5. 위험관리 및 파생거래) never reached generation; see whether it was below the cutoff (the new rule may fix it) or never retrieved (then it's 6b's evidence check and section tools)
- Verify: docs lint; `uv run pytest tests/test_cutoff.py`
- Files: `docs/adr/*` (new), `docs/DECISIONS.md`, `evals/rerank_eval.py`, `tests/test_cutoff.py`
- Skills: `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (the cutoff feeds refuse)
- Depends on: 6a.12, 6a.2a · Size: S
- Done 2026-12-01: ADR 0055 (95% of answerable searches less 0.001, lowered if it alone empties over 5% of answerable questions; English by the reranked text's language, the lowest of three values; refusal side read only); `evals.rerank_eval` applies it, `evals.run --set probe --half`. Doubt review: 12 + 7 findings, all taken. text-001's gold passage sat 0.0013 under the old cutoff, not a search miss.

### Task 6a.14: Answer-level eval runner
- [x] `evals.answer` on the development set and the probes (follow-ups replay their turns; an ask-back is scored as clarify against `clarify_options`): outcome vs. expected, number check against `figures` after unit normalisation (A5), citations in stored chunks (A1, unmatched figures apart), gap statement against `missing` on partials, judge scores, cost, latency, fallback and reranker-fallback counts, drops by stage and class from `Result.drops` (ADR 0051), run record
- [x] An oracle-evidence run: the same questions answered from their gold sources' chunks and figures instead of search, so each miss is split into search vs. generation or verification, including the cause of each false refusal (A4) (FinanceBench: 50% with retrieval vs. 85% with the gold evidence, `research/findings/agentic-rag-references.md`)
- [x] The confidently-wrong rate (an answer given with a wrong figure or unsupported claim) reported as its own headline number, apart from refusals and partials
- [x] Rates with Wilson intervals by outcome and type, paired comparison between two answer runs, results saved under the run spend cap with progress logged; the cutoff set by 6a.13's rule
- Note (6a.9): `backend/agent/verify.py` already reads amounts with units (`read_amounts`) and matches them within display rounding (`matches`); reuse them for A5 where gold `figures` fit, rather than a second parser
- Verify: `uv run pytest tests/test_answer_eval.py`; a 10-question run, whose measured cost per question resets the caps in `backend/llm/settings.py` (ADR 0044's estimates; no question can run in 6a.1)
- Files: `evals/answer.py`, `evals/scoring.py`, `evals/compare.py`, `tests/test_answer_eval.py`, `backend/search/rerank.py`
- Skills: `agent-skills:api-and-interface-design` (result format), `agent-skills:doubt-driven-development` (outcome scoring), `agent-skills:observability-and-instrumentation` (unattended runs)
- Depends on: 6a.13 · Size: M
- Done 2026-12-01: cutoffs 0.6666 ko / 0.649 en (ADR 0055 Outcome; text-001 kept); `evals.answer` (+ `--oracle`, `split`), `compare --metric`. 10 questions: $0.0016 a question + $0.0065 judge, so caps reset to $0.04 / $3 (ADR 0044 Outcome). Doubt review: 18 found, 12 fixed (errors count as misses, provider stop ends a run, A5 false matches), 6 written down as limits. Oracle: text-001 is generate's over-listed gaps, not search.

### Checkpoint 6a-E: answer eval works
- [x] A small answer run read with the owner (outcomes, number checks, judge verdicts look right) before the full runs
- Approved 2026-12-01 on run 191422: the checks read right (3 misses all real; judge caught text-001's wrong "not found"). Fixed: un-001's refusal came in English (the model's reason in the wrong language now gets the default). For checkpoint 6a's full run: generate's over-listed gaps (text-001), a verify drop making my-004 partial, table-cell citations missing the report name (rq-002).

### Task 6a.15: XBRL notes facts, stage A
- [x] `get_facts(company, period, query, basis)` prototype reading the cached XBRL ZIPs, cited through 6a.5's map (no migration)
- [x] The pipeline scored with and without it on the notes set (6a.2b) and the locked set's notes questions; the paired outcomes go to the owner for the stage B call at checkpoint 6a (ADR 0037); no gain → dropped and noted for the write-up
- Watch (6a.2b review): `nt-nn10`'s value is 1 (백만원), easy to match by chance, so it shouldn't decide the call; the +2-of-10 rule is a low bar (2 wins, 0 losses happens by luck about 1 time in 4): fine for go/no-go, not proof the feature works
- Verify: `uv run pytest tests/test_facts.py`; paired runs saved in `evals/results/`
- Files: `backend/agent/facts.py`, `backend/agent/graph.py`, `tests/test_facts.py`
- Skills: `agent-skills:source-driven-development` (XBRL formats), `agent-skills:doubt-driven-development` (scoring), `agent-skills:api-and-interface-design` (tool shape)
- Depends on: checkpoint 6a-E, 6a.2b · Size: M
- Done 2026-12-01: `backend/agent/facts.py`, wired into search for figure questions and `evals.answer --facts`. Two paired runs: only nt-nn4 won both times (cell-cited); cmp-005 turned confidently wrong in both facts runs; no loose citations; stage B rule not met (`evals/results/README.md`). Doubt review: 2 cycles, ~15 findings, most fixed, the rest limits; cross-model skipped by the owner.

### Task 6a.16: Langfuse traces
- [x] A trace per question: every node, model call, cost, latency and the run record; nothing the 6a.0 ADR excludes (no keys); traces checked for cache hits on the fixed prompt parts
- Verify: `uv run pytest tests/test_tracing.py`
- Files: `backend/tracing.py` (beside both layers: `backend/llm/call.py` traces each call), `backend/agent/graph.py`, `backend/agent/__main__.py`, `tests/conftest.py`, `tests/test_tracing.py`
- Skills: `langfuse`, `agent-skills:observability-and-instrumentation`, `agent-skills:source-driven-development` (Langfuse), `agent-skills:security-and-hardening` (trace contents)
- Depends on: checkpoint 6a-E · Size: S
- Done 2026-12-02: `answer-question` root, a span per node, a `call-<role>` generation per model call (errors by type name only); the suite forces tracing off. 21 tests. Real traces: 9 units a question; the next question reads every fixed prompt part from cache (understand: 2,989 cached, 32 not).
  Surprise: the Anthropic SDK emits its own span per request, which Langfuse exported by default (each call's cost twice, plus account ids); only our observations are exported now.

### Task 6a.17: A5 scorer reads figures written in English (checkpoint 6a fix)
- [x] English answers' won amounts without a scale word or with KRW after them, shares with share-class words, and headcounts named in English count as gold figures; English questions only, so Korean scoring is unchanged; verify's reader untouched
- Verify: `uv run pytest tests/test_answer_eval.py`; old and new scorer agree on every Korean answer in the checkpoint runs
- Files: `evals/answer.py`, `tests/test_answer_eval.py`
- Skills: `agent-skills:doubt-driven-development` (number-check logic), `agent-skills:test-driven-development`
- Done 2026-12-02: rescored A5 0.51 → 0.54 (normal run), 0.59 → 0.63 (oracle); only my-001-en, ev-001-en, ev-003-en, pr-c1-t move. Doubt review: 2 cycles, ~30 findings, the realistic ones fixed (shares after verbs, month-like verbs, a per-share tag leaking to the next amount); limits kept: scaled share counts, counts after the noun, year-like counts, bold numbers. Verify's own reader also misses bare "N won" in English claims (not changed here).

### Task 6a.18: "Asked but not found" apart from caveats (checkpoint 6a fix)
- [x] Generate's structured output splits its gap list in two: `missing` (a part of the question that the evidence doesn't answer; makes the answer partial) and `notes` (a caveat shown to the reader; never changes the outcome); prompt, schema, rule, rendering and tests updated
- [x] Verify's own drops still add the "some statements could not be confirmed" missing line; code-known gaps (periods, figures not found, skipped searches) stay missing
- [x] Doubt review on the rule change, findings in the done note (cross-model step only if the owner wants one)
- Verify: `uv run pytest tests/test_generate.py tests/test_verify.py tests/test_graph.py`; answer and oracle runs against 2026-12-02's (`evals.compare --metric outcome|correct|number`)
- Files: `backend/agent/generate.py`, `backend/agent/verify.py`, `backend/agent/prompts/generate.md`, `backend/agent/graph.py`, `evals/answer.py`, tests
- Skills: `agent-skills:incremental-implementation`, `agent-skills:test-driven-development`, `agent-skills:doubt-driven-development` (answer/partial/refuse logic)
- Depends on: 6a.17 · Size: S
- Done 2026-12-02: `Draft.notes` → `Answer.caveats`, shown under 참고:/Note:, never the outcome (ADR 0056). Doubt review, 12 found; fixed: a note stands only beside kept claims and states no amount they don't, a prompt test for asked-but-missing reasons, labelled notes, dropped notes recorded, lines folded, cap after filtering; `gap_in_notes` counts gaps filed as notes. Limits: uncited notes without amounts, note language. Scores with 6a.19. Cross-model offered to the owner.

### Task 6a.19: Number answers lead with the asked figure; verify reads English won (checkpoint 6a fix)
- [x] Generate prompt rule: the asked figure first, in the asked unit and period, before any background figure
- [x] Verify's number reader reads English won amounts with no scale word or with KRW after them ("995 won", "53,453,142,300 KRW", "1.8 trillion KRW"), sharing task 6a.17's pattern with `evals/answer.py` rather than a copy; tests
- Verify: `uv run pytest tests/test_verify.py tests/test_answer_eval.py`; the same eval runs as 6a.18
- Files: `backend/agent/prompts/generate.md`, `backend/agent/verify.py`, `evals/answer.py`, tests
- Skills: `agent-skills:incremental-implementation`, `agent-skills:test-driven-development`, `agent-skills:doubt-driven-development` (number-check logic)
- Depends on: 6a.18 · Size: S
- Done 2026-12-02: `read_english_won` in verify, imported by the A5 scorer (same scores on 286 saved answers). Doubt review, 8 found; fixed: per-share wordings, Unicode minus, exchange rates, notes within rounding. 6a.18+19 runs: outcome 0.59 → 0.66 (paired +0.07, above 0), expected answers → partial 40 → 31, A4 0.145 → 0.128, A5 0.54 → 0.57; oracle A5 0.63 → 0.59, latency p50 8.8 → 10.1 s (`evals/results/README.md`).

### Task 6a.20: Answer targets confirmed: A5 on asked figures, A6 basis where gold states one (checkpoint 6a decision)
- [x] `evals/context_figures.json`: the gold figures each question didn't ask for, under a rule written in the file, held-out questions labelled now; locked question files unchanged (owner's choice); change log row in `evals/README.md`
- [x] A5 scores the asked figures; `numbers_all` (every gold figure) reported beside it; the file is validated on load (every id a question, every label a gold figure, one figure stays asked)
- [x] A6 basis scored where gold states one; `basis_strict` reported beside it
- [x] `evals.answer rescore` and `evals.understand rescore` recompute saved runs from their recorded misses and resolved basis; tests
- [x] ADR 0057 (amends 0034), SPEC §2 targets: A1–A6 kept, A8 gated from step 7, A9 pipeline p95 ≤ $0.01, held-out reported
- Verify: `uv run pytest tests/test_answer_eval.py tests/test_understand.py`; rescored runs in `evals/results/`
- Files: `evals/context_figures.json`, `evals/answer.py`, `evals/understand.py`, `evals/README.md`, `SPEC.md`, ADR 0057, tests
- Skills: `agent-skills:incremental-implementation`, `agent-skills:test-driven-development`, `agent-skills:doubt-driven-development` (eval and scoring design), `agent-skills:documentation-and-adrs`
- Depends on: 6a.19 · Size: S
- Done 2026-12-02: A5 on asked figures 0.62 (all figures 0.57), oracle 0.65 (0.59), on the 6a.18–19 runs' development and probe questions; A6 basis 0.99 (strict 0.90). Doubt review of the labels, 12 found; fixed: ev-006, pr-k2-t, qu-002, rq-007 and text-002 reverted to asked, the rule narrowed, held-out labelled. Kept as a trade-off: a computed percentage is easier to match by chance than its inputs.

### Task 6a.21: XBRL facts stage B not taken (checkpoint 6a decision)
- [x] ADR 0037 Outcome and status: stage B not taken (owner, 2026-12-02); no `xbrl_facts` table or ingest
- [x] DART XBRL libraries checked first (`research/findings/xbrl-libraries.md`): none lowers stage B's cost
- [x] `backend/agent/facts.py` kept, wired to nothing, to reproduce stage A (`evals.answer --facts`); its tests stay (deleting them would trip the floor guard)
- Verify: `uv run python scripts/docs_lint.py`
- Files: ADR 0037, `docs/DECISIONS.md`, `tasks/plan.md`, `backend/agent/facts.py`, `backend/agent/graph.py` (comments), the findings note
- Skills: `agent-skills:documentation-and-adrs`
- Depends on: 6a.15 · Size: XS
- Done 2026-12-02: the rule fixed in advance was not met (one win, cmp-005 turned confidently wrong); dart-fss reads statements only, Arelle is heavy. Revisit only if 6b's notes-set misses trace to search.

### Task 6a.22: Every claim names its company and period (checkpoint 6a fix)
- [x] Generate prompt rule: every claim names its company and period, even the short first claim, so it stands alone; test
- [x] The answer runs again, normal and oracle, scored under ADR 0057
- Verify: `uv run pytest tests/test_generate.py`; the runs in `evals/results/README.md`
- Files: `backend/agent/prompts/generate.md`, `tests/test_generate.py`, `evals/results/README.md`
- Skills: `agent-skills:incremental-implementation`, `agent-skills:test-driven-development`
- Depends on: 6a.20 · Size: XS
- Done 2026-12-02: my-013 and pr-c2-t no longer flagged. Normal run: outcome 0.66 → 0.73 (paired +0.063, above 0), expected answers → partial 31 → 23, A5 0.62 → 0.66, A4 0.128 unchanged; confidently wrong 12 → 15 in the normal run and 13 → 8 in the oracle run, with several new flags the judge's own rounding errors.

### Checkpoint 6a
- [x] All tests, lint and `scripts/check.sh task` pass (`scripts/check.sh full` too, 2026-12-02)
- [x] Full answer-level run on the development set and the probes saved (task 6a.22's runs); A1–A7 and A9 confirmed or moved (ADR 0034 amendment, the owner's OK: ADR 0057), A8's full-answer latency reported; stage B decided (not taken, task 6a.21)
- [x] `/review` run; `/code-simplify` on flagged files if needed (full test suite afterwards)
  - `/review` done 2026-12-02: 8 required fixed (English names like "Samsung SDI" no longer read as 삼성전자; a future event month refuses; a bare "12년" far from the corpus asks back; △, (30)조원 and 적자/손실 after an amount checked; 천억 and bare "trillion" read; a difference across unlike periods refused; failures logged with their message; the held-out set needs `--held-out-run`). 1,901 tests.
  - Consider items done too (owner, 2026-12-02): comparison words (많/적/높/낮, more/less) carry a gap's direction; H1 returns the half alone; a claim keeps its other passage after an unneeded one goes; claims one line, citation text inert; 지난/직전 분기, 최근 N개 분기 and 전분기 대비 read; refusals name periods as asked; judge `collect` won't overwrite hand scores and searches the snapshot only; compare warns on mixed A5 definitions; understand errors count as misses. `/code-simplify` skipped (owner). 1,922 tests.
  - Answer evals rerun on the fixes (6b4288d): outcome 0.73 → 0.71, A4 0.128 → 0.111, A5 0.66 unchanged; every paired difference inside noise, the 9 worse outcomes run-to-run variance (`evals/results/README.md`).
- [x] The owner approves; `step6a/pipeline` merged to `main`
  - Approved 2026-12-02 by the owner, with ADR 0058; merged the same day.
- Skills: `/review` (`agent-skills:code-review-and-quality`), `/code-simplify` (`agent-skills:code-simplification`)

---

## Build step 6b: superseded tasks (never finished; owner, 2026-12-07, ADR 0078)

The staged agent's open tasks when the project turned to v1 and v2, kept as written. L.11–L.14 and the new checkpoint 6b (below) replace 6b.14, 6b.16–6b.18 and the two checkpoints; the lead-following set (6b.10a–6b.10c) and `ask_user` (6b.15) are dropped.

### Task 6b.10a: Lead-following set: ADR and feasibility scan (superseded, 2026-12-07)
A small locked set measuring pipeline vs agent where the answer sits in a source named only in another source (rules in ADR 0069; the owner approved adding it, 2026-12-03). A reported row, description not a verdict; A10, ADR 0060 and the spending plan's cut order unchanged.
- [x] ADR fixing the draft's decisions 1–13 before any question is written: the one-sided claim with its scope limits, the one type, the gold rule and the behavioural split (k named), size 10 + 10 Korean, who writes what, reads (development half first at checkpoint 6b, held-out half at step 7 under decision 12's rule, no tuning on either), headline metric (outcome + numbers; judge correctness as a side measure under ADR 0054 as written), power stated in advance (net under 4 of 10 = no clear difference), hand-reasoned traces, the eval-code guard, cost. One doubt cycle first on v4's round-3 fixes, which no reviewer has seen; findings in the ADR
- [ ] Feasibility scan, blind (ADR 0069 decision 7): the owner scans the frozen corpus with plain text search (no system tools) for A→B candidates and checks overlap with the held-out set; the building agent sees counts only. Gate: at least 30 candidates across at least 10 companies, else the set is dropped (a smaller one needs a new ADR); result under the ADR's `## Outcome`
- [x] The draft note deleted once the ADR holds its content
- Drafted 2026-12-03: ADR 0069 (proposed). One doubt cycle on it found 20 issues, all folded in: the headline is now "followed" (outcome + B cited), read on the held-out half by sign test, and the set sits outside every ADR 0060 read. Accepted by the owner 2026-12-03; cross-model review offered, not taken.
- Verify: docs lint
- Files: `docs/adr/*` (new), `docs/DECISIONS.md`, `research/findings/leads-set-proposal.md` (deleted)
- Skills: `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (test set design), `agent-skills:api-and-interface-design` (test set format)
- Tier: 1 (eval and scoring design, a locked set)
- Depends on: checkpoint 6b-B · Size: S

### Task 6b.10b: Lead-following set: write, check and lock (owner) (superseded, 2026-12-07)
- [ ] The owner writes and freezes the templates; a fresh drafter (only the templates, format and slot sheet; never the code, the development questions or the build conversation) drafts the 10 held-out questions; the owner writes the 10 development questions from the same templates
- [ ] A fresh reviewer checks every question against the gold rule and that its wording is as specific as the development test set's; the owner checks every answer, source and quote
- [ ] `evals/leads.jsonl` locked, with its row in `evals/README.md`'s change log; no system run on any question before the lock
- Verify: the quote check (`uv run pytest tests/test_testset_quotes.py`, extended to the new file by 6b.10c)
- Files: `evals/leads.jsonl` (new), `evals/README.md`, the drafter's sheets
- Skills: `agent-skills:doubt-driven-development` (the gold-rule review)
- Tier: 1 (a locked set)
- Depends on: 6b.10a; before checkpoint 6b · Size: M (owner's time)

### Task 6b.10c: Lead-following set in the eval code (superseded, 2026-12-07)
- [ ] `evals/testset.py`: the set and its type; `evals/answer.py`: a `FILES` entry with ids unique across files (tested) and `--half` on this set; held-out answer and understand paths in `evals.answer` and `evals.understand`
- [ ] The held-out guard of ADR 0069 decision 13: keyed on (set, step 7 or 9, mode), state in a committed log, no partial saves, understand only inside such a run, `--oracle` and `--facts` refused, the main held-out guard unchanged; a test for each refusal
- [ ] The behavioural split from the pipeline answer run's recorded passages (B among the kept passages, ADR 0069 decision 6) and the "followed" measure with its sign test (decisions 4–5)
- Verify: `uv run pytest tests/test_answer_eval.py tests/test_evals.py tests/test_testset.py`
- Files: `evals/testset.py`, `evals/answer.py`, `evals/understand.py`, `evals/run.py`, tests
- Skills: `agent-skills:api-and-interface-design` (test set format)
- Tier: 1 (eval code, held-out guard)
- Depends on: 6b.10a; before checkpoint 6b · Size: S

### Task 6b.14: Conversation memory in Postgres (ADR 0045) (superseded, 2026-12-07)
- [ ] Our migration, with a new dependency on the owner's OK:
  - a private schema for LangGraph's Postgres saver, RLS on, no policies;
  - `checkpoint_migrations` seeded so the library never runs its own DDL;
  - a pgTAP test, and a test comparing our schema with the pinned library's migrations
- [ ] The saver wired with a pool fit for Supavisor (prepared statements off). Resume across processes and concurrent threads tested. Saved state holds source ids, not text
- [ ] The 30-day cleanup scheduled in 6b, as ADR 0045 says (in the database, e.g. `pg_cron`); a new ADR is needed if it moves to step 7
- Verify: `supabase test db`; `uv run pytest -m integration tests/test_memory.py`
- Files: `supabase/migrations/*` (new), `supabase/tests/*` (new), `backend/memory/checkpointer.py`, `pyproject.toml`, `tests/test_memory.py`
- Skills: `supabase`, `supabase-postgres-best-practices`, `agent-skills:source-driven-development` (LangGraph Postgres saver), `agent-skills:doubt-driven-development` (schema change, deletes data)
- Tier: 1 (schema and migration)
- Depends on: 6b.11 · Size: M

### Task 6b.15: `ask_user` from the research loop (superseded, 2026-12-07)
- [ ] The same `interrupt` as understand's ask-back, at most once per question (cap in code), counted as clarify. With no reply, the loop goes on with the stated default and the answer says which it used (ADR 0042)
- [ ] Resuming mid-research, designed against ADR 0045: the turn's working state lives in untracked channels and runs use `durability="exit"`. So either the loop is rerun on resume (counted against the caps), or its state is checkpointed (amending ADR 0045). Checked against current LangGraph docs for interrupts inside `Send` branches
- [ ] Tested with 6b.14's saver: ask, reply, no reply, the cap, a resume in a new process
- Verify: `uv run pytest tests/test_research.py tests/test_graph.py`; `uv run pytest -m integration tests/test_memory.py`
- Files: `backend/agent/research.py`, `backend/agent/tools.py`, `backend/agent/graph.py`, tests
- Skills: `langchain-build-agent`, `agent-skills:source-driven-development` (interrupts in subgraphs and `Send`), `agent-skills:doubt-driven-development` (the ask-back cap)
- Tier: 2 (uses 6b.14's saver; outcome rules unchanged)
- Depends on: 6b.14 · Size: S

### Checkpoint 6b-C: the whole agent on the development set (superseded, 2026-12-07)
- [ ] A full development run of the agent and the same-commit pipeline, normal and oracle, with the probe tuning half only. Each component is read against its keep rule. The owner decides which components stay before the serving work

### Task 6b.16: FastAPI with streaming (superseded, 2026-12-07)
- [ ] New dependencies (FastAPI, a server) on the owner's OK. `POST` a question with a thread id: each step is streamed as server-sent events, then the answer, citations and outcome. An ask-back pauses, and a reply resumes the thread
- [ ] The graph is cancelled when the client disconnects, with no further model calls (tested). Inputs are validated (length, thread id). Errors are sent as typed events without internals. Time to first event is measured (A8's first streamed step)
- [ ] The event contract written down for step 7's UI; tests with the test client
- Verify: `uv run pytest tests/test_api.py`
- Files: `backend/api/app.py` (new), `backend/api/events.py` (new), `pyproject.toml`, `tests/test_api.py` (new)
- Skills: `agent-skills:api-and-interface-design` (FastAPI endpoints), `agent-skills:source-driven-development` (FastAPI streaming, LangGraph streaming), `agent-skills:security-and-hardening` (user input), `agent-skills:observability-and-instrumentation`
- Tier: 2 (endpoint, tests pin it)
- Depends on: checkpoint 6b-C · Size: M

### Task 6b.17: Guardrails and request logging (superseded, 2026-12-07)
- [ ] A rate limit per client and a daily cost cap (it refuses with a clear message and resets daily), on top of the per-question caps. No route triggers ingestion. A rate-limit library, if one is used, needs the owner's OK
- [ ] A structured log line and an error report per request. A Langfuse trace per question, with the thread as its session. No keys or internals in logs, events or traces
- [ ] Tests: the limit hit, the cap hit, a log and a trace checked for secrets
- Verify: `uv run pytest tests/test_api.py tests/test_guardrails.py`
- Files: `backend/api/guardrails.py` (new), `backend/api/app.py`, `backend/tracing.py`, `tests/test_guardrails.py` (new)
- Skills: `agent-skills:security-and-hardening` (rate limits, input handling), `agent-skills:observability-and-instrumentation`, `agent-skills:source-driven-development` (the limiter), `langfuse`
- Tier: 1 (security)
- Depends on: 6b.16 · Size: S

### Task 6b.18: Docker image for the API (superseded, 2026-12-07)
- [ ] A Dockerfile (uv, a non-root user, no secrets in the image, `.dockerignore`) that serves the API against the local stack, with a health check. Where BGE-M3 runs stays a setting, decided at step 7
- Verify: `docker build`, then the health check and one question against the local stack
- Files: `Dockerfile`, `.dockerignore`, `backend/api/app.py` (health route)
- Skills: `agent-skills:security-and-hardening` (image contents), `agent-skills:source-driven-development` (uv in Docker), `agent-skills:observability-and-instrumentation`
- Tier: 2 (packaging; secrets handling follows the existing rule)
- Depends on: 6b.17 · Size: S

### Checkpoint 6b, as first planned (superseded, 2026-12-07)
- [ ] All tests, lint and `scripts/check.sh task` pass (`scripts/check.sh full` too)
- [ ] Full eval on the development set, agent and same-commit pipeline on the same chunks, normal and oracle. The probe judging half is read here, once. The lead-following set's development half is read here first, after the binding keep reads, on the final agent (6b.10a's ADR). The A10 verdict follows 6b.1's rule, marked in-sample. One row per component. A1–A9 are reported (A8 by route, with the first streamed step). The held-out set is not run
- [ ] `/review` run; `/code-simplify` on flagged files if needed (full test suite afterwards)
- [ ] The owner approves; `step6b/agent` merged to `main`
- Skills: `/review` (`agent-skills:code-review-and-quality`), `/code-simplify` (`agent-skills:code-simplification`)

---

## Build step 6b: the rest of v1, and v1 and v2 compared (done, merged 2026-12-08)

### Task L.8: Ragas for v1
- [x] One shared Ragas module, used by `evals.lean` and `evals.answer`: v1's reply is scored with the same metrics and settings as v2's, on the passages and figures v1's writing step read; goal accuracy on the question and final reply, since v1 has no tool loop
- [x] Factual correctness in Ragas's `recall` mode for both, so a correct answer with extra facts isn't marked down (owner, 2026-12-08; whether the extras are supported is faithfulness's job). The mode is saved with each run, and `evals.compare` refuses to compare runs with different ones
- [x] `evals.compare` reads the Ragas metrics, paired. A run of 10 development questions through v1 and v2 gives checkpoint 6b's cost estimate; the test set untouched
- Verify: `uv run pytest tests/test_answer_eval.py tests/test_lean_eval.py tests/test_evals.py`; the two runs in `evals/results/`
- Files: `evals/ragas_scores.py` (new, moved from `evals/lean.py`), `evals/lean.py`, `evals/answer.py`, `evals/compare.py`, their tests
- Skills: `agent-skills:source-driven-development` (Ragas)
- Depends on: none · Size: M
- Done 2026-12-08: `evals/ragas_scores.py` scores both pipelines, only on what the model wrote (lines our code adds were being graded as claims). Ten questions each: checkpoint 6b should cost about $8.
- Surprise: faithfulness failed on v2's longest answers at 4,096 reply tokens, so the limit is now 16,000 (`evals/results/README.md`).

### Task L.15: v1's conversations in Postgres
- [x] v1 uses the same store as v2 (`open_checkpointer()`), its threads kept apart from v2's, so an id from one pipeline never opens the other's conversation
- [x] A follow-up, and the reply to an ask-back, resume after a process restart; no filing text in a checkpoint
- [x] A turn that fails, runs out of time or is stopped leaves the conversation as it was before it
- Verify: `uv run pytest -m integration tests/test_memory.py`, `uv run pytest tests/test_graph.py`
- Files: `backend/agent/graph.py` (the thread handling only), `backend/agent/__main__.py` (`--thread`), `backend/memory/checkpointer.py`, `tests/test_memory.py`, `tests/test_graph.py`
- Skills: `agent-skills:source-driven-development` (LangGraph persistence and `interrupt`)
- Depends on: none · Size: S
- Done 2026-12-08: each v1 turn runs on an in-memory copy of its thread, saved to Postgres (as `v1:<id>`) only when it ends or pauses, so an unfinished turn, a reply to an ask-back included, changes nothing. Checked live in three processes: an ask-back, its reply, a follow-up ($0.0034).

### Task L.16: v1 on `POST /ask`, within the same limits
- [x] `pipeline: "v1"` streams its four steps (understand, search, write, check) as a new `stage` event, then the same `result` event as v2: the answer citing `[id]`s, their sources, the outcome, and an ask-back's choices. A report asked of v1 is a 422
- [x] The rate limit and the daily cost cap cover both pipelines together; v1's spend is counted however the question ends. A client that leaves stops v1 before its next step
- [x] The model and connection pool are loaded once for both pipelines. Logs and traces name the pipeline. v2's requests and events stay as they are
- Verify: `uv run pytest tests/test_api.py tests/test_guardrails.py`; then, in the Docker image, a v1 figure question, a follow-up, an ask-back with its reply, and a refusal
- Files: `backend/api/v1.py` (new: v1's steps and result as events), `backend/api/app.py`, `backend/api/events.py`, `backend/agent/graph.py` (a way to stop from outside), `tests/test_api.py`
- Skills: `agent-skills:api-and-interface-design`, `agent-skills:security-and-hardening` (limits, input), `agent-skills:observability-and-instrumentation`
- Depends on: L.15 · Size: M
- Done 2026-12-08: `backend/api/v1.py` runs v1 in lockstep with the stream, so a client that leaves stops it before its next stage. Checked in the Docker image (figure, follow-up, ask-back and reply, refusal, a client leaving): 7.6–18.1 s and $0.001–0.002 an answer.
- Surprise: the image needed `evals/corpus_snapshot.json` (v1 reads periods against it), and v1's log lines carried error and claim text, which the API's logs now leave out.

### Checkpoint 6b: v1 and v2 compared
- [x] The owner agrees the spend, from L.8's small runs, before the full runs
- [x] v1 and v2 on the same commit: the development set and both probe halves, one run each, scored by our evals and Ragas (our own AI judge is not run: it can't score v2). The held-out set is not run
- [x] A comparison table by question type (lookups, comparisons, multi-year, events, refusals and ask-backs) with paired intervals, cost and latency, in `evals/results/README.md`; A1–A9 for both, A10; the staged agent as one row from its existing runs; v2's report scores from L.10. One run each, so run-to-run noise is stated as a limit
- [x] `scripts/check.sh full` and the database tests pass; `/review`, then `/code-simplify` on flagged files if needed (full test suite afterwards)
  - `/review` of the whole branch, 2026-12-08: nothing critical; its findings fixed the same day (the commit before the merge). The staged agent, ingest changes and judge were not read in depth. `/code-simplify` not needed.
- [x] The owner approves; `step7/v2-ui` (which holds `lean/agent` and `step6b/agent`) merged to `main`
  - Approved 2026-12-08 by the owner; merged the same day. The scores are from before the review's fixes, one of which changes v2's note on left-out sections.
- Skills: `/review` (`agent-skills:code-review-and-quality`), `/code-simplify` (`agent-skills:code-simplification`)

### Task L.18: The research question set (owner, 2026-12-08; ADR 0079)
- [x] `evals/research_set.jsonl`: 24 Korean questions, six each of `grid`, `find_explain`, `what_why` and `event_trace`, one of each six `partial`, written from the filings under ADR 0079's rules
- [x] Vetted: every quote found in its filing, every figure recomputed, every gap searched for; a vetting note in `research/findings/`
- [x] The format, the floor guard, the quote test and both eval commands (`--set research`) know the set
- [x] The owner checks every question and locks the set (change log in `evals/README.md`)
- Done 2026-12-08: 24 questions, 92 figures, locked on the owner's OK before either pipeline ran on it. Vetting replaced two questions that overlapped other sets and changed one the scorer couldn't read (`research/findings/research-set-vetting.md`).
- Verify: `uv run pytest tests/test_evals.py tests/test_floor_guard.py`, `uv run pytest -m integration tests/test_testset_quotes.py`
- Depends on: nothing; locked before L.17's code changes · Size: M

---

## Build step 7, first part: v2's UI (branch `step7/v2-ui`, from `lean/agent`)

v2's UI on the local API, built from Astryx's own parts. Order, choices and what waits: `tasks/plan.md`, Phase 6. Checkpoint 7a passed 2026-12-08; the rest of v1 is above and in `tasks/todo.md`.

Kept light: unit tests for the code with logic (reading the stream, turning events into what's on screen), a look in the browser for the rest. No coverage, page-speed or visual-test gates on the frontend.

### Task U.1: Frontend scaffold and its checks
- [x] Next.js + TypeScript in `frontend/` with Astryx set up the way its README says for Next.js; one page renders with the theme
- [x] `scripts/check.sh task` also runs the frontend's lint, type check and tests (Vitest, Next.js's documented choice) when a file in `frontend/` changed; CI also runs its build
- [x] The frontend commands in `docs/COMMANDS.md` and the new checks in `CONSTRAINTS.md`, whose accessibility and page-speed line becomes "looked at by hand at the checkpoint, no gate"
- Verify: `npm run astryx -- doctor`, `npm run build`, `scripts/check.sh task`
- Files: `frontend/` (generated), `scripts/check.sh`, `.github/workflows/` (the CI file), `CONSTRAINTS.md`, `docs/COMMANDS.md`
- Skills: `astryx`, `agent-skills:source-driven-development` (Next.js, Vitest), `agent-skills:ci-cd-and-automation`
- Depends on: none · Size: S
- Done 2026-12-07: Next.js 16.5 and Astryx 0.7.19 in `frontend/`, one themed page; `scripts/check.sh task` takes 38 s with the frontend in it. Surprise: Next.js's guide adds jsdom, which needs Node 24.15 (this Mac has 24.14), so tests run in plain Node. The CI change runs for the first time at the next push.

### Task U.2: Ask a question, watch the steps, read the answer
- [x] The chat page, from Astryx's `ai-chat` template: a question goes to `POST /ask`, each tool call shows live in plain words (`ChatToolCalls`), then folds into one line above the answer (`Markdown`), with time and cost below it
- [x] A follow-up stays on the same thread; "new chat" starts another; a stop button ends the request
- [x] Every ending in `backend/api/events.py` has its own message: `error`, a stream cut off, 409, both 429s, 422, the API not running
- Verify: `npm test` (events split across network chunks; events to screen state), `uv run pytest tests/test_api.py` (allowed origin), then a figure question, a follow-up and a stop in the browser
- Files: `backend/api/app.py` (FastAPI's `CORSMiddleware`, origins from a setting), `frontend/src/lib/ask.ts` (event types, reading the stream, state) and its test, `frontend/src/app/page.tsx`, `frontend/src/components/turn.tsx`, `frontend/src/lib/use-conversation.ts`, `frontend/src/lib/markdown.ts`, `frontend/src/lib/labels.ts` (Korean and English from the start)
- Skills: `astryx`, `agent-skills:frontend-ui-engineering`, `agent-skills:source-driven-development` (FastAPI CORS), `agent-skills:security-and-hardening` (allowed origins)
- Depends on: U.1 · Size: M
- Done 2026-12-07: the chat page works against the live API: a figure question (19.6 s, $0.05), its follow-up, a stop (the API saw it leave) and a question after it, at desktop and phone width. Ids still show as `[...]` until U.3.
- Surprise: standard markdown doesn't make `**13.07%**입니다` bold, so the UI puts a zero-width space inside the markers. `API_ALLOWED_ORIGINS` is read from the environment, not `.env`.

### Task U.3: Citations open their source
- [x] `[id]` markers, grouped ones (`[a, b]`) too, show as numbered buttons through `Markdown`'s `sources` and its `citation` component; the same source keeps its number
- [x] A click opens the source in the side panel (a dialog on a phone): company, report, section, period, basis, value, what the agent read, and a link to the filing on DART (none for a calculation)
- [x] Filing text is shown as text, never as HTML
- Verify: `npm test` (grouped ids, numbering), then a passage, a figure and a calculation opened in the browser
- Files: `frontend/src/components/answer.tsx`, `frontend/src/components/source-panel.tsx`, `frontend/src/lib/citations.ts` and its test, `frontend/src/app/page.tsx`
- Skills: `astryx`, `agent-skills:frontend-ui-engineering`
- Depends on: U.2 · Size: M
- Done 2026-12-07: checked live on one answer with 12 sources: a figure, a calculation and a passage with its table opened beside the chat, a figure in the phone's drawer. Filing text is escaped so only its tables keep their markup. Grouped ids are tested, not seen live. Left for U.6: where keyboard focus goes when the desktop panel closes.

### Checkpoint 7-A: the main path
- [x] The owner asks a few questions in the browser and says what to change before the rest is built
- Passed 2026-12-07: the owner said to go on to U.4, with no changes asked for.

### Task U.4: Reports and the other outcomes
- [x] An answer / report switch by the question box; a report shows in the chat, its key-figures table and citations included, through the same `Markdown` as an answer (the API already sends it as markdown)
- [x] `clarify` shows its companies as buttons, and a click asks the next question on the same thread; `partial` and `refuse` are labelled; a short note when a limit ended the research early or the number check removed sentences
- Verify: `npm test` (each outcome), then a report, "LG 매출?" and a refusal in the browser
- Files: `frontend/src/app/page.tsx`, `frontend/src/components/answer.tsx`, `frontend/src/lib/ask.ts` and its test, `frontend/src/lib/labels.ts`
- Skills: `astryx`, `agent-skills:frontend-ui-engineering`
- Depends on: U.3 · Size: S
- Done 2026-12-07: checked live: "LG 2025년 매출?" offers two companies and a click answers on the same thread, 애플 is refused, and a 네이버 report (19.3 s, $0.07) shows its table and citations. The partial label and the limit note are built, not seen live. The note on removed sentences is the API's own text, so the UI adds none.

### Task U.5: What's covered: filings list, example questions, footer
- [x] `GET /filings`: every stored filing's company, report name, date and DART link, read from the database (no filing text); the left column lists them by company
- [x] An empty chat offers a few example questions (a figure, a comparison, an event, a report); they aren't taken from the locked test sets
- [x] The footer from `SPEC.md` §11: DART as the source, accuracy not guaranteed, not investment advice
- Verify: `uv run pytest tests/test_api.py`, then the list and an example question in the browser
- Files: `backend/api/app.py`, `tests/test_api.py`, `frontend/src/components/filings.tsx`, `frontend/src/app/page.tsx`, `frontend/src/lib/labels.ts`
- Skills: `astryx`, `agent-skills:api-and-interface-design`, `supabase-postgres-best-practices`
- Depends on: U.2 · Size: M
- Done 2026-12-07: `GET /filings` (486 filings, 83 KB, 17 ms) fills the left column by company, a drawer on a phone; each opens on DART in a new tab. Checked live: the event example answered (19.3 s, $0.05), the report example asked as a report (then stopped), and the list's message with the API down. Known limit: the longest event names are cut until the column is widened.

### Task U.6: Finish: typing effect, language switch, phone and accessibility
- [x] The finished answer is revealed with Astryx's `useStreamingText`; a click shows it all; off for visitors who prefer reduced motion
- [x] A Korean / English switch for the labels, remembered in the browser
- [x] The page works on a phone and by keyboard alone (focus returns to the citation when the source panel closes), and an axe check of it finds nothing serious
- Verify: `npm test`, then the page in the browser at phone and desktop width, light and dark
- Files: `frontend/src/components/answer.tsx`, `frontend/src/app/page.tsx`, `frontend/src/lib/labels.ts`, `frontend/src/app/providers.tsx`
- Skills: `astryx`, `accessibility-engineering`, `agent-skills:browser-testing-with-devtools`
- Depends on: U.4, U.5 · Size: S
- Done 2026-12-07: an answer is typed at 10 characters a frame (about 600 a second at 60 Hz); a click or any key shows the rest. The language switch keeps the conversation. Citation to source and back by keyboard works at both widths; axe finds nothing serious in dark or light (left: Astryx's sidebar resize handle is outside a landmark, moderate). Not tried with a screen reader. Known limit: a long answer leaves the chat at its end, not its start.

### Task U.7: Retrieval trace: a debug panel for each filing search
Asked for by the owner on 2026-12-07, after trying the UI; built from a prototype the owner approved.
- [x] While a filing search runs, the API streams its stages (dense @100, BM25 @100, RRF @50, rerank @8) with settings, counts and times, then each kept passage's rank at every stage; no filing text, and search results don't change
- [x] A Debug button left of the language button opens the trace in the right panel, above the source, with a movable divider; remembered in the browser; not on phones
- [x] The panel follows the newest search, earlier ones can be chosen, and it says so when a question had none; technical terms stay in English in both languages
- Verify: `uv run pytest tests/test_lean_trace.py`, `npm test`, then a question with two searches in the browser
- Files: `backend/lean/trace.py`, `backend/lean/tools.py`, `backend/lean/agent.py`, `backend/search/hybrid.py`, `backend/api/events.py`, `frontend/src/components/retrieval-trace.tsx`, `frontend/src/components/side-panel.tsx`
- Skills: `astryx`, `agent-skills:api-and-interface-design`
- Depends on: U.6 · Size: M
- Done 2026-12-07: checked live on a question with two searches (dense 247–551 ms, BM25 33–60 ms, rerank about 0.5 s; the first search after a start is slower). Surprise: LangGraph's live `custom` stream deadlocks with `max_concurrency` 1, so `wrap_tool_call` now keeps tool calls one at a time and in order. Known limit: dense, BM25 and RRF are one call, so they finish together on screen.

### Task U.8: Quieter citations, and a trace for questions without a search
The owner's changes after trying U.7 (2026-12-07); UI only.
- [x] Citations are named by question (1a, 1b, then 2a), so no two answers in a chat share a label; the source panel uses the same name
- [x] A citation is a small raised mark, not a badge; where a paragraph, bullet or table cell cites one source several times in a row, only the last shows
- [x] Without a filing search, the debug panel lists what the agent looked up instead; the filter row is as small as the stages' settings
- Verify: `npm test`, then a figure question and a follow-up that searches, in the browser
- Files: `frontend/src/lib/citations.ts`, `frontend/src/components/answer.tsx`, `frontend/src/components/retrieval-trace.tsx`, `frontend/src/app/globals.css`
- Skills: `astryx`
- Depends on: U.7 · Size: S
- Done 2026-12-07: checked live on two questions (1a, then 2a–2d). The repeat rule is tested on the owner's example, not seen live. Known limit: the last mark also seems to cover an uncited sentence between two citations of one source (accepted by the owner).

### Checkpoint 7a: v2's UI, on the local API
- [x] `scripts/check.sh full` passes; `npm run astryx -- doctor` is clean
- [x] `/test` (the changed flows in a real browser), then `/review`; `/code-simplify` on flagged files if needed, with the full test suite afterwards
- [x] The owner approves, and decides what comes next: deploying v2 or resuming v1 (decided 2026-12-08: v1)
- Browser checks passed 2026-12-08, kept lean at the owner's request: an event question with its live trace, a follow-up, citations, a report, a stop, a refusal, Korean and phone width. One fix: a report row no longer repeats "period-end". `/review`: no required fixes.
- Passed 2026-12-08: the owner approved. Known limit: a stop lets the turn's queued tool calls finish first (the same before this branch), so a follow-up right after one can get `thread_busy`. For the security pass: `GET /filings` has no rate limit.
- Skills: `agent-skills:browser-testing-with-devtools`, `/review` (`agent-skills:code-review-and-quality`), `/code-simplify` (`agent-skills:code-simplification`)

---

## Build step 7, second part: v2's fixes, then v1 in the UI (branch `step7/v2-labels-check`; done, merged 2026-12-08)

Planned 2026-12-08 (`/agent-skills:plan`), before deployment (owner). v1's answers stay frozen: these tasks score it, serve it and show it, and change nothing about how it searches, writes or checks. Order and choices: `tasks/plan.md`, Phase 5b and Phase 6. L.8, L.15, L.16, L.18 and checkpoint 6b are done (`tasks/done.md`). Still deferred: 6b.3b, kept there with the staged agent's record.

### Task L.17: v2's labels and number check (owner, 2026-12-08)
Found by reading v2's misses at checkpoint 6b (`evals/results/README.md`). It changes what v2 answers, so checkpoint 6b's v2 scores stop describing it.
- [x] The label: correcting a false premise is an `answer`; something nobody asked for and not found doesn't make an answer `partial`; a reply that gives related figures isn't a `refuse`. The owner decides what "not available, but here are related figures" counts as (decided 2026-12-08: `partial`)
- [x] The number check lets a sentence repeat a number from the question only when it also cites a figure that holds; everything else stays as strict. Find out why it passed pr-d2-t's figure, 1,000 times too high, and close that
- [x] Tuned and checked on new questions, not the development or probe questions read at the checkpoint, nor the research set (ADR 0079); the owner agrees the spend before v2 is run again in full (about $4.60, plus Ragas)
- Verify: `uv run pytest tests/test_lean_agent.py tests/test_lean_check.py`, then the new questions live
- Files: `backend/lean/agent.py`, `backend/lean/check.py`, their tests
- Skills: `langchain-build-agent`
- Depends on: checkpoint 6b · Size: M
- Done 2026-12-08: 26 of 26 new questions labelled right (the old wording: 18); a correction may repeat the question's number beside a cited figure. pr-d2-t passed because the agent typed 1,563 people as `1.563` into the calculator; typed numbers are now whole and at most 12. No full run was made (`evals/results/README.md`).
- Also done (owner): won divides by headcount, on 별도 amounts only, and a 별도 request points to the report's own statements, since DART's stored figures are 연결 only.
- Expected refusals also accept a `partial` (owner): the new label makes about 12 of the 19 partial, with the same replies. The sets are unchanged.

### Task L.19: v1 and v2 on the research set
- [x] The owner agrees the spend, priced from checkpoint 6b's cost per question
- [x] One run each on the same commit, after L.17; read under ADR 0079 decision 7 and written up in `evals/results/README.md`, whichever way it falls
- Depends on: L.17, L.18 · Size: S
- Done 2026-12-08: outcome 5 → 22 of 24, asked figures 12 → 23 of 23 (v1 → v2), $2.18 of the $4 agreed. Surprise: v1's limit of 6 searches cuts 7 of the questions, so `grid` isn't the control ADR 0079 meant; v2 leads on the other 17 too (`evals/results/README.md`).

### Task U.9: v1's space in the UI
- [x] A v1 / v2 switch in the top bar. Each pipeline keeps its own conversation while the other is in front, and a running question goes on; "new chat" clears only the one in front
- [x] v1's four steps show live, then fold above the answer as v2's do. Citations, sources, outcomes, ask-back choices, time and cost work as for v2; the report choice and the report example are v2 only
- Verify: `npm test` (`stage` events; two conversations kept apart), then in the browser: a v1 question, a follow-up, an ask-back, and a switch while a question runs, at desktop and phone width
- Files: `frontend/src/lib/ask.ts`, `frontend/src/lib/conversation.ts` (was `use-conversation.ts`), `frontend/src/lib/labels.ts`, `frontend/src/components/chat.tsx` (new), `frontend/src/app/page.tsx`
- Skills: `astryx`, `agent-skills:frontend-ui-engineering`
- Depends on: checkpoint 6b · Size: M
- Done 2026-12-08: each pipeline's conversation lives outside the page's components, so a question runs on behind the other one and an unsent draft stays. Checked live at desktop and phone width. The debug panel is v2 only until U.10. Surprise: Astryx folds the top bar's `startContent` into the phone menu, so the switch sits beside the title.
- Then (owner): visitors see v1 as Standard (기본) and v2 as Agentic (에이전트), in the UI only (`SPEC.md` §11); on a phone the language button moves into the menu.

### Task U.10: v1's searches in the debug panel
- [x] Each of v1's searches (one per company and period) sends the existing `search` event once it is done: its queries, candidates, reranking and times, and the passages under the score cutoff, greyed out
- [x] The panel shows v1's own stages (several queries merged before reranking) without changing v2's
- Verify: `uv run pytest tests/test_api.py`, `npm test`; then a comparison question on v1 in the browser
- Files: `backend/api/v1.py`, `backend/lean/trace.py`, `backend/api/events.py`, `frontend/src/lib/ask.ts`, `frontend/src/components/retrieval-trace.tsx`
- Skills: `astryx`, `agent-skills:api-and-interface-design`
- Depends on: U.9 · Size: S
- Done 2026-12-08: a report-only hook in v1's search step (`on_search`) feeds the panel; how v1 searches and answers is unchanged. Dense and BM25 show the best rank any query gave a passage, RRF its rank once the queries are merged. Checked live on v1 (a comparison, a passage under the cutoff, refusals) and v2. For both, a refusal or ask-back without a search no longer reads "answered without a filing search".

### Task U.11: The pipelines page
- [x] A page linked from the top bar: the shared foundation, then v1's fixed steps and v2's loop side by side (named Standard and Agentic), in Korean and English, readable on a phone and by a screen reader
- [x] Below them, checkpoint 6b's comparison in one small table, with no winner declared and a link to the full results
- Verify: `npm test`, `npm run build`; the page in the browser at desktop and phone width, and going there and back keeps the conversations
- Files: `frontend/src/app/pipelines/page.tsx` (new), `frontend/src/components/` (the diagram, new), `frontend/src/lib/labels.ts`, `frontend/src/app/layout.tsx`
- Skills: `astryx`, `accessibility-engineering`
- Depends on: checkpoint 6b, U.9 · Size: S
- Done 2026-12-08: `/pipelines` ("작동 방식", "How it works"), its diagrams plain ordered lists of boxes; a test holds its scores to `README.md`'s table. axe: 0 violations in both languages; conversations and an unsent draft survive the trip. Not tried with a real screen reader. The link to the full results opens for visitors only once the repo is public.

### Checkpoint 7b: both pipelines in the UI
- [x] `scripts/check.sh full` passes; `npm run astryx -- doctor` is clean
- [x] `/test` (the changed flows in a real browser)
  - Found and fixed: v1 refused the English NAVER example (reworded; both pipelines now answer it, in part); "New chat" left the last chat's scroll button showing (the chat is now remounted, which also clears an unsent draft; browser-checked only, the tests have no DOM). Not tested: a real screen reader.
- [x] `/review`; `/code-simplify` on flagged files if needed (none was)
  - Nothing blocking; four small findings fixed: the 15/19 refusals explained in `README.md` and on the page, a 별도/연결 pointer that could say "None", a test that v1 starts no stage before the last is read, and what the number check covers.
- [x] The owner approves; deployment is planned next (hosting, scheduled ingest, security pass, `/ship`)
- Passed 2026-12-08: the owner approved.
- Skills: `agent-skills:browser-testing-with-devtools`, `/review` (`agent-skills:code-review-and-quality`)

---

## Build step 9: final scoring, the comparison write-up and the portfolio (branch `step9/final-scoring`; done, merged 2026-12-16)

Planned 2026-12-09 (`/agent-skills:plan`); decisions in ADR 0080, order in `tasks/plan.md`, Phase 8. Still deferred: 6b.3b, kept in `tasks/done.md` with the staged agent's record.

**The answer code is frozen at `6056ef7`** (owner, 2026-12-09): until checkpoint 9, nothing changes in `backend/`, `supabase/migrations/`, `uv.lock` or the local corpus. Check: `git diff --stat 6056ef7 -- backend supabase/migrations uv.lock` prints nothing. Scoring code in `evals/` may change, but only before task 9.3's first run.

### Task 9.1: The held-out set in both answer evals
- [x] `evals.answer` and `evals.lean` run `--set held_out` only with `--held-out-run step9`, the flag `evals.run` already has, and only as a set on its own; without the flag it is refused as today. The result file records the flag
- [x] No other path opens the set: the defaults, `--ids` and the other evals still never read it
- Verify: `uv run pytest tests/test_answer_eval.py tests/test_lean_eval.py tests/test_evals.py` (fakes only: no held-out question is sent to a model in this task)
- Files: `evals/answer.py`, `evals/lean.py`, their tests, `docs/COMMANDS.md`
- Skills: `agent-skills:api-and-interface-design`
- Depends on: nothing · Size: S
- Done 2026-12-09: both evals open the 20 held-out questions only with `--set held_out --held-out-run step9`, alone; naming a held-out id doesn't open the set. Tested on fakes; no held-out question was sent to a model.

### Task 9.2: Outcomes rescored, and the comparison table made by code
- [x] `evals.answer rescore` also re-reads saved outcomes under L.17's rule (an expected refusal may be a partial); today it re-reads figures only. Every other outcome stays as saved
- [x] v1's checkpoint 6b run is rescored from its `_rescored.json` (no new file kept: nothing changed). Rescoring the original would overwrite the Ragas scores added to `_rescored.json` later, so the command refuses to overwrite a file
- [x] One command prints checkpoint 6b's by-type table from two saved runs (same groups; outcome, asked figures, paired intervals, seconds and cost p50). Tested by reproducing checkpoint 6b's published table from its saved files
- Verify: `uv run pytest tests/test_answer_eval.py tests/test_compare_table.py`; v1 keeps 110 of 143 outcomes and 19 of 19 refusals
- Files: `evals/answer.py`, `evals/compare.py`, their tests, `tests/test_compare_table.py` (new), `docs/COMMANDS.md`, `evals/results/README.md`
- Depends on: nothing · Size: M
- Done 2026-12-09: `rescore` takes a partial for an expected refusal and never overwrites; `evals.compare --by-type` reproduces checkpoint 6b's table cell for cell, held by a test.
- Surprise: v1's run is the same on all 143 questions after rescoring (110 right, 19 of 19 refusals), so 9.3 pairs v2 with its existing `_rescored.json`.

### Task 9.3: The final runs (about $6; the owner OKs each one)
All three on one clean commit, back to back, one task commit at the end. Priced from checkpoint 6b's cost per question.

| Run | Command (`uv run --group embed python -m …`) | Expected | `--max-spend` |
|---|---|---|---|
| 1. v2, development + probe (143) | `evals.lean --set development probe --no-ragas` | $4.60 | 6 |
| 2. v1, held-out (20) | `evals.answer --set held_out --held-out-run step9 --ragas` | $0.20 | 0.50 |
| 3. v2, held-out (20) | `evals.lean --set held_out --held-out-run step9` | $0.90 | 1.50 |

- [x] Before run 1: the freeze check is clean, the local stack is up, the corpus matches the snapshot
- [x] Each question counts once. If a run stops early, only the questions it never reached are run, by `--ids`; a question that errored stays an error
- [x] Results in `evals/results/README.md`: the targets, v2's new run against v1's rescored one by type (9.2), and held-out beside development, never merged (ADR 0020), with ADR 0080's limits
- [x] Nothing in the answer code changes because of these results (ADR 0080 decision 4)
- Verify: three result files with `complete: true`, the same commit and `dirty: false`; the freeze check
- Files: `evals/results/*` (new), `evals/results/README.md`
- Skills: `agent-skills:debugging-and-error-recovery` (if a run fails)
- Depends on: 9.1, 9.2 · Size: S, plus about 45 minutes of runs
- Done 2026-12-09: three complete runs on `da83aaf`, 0 errors, $5.66. v1 → v2: outcome 110 → 134 of 143 and 14 → 20 of 20 held-out; asked figures 73 → 86 of 94 and 11 → 16 of 18.
- Surprise: on the 15 held-out questions both answered, Ragas answer accuracy favours v1 (0.80 against 0.70), where checkpoint 6b had them level.

### Task 9.4: The judge check, scored by the owner
The judge checked is Ragas answer accuracy, the AI score the comparison reports. (Our own judge was checked against another model in 6a.12, and never scored v2.)
- [x] A sheet of 20 saved checkpoint 6b answers, 10 per pipeline, drawn with a fixed seed across low, middle and high scores: question, gold answer and reply, without the judge's score or the pipeline's name
- [x] The owner marks each right, partly right or wrong (about 45 minutes), before seeing any judge score
- [x] Agreement reported with its count, and every disagreement listed, in `evals/results/README.md`. How the judge's 0–1 score maps to the three marks is fixed before the owner scores. Stated limit: the sample is spread over the scores on purpose, so it isn't the agreement rate over all answers
- Verify: `uv run pytest tests/test_hand_check.py` (the draw, the hidden fields, the agreement count)
- Files: `evals/hand_check.py` (new), `evals/hand_check/` (new), `tests/test_hand_check.py` (new), `evals/results/README.md`, `docs/COMMANDS.md`
- Depends on: nothing; can be scored while 9.3 runs · Size: S
- Done 2026-12-09: the owner marked 20 answers blind; 9 of 20 agree with Ragas answer accuracy (v1 5, v2 4).
- Surprise: all 11 disagreements have the judge lower than the owner; the owner marked none wrong.

### Checkpoint 9-A: the scores are in
- [x] `scripts/check.sh task` passes; the freeze check is clean
- [x] The owner reads the results and approves them before anything is written from them
- Approved by the owner 2026-12-09.

### Task 9.5: The misses, read by hand
- [x] Every outcome and figure miss in 9.3's three runs is read against the filing and sorted as at checkpoint 6b (real, right answer with the wrong label, turns on a rule, mixed). No score changes
- [x] The worst two or three failures of each pipeline picked for the write-up: the question, what it said, what the filing says, why, and the fix if there is one
- Verify: the counts add up to the misses in the result files
- Files: `evals/results/README.md`
- Depends on: 9-A · Size: M
- Done 2026-12-09: 22 questions, 32 misses read: 17 real, 10 right answers marked wrong, 4 on a rule, 1 mixed; three worst failures picked for each pipeline.
- Surprise: v2's number check reads an id followed by "(" as a markdown link, so it cut fu-003's right answer.

### Task 9.6: The comparison write-up
- [x] `docs/COMPARISON.md`: v1 against v2 by question type with cost and time; held-out beside development; the research set and v2's reports from their existing runs, labelled with what they describe; the staged agent as one row; 9.5's failures; the judge check; ADR 0080's limits. No winner declared
- [x] The owner's reflections, in the owner's words: Claude asks the questions, the owner answers
- [x] The page holds copies of scores, so it joins `README.md` as a checkpoint-only copy in `CLAUDE.md`'s "One home per fact" table, and its links are checked by `scripts/docs_lint.py`
- Verify: every number traced to `evals/results/README.md`; `uv run python scripts/docs_lint.py`
- Files: `docs/COMPARISON.md` (new), `CLAUDE.md`, `scripts/docs_lint.py`, `docs/portfolio-notes.md`
- Skills: `agent-skills:documentation-and-adrs`
- Depends on: 9.4, 9.5 · Size: M
- Done 2026-12-09: `docs/COMPARISON.md` with the final scores, failures, judge check, limits and the owner's reflections; a checkpoint-only copy, links checked by docs lint.
- Surprise: none; added 9.11 (v2's three fixes after checkpoint 9) with the owner.

### Task 9.7: The README and the pipelines page
- [x] `README.md` for a first-time reader: what it does, both pipelines as diagrams (Mermaid, which GitHub draws), the final results, a link to the write-up, and how to run all of it, API and UI included (today it stops at ingestion and evals)
- [x] The pipelines page shows the same final scores and links to the final results
- Verify: `npm test` (holds the page's scores to the README), `npm run build`, `npm run astryx -- doctor`; the page in the browser; the run steps followed as written, except the hours-long ingest
- Files: `README.md`, `frontend/src/lib/scores.ts`, `frontend/src/lib/labels.ts` (if the wording changes), `frontend/src/app/pipelines/page.test.tsx`
- Skills: `astryx`, `agent-skills:documentation-and-adrs`
- Depends on: 9.6 · Size: M
- Done: README rewritten (three Mermaid diagrams, final results on the 143 with held-out and research lines, run steps for API and UI); the page shows v2 at 94% / 91% / $0.028 and links to task 9.3's scores. API, a v2 question ($0.011) and the UI run as written; the diagrams are not yet seen rendered (GitHub draws them on push).

### Task 9.8: The demo video and screenshots
- [x] A shot list for 60 seconds (SPEC §14): one comparison question in v1 and v2 with live steps, a partial answer, one failure and its fix. Each question tried live first
- [x] Screenshots of both spaces, the source viewer, a v2 report and the pipelines page, with no personal details in frame
- [x] The owner records the video and picks where it is hosted; the README links it
- Verify: the owner watches it; the links open
- Files: `docs/demo.md` (new, the shot list), `docs/images/` (new), `README.md`
- Skills: `agent-skills:browser-testing-with-devtools`
- Depends on: 9.7 · Size: S
- Done 2026-12-16, in the portfolio repo: the owner recorded one v2 research question (Kakao's 2023 loss and 2025 return to profit) in place of the shot list; one product still, copied to `docs/images/` and shown in the README. The README links the video once the portfolio is hosted.

### Task 9.9: The case-study page's contents
- [x] The owner settles the open points in `docs/portfolio-notes.md`'s bookmark: the sections, the role and dates shown, the main user
- [x] The page's text, with final scores, ready to paste. Each **[validate]** claim is checked, reworded as an opinion, or cut
- [x] The page itself is built in the portfolio site's own repo, in its own session
- Verify: the owner approves the text; no {score} or [validate] left
- Files: `docs/portfolio-notes.md`
- Depends on: 9.6; images from 9.8 · Size: M
- Done 2026-12-15, in the portfolio repo (`project-alpha.md`): sections, user and text settled with the owner; no {score} or [validate] left on the page. The draft in `docs/portfolio-notes.md` is kept as history.

### Checkpoint 9: the portfolio on the local stack
- [x] `scripts/check.sh full` passes; the freeze check is clean (2026-12-16, after accepting four orjson advisories as CONSTRAINTS E2)
- [x] `/test` (the pipelines page in a real browser): skipped by the owner 2026-12-16; the page was last seen in a browser at task 9.7, the theme switch only by tests and the Astryx doctor
- [x] `/review`; `/code-simplify` on flagged files if needed: 2026-12-16, no critical or required findings, nothing flagged for simplifying. Optional, left for after the merge: nothing in code stops a second held-out run (`HELD_OUT_RUNS` still holds `step9`)
- [x] The owner approves; merge to `main`; tasks to `tasks/done.md`: approved and merged 2026-12-16
- Skills: `agent-skills:browser-testing-with-devtools`, `/review` (`agent-skills:code-review-and-quality`)

---

## Lean track: one ReAct agent, five tools, one number check (branch `lean/agent`, owner 2026-12-06)

A simpler agent beside today's (`backend/lean/`, nothing in `backend/agent/` changes): LangChain `create_agent` (a ReAct loop on LangGraph) with middleware for its limits, five tools that carry the domain knowledge, and a code check on ids and numbers. Corpus, search, RRF and rerank are reused. The decision record is ADR 0078.

No doubt-review subagents on the lean track unless the owner asks for one (owner, 2026-12-06). Caps and checks are bounds, not exact guarantees: a small, written overshoot beats look-ahead arithmetic.

**Two pipelines, v1 and v2 (owner, 2026-12-07).** The project now shows two pipelines on one foundation (ingestion, chunks, embeddings, hybrid search and rerank) and how they compare, with no winner declared: **v1** is step 6a's plain pipeline (pipeline mode in `backend/agent/`, frozen as it is), **v2** is the lean agent (`backend/lean/`). They are compared on our evals and Ragas; reports are v2 only. Today's staged agent (agent mode in `backend/agent/`) leaves the story but stays in the repo, one row in the write-up. The rest of step 6b is this track: Ragas for v1 (L.8), v2 reports (L.9–L.10), memory and serving for both (L.11–L.14), then checkpoint 6b. Outline: `tasks/plan.md`.

### Task L.1: Retrieval tools: `search_filings`, `read_section`, `get_report_facts`
- [x] Each tool a thin wrapper over existing code (hybrid search + rerank, section reads, report facts), returning text with citable ids and recording every source in one registry
- [x] Filters (company, year, report type, section) optional hints, never walls; a section a report leaves out says so and names where it is
- Verify: `uv run pytest tests/test_lean_tools.py`
- Files: `backend/lean/` (new), `tests/test_lean_tools.py` (new)
- Skills: `agent-skills:api-and-interface-design` (the tool interface)
- Tier: 2
- Size: M
- Done 2026-12-06: `backend/lean/tools.py` (one `Toolbox`, a `Registry` of sources); top 8 of a 50-chunk pool, no score cutoff; `read_section` with a blank or wrong section lists the contents (replaces list_filings/list_sections). 23 tests; checked on the local DB.

### Task L.2: Figure tools: `get_financials`, `calculate_metric` with the formula library
- [x] `get_financials` takes everyday account words, maps them through the existing term data, returns figures with id, period, kind and basis
- [x] `calculate_metric`: a metric name (operating margin, debt ratio, growth, ...) or an expression; inputs fetched for the same period, kind and basis; Decimal math; returns result, formula and each input with its id
- Verify: `uv run pytest tests/test_lean_figures.py`
- Files: `backend/lean/`, `tests/test_lean_figures.py` (new)
- Skills: `agent-skills:api-and-interface-design`
- Tier: 1 (figures and formulas a score rests on)
- Size: M
- Done 2026-12-06: `backend/lean/figures.py` (10 metrics: margins, debt/current/equity ratio, growth, cagr; ROE/ROA left to expressions) and a restricted `ast` evaluator; `Toolbox.get_financials`/`calculate_metric` on 6a's `financials` and ledger. 60 tests. Doubt review found 5 holes (mixed-unit division, Decimal crashes, sourceless numbers, scaled ratios, minus sign hiding 자본잠식), all fixed and pinned; known limits: facts don't mix with statement figures (no basis), companies unchecked.

### Task L.3: The agent loop
- [x] `StateGraph`: model node (Claude Sonnet 5.5, ~300-word prompt, tools bound) and tools node, one conditional edge; step, cost and time caps in code; conversation memory through the existing checkpointer
- [x] New dependency `langchain-anthropic` (owner OK 2026-12-06)
- Verify: `uv run pytest tests/test_lean_agent.py` (fake model)
- Files: `backend/lean/agent.py`, `backend/lean/prompt.md`, `pyproject.toml`, `tests/test_lean_agent.py` (new)
- Skills: `langchain-build-agent` (explicit `StateGraph` per CLAUDE.md), `agent-skills:source-driven-development` (langchain-anthropic, LangGraph)
- Tier: 2 (owner, 2026-12-06)
- Size: M
- Done 2026-12-06: `backend/lean/agent.py` (2 nodes, 1 conditional edge; 12 steps, $0.50, 240 s, checked before each call, then one final call that may overshoot by one call) and `prompt.md` (349 words). 31 tests; one live Sonnet call $0.009. Simplified to Tier 2 by the owner after two doubt cycles; their first-cycle fixes kept (cache-write charge, tool errors, cut or refused replies).

### Task L.3a: The agent on `create_agent` (owner, 2026-12-06)
- [x] `agent.py` builds the agent with LangChain `create_agent` (Sonnet 5.5, the five tools, `prompt.md`) instead of the hand-built graph; step, cost and time limits as middleware (the standard model- and tool-call limits where they fit, small custom ones for cost and time), then one final answer with tools off; limits are bounds, not exact guarantees
- [x] Kept from L.3: the tool schemas, the prompt, the model settings (effort, prompt caching), memory of (question, answer) pairs only, every tool error returned to the model as text; the hand-built nodes, look-ahead and their tests removed
- [x] Standard pieces over hand-built ones: tracing through Langfuse's LangChain callback handler in the agent's config (only `backend/tracing.py`'s on/off flag kept, no hand-opened spans); cost from each reply's `usage_metadata` in the cost middleware, so `backend/lean/` no longer imports `backend/llm/call.py`
- [x] New dependency `langchain` (owner OK 2026-12-06)
- [x] Each tool defined once (owner, 2026-12-06): `lean_tools` builds LangChain tools per turn from the Toolbox's bound methods with the argument models in `tools.py` as strict `args_schema`; tool errors through the standard handling; the duplicate classes in `agent.py` deleted (sources as an artifact skipped: `calculate_metric` resolves `[ids]` through the shared registry)
- Verify: `uv run pytest tests/test_lean_agent.py` (fake model); one live question, its trace in Langfuse
- Files: `backend/lean/agent.py`, `pyproject.toml`, `tests/test_lean_agent.py`
- Skills: `langchain-build-agent`, `langfuse` (the callback handler), `agent-skills:source-driven-development` (`create_agent`, its middleware, the Langfuse handler)
- Tier: 2
- Size: M
- Done 2026-12-06: `create_agent` with `Limits` (steps, spend from `usage_metadata`, time, final call with `tool_choice` none, caching, memory pairs) plus the standard tool-call limit and tool-error middleware; tools run one at a time (`max_concurrency` 1: toolbox id counters aren't thread-safe). 28 agent tests, 2 tool tests; one live question $0.0095, its trace in Langfuse (session costs match).

### Task L.4: Number check and CLI
- [x] Every `[id]` was returned by a tool; every number is in a source its sentence cites or in a calculation result (display rounding allowed); one repair turn, then the sentence is cut and the answer says so (after the agent returns, or as `create_agent` middleware, whichever is simpler)
- [x] `python -m backend.lean "질문"` prints the answer, sources and the tool trace
- Verify: `uv run pytest tests/test_lean_check.py`
- Files: `backend/lean/check.py`, `backend/lean/__main__.py`, `tests/test_lean_check.py` (new)
- Skills: none beyond the `/build` pair
- Tier: 2 (owner, 2026-12-06)
- Size: S
- Done 2026-12-06: `backend/lean/check.py` (6a's amount readers and display-rounding match; table numbers at their "단위" line) in `Limits` middleware: repair turn keeps the tool results, cut in `after_agent`; CLI in `__main__.py`. 26 tests; 5 live questions $0.15: the repair fixed uncited numbers and numbers cited to the wrong row; known limit: numbers without a unit unchecked.

### Task L.5: Eval: `--system lean` and Ragas
- [x] A thin lean runner (`evals/lean.py`, new): runs the lean agent on the test set and probes, scores it with Ragas's current API (metrics from `ragas.metrics.collections`, scored per sample; the old `ragas.metrics` imports are deprecated; lean's LangChain messages converted to Ragas's own message classes for the agent metrics; all checked against the docs first), and keeps our gold-figure check and refusal scoring; the test set untouched. For the lean agent, Ragas **replaces** our own judge (`evals/judge.py`) rather than running beside it; `evals/answer.py` and the judge stay only for the 6a/6b baseline runs
- [x] New dependency `ragas` (owner OK 2026-12-06): faithfulness, factual correctness, context precision and recall, response relevancy, tool-call accuracy, agent goal accuracy; one run's cost measured before more
- [x] Results saved in the format `evals/compare.py` reads, so paired comparisons with intervals work across lean and baseline runs
- Verify: `uv run pytest tests/test_lean_eval.py`; one lean run in `evals/results/`
- Files: `evals/lean.py` (new), `pyproject.toml`, `tests/test_lean_eval.py` (new)
- Skills: `agent-skills:source-driven-development` (Ragas)
- Tier: 2 (owner, 2026-12-06)
- Size: M
- Done 2026-12-06: `evals/lean.py` (Ragas 0.4.4 collections on Haiku 5.5, our outcome and figure checks; owner: Haiku judge, tool-call accuracy dropped as the locked set has no gold tool calls) and a structured final reply in the agent (outcome, answer, ask-back candidates; owner) so refusals and ask-backs score. 6-question run: 6/6 outcome, agent $0.22, Ragas $0.036 for 4 graded (~$7 a full run). Surprise: the refusal and ask-back ran to the 12-step limit; ~830 lines, over the 600 bound.

### Task L.6: Lean vs today's agent
- [x] 3 runs each on the 64 Korean development questions with gold figures; mean and spread per metric; held-out closed (owner, 2026-12-06: 1 lean run, 3 of today's agent)
- [x] A section in `evals/results/README.md`
- Verify: the runs in `evals/results/`
- Skills: none beyond the `/build` pair
- Tier: 2 (owner, 2026-12-06)
- Size: S
- Done 2026-12-07: lean against today's agent on the 64 at `88fb320`: `number` 0.781 vs 0.854, −0.073 [−0.193, +0.031]; `outcome` 0.953 vs 0.859, +0.094 [+0.026, +0.172]; ~15× the cost. Fails the rule fixed in advance (`number` mean below). Surprise: 9 of lean's 14 figure misses had sentences cut by its own number check; `check.sentences()` gives a citation after a period to the next sentence (confirmed in rq-005, rq-007).

L.6a–L.6c fix what L.6's misses traced to (owner, 2026-12-07; causes in `evals/results/README.md`, Task L.6), then measure again before L.7. General fixes only, no tuning to single questions.

### Task L.6a: Lean fixes: citation placement, outcome after the cut, period rules, sourced numbers in calculations
- [x] `check.sentences()`: a run of `[ids]` that starts a piece after a sentence end belongs to the sentence before it (`…입니다. [id] 다음 문장…`; reproduced on rq-002, rq-005, rq-007)
- [x] The prompt asks for each sentence's citation before its period; one citation does not cover the sentences before it (qu-004's case; owner, 2026-12-07: the check stays strict)
- [x] Outcome set after the check: an answer with a cut sentence is at most partial
- [x] Prompt: no period named means the latest filed report; a span of years means each year in it (num-007, fu-006, my-002)
- [x] `calculate_metric`'s expression also takes a number copied with the id it came from (`2,034,565,352,256[20261116001828#95]`), checked in code against that source, refused naming the number when it isn't there; the formula library unchanged (owner, 2026-12-07; rq-002: last year's column is printed in this year's report, but the earlier report isn't in the corpus)
- [x] Lean eval records keep the cut sentences and each tool call's arguments
- Verify: `uv run pytest tests/test_lean_check.py tests/test_lean_tools.py tests/test_lean_eval.py`
- Files: `backend/lean/check.py`, `backend/lean/prompt.md`, `backend/lean/agent.py`, `backend/lean/tools.py`, `evals/lean.py`, their tests
- Size: M (under the 600-line bound; split off the calculator item if it grows)
- Done 2026-12-07: all six, and the repeated tool calls fixed at their cause (owner): the reply format bound beside usable tools set them off (62 of 96 sampled replies, 0 of 96 without), so the reply is now plain text and one small call labels its outcome. Live checks: no step-limit stop or repeated call (`evals/results/README.md`, Task L.6a).
- Surprise: the model follows a tool's hint only outside the data tags, so the tools now name the latest report there; num-007, fu-006 and my-002 right in 4 of 4 runs each.
- Known limits: a copied number's row, column and period aren't checked; the calculator can't divide 원 by 명 (num-005).

### Task L.6b: Figure scorer: unit in brackets, one rounding
- [x] `figure_matched` reads a number followed by a bracketed unit (`117(단위: 백만원)`, `631,573 (단위: 백만원)`; num-005, un-006)
- [x] A shown value matches when it is within half a unit of the gold value at the gold's precision (47.25% against 47.2%: cmp-015, missed by both agents); a test pins that a wrong value still fails
- [x] Every saved answer run L.6 reads (today's agent's three, lean's one) rescored the same way, before and after listed; the test set untouched
- Verify: `uv run pytest tests/test_answer_eval.py`; the rescored runs in `evals/results/`
- Files: `evals/answer.py`, `evals/lean.py` (if its rescore needs it), `tests/test_answer_eval.py`
- Size: S
- Done 2026-12-07: both scorer fixes; L.6's four runs rescored: today's agent 0.854 → 0.870 (mean of 3), lean 0.781 → 0.812, paired −0.057 [−0.172, +0.042]; L.6's read unchanged (`evals/results/README.md`, Task L.6b).
- Surprise: `rescore` never re-read answers, and today's agent's saved text includes its source list, so it now reads the claims only. un-006 stays a miss: its second gold figure isn't in the answer.

### Task L.6c: Lean measured again
- [x] Lean on the same 64 questions after L.6a–L.6b, paired with L.6's three runs of today's agent (rescored at L.6b); cut sentences and step-limit stops read from the new records; whether the 12-step limit should move, from that read
- [x] A short section in `evals/results/README.md` under L.6's
- Verify: the run in `evals/results/`
- Size: S
- Done 2026-12-07: `number` 0.875 vs today's 0.870, +0.005 [−0.089, +0.089]; `outcome` 0.812 vs 0.859, −0.047 [−0.156, +0.057]; no step-limit stop (max 7 steps), so 12 stays; $0.031 a question, was $0.049 (`evals/results/README.md`, Task L.6c).
- Surprise: all 16 cut sentences simply lack a citation, and they account for 9 of the 12 outcome misses. Not fixed here.

### Task L.6d: Uncited sentences repaired, not cut (owner, 2026-12-07)
- [x] The repair note names, for each failing number, the tool results that show it (at most three, the answer's own sources first), says an [id] in a later sentence doesn't count, and asks for every other sentence to be copied as it is
- [x] The check itself stays as strict: a sentence's numbers need their own citation, and a test pins it
- [x] Live check before and after on L.6c's 9 cut answers, and after on questions outside the 64
- Verify: `uv run pytest tests/test_lean_check.py`
- Files: `backend/lean/check.py`, `tests/test_lean_check.py`
- Size: S
- Done 2026-12-07: on the 9 questions, 2 runs each, answers with a cut went from 10 of 18 to 1 of 18; 0 cuts on 13 questions outside the 64 (`evals/results/README.md`, Task L.6d). The 64 not run again.
- Surprise: the old repair turn could break sentences that had passed (my-005), since it rewrote the whole answer.

### Task L.6e: English questions answered in English (owner, 2026-12-07)
- [x] An English question (no Hangul in this turn's question) gets a closing system-prompt line to answer in English, through LangChain's `dynamic_prompt`; a Korean question's prompt is unchanged
- [x] The number check and its "removed" line use the question's language, not any Hangul in the answer
- [x] Live check on the 16 English development questions
- Verify: `uv run pytest tests/test_lean_agent.py tests/test_lean_check.py`
- Files: `backend/lean/agent.py`, `backend/lean/check.py`, their tests
- Size: S
- Done 2026-12-07: 32 of 32 answers in English over 2 runs (6 of 13 before); details in `evals/results/README.md`, Task L.6e.
- Known limits: a question that mixes in any Hangul counts as Korean (fixed in L.10a); the English reader can take a year for a headcount ("2024 recipients are probably employees").

### Task L.6f: Company-wide average pay (owner, 2026-12-07)
- [x] `get_report_facts` points from the employee facts to the report's table that prints the company-wide 1인평균 급여액, outside the data tag
- [x] One live check (owner: one only)
- Verify: `uv run pytest tests/test_lean_tools.py`
- Files: `backend/lean/tools.py`, `tests/test_lean_tools.py`
- Size: XS
- Done 2026-12-07: cmp-007 right in its one live run, both averages cited (`evals/results/README.md`, Task L.6f).
- Surprise: the calculator's refusal to divide 원 by 명 was right to keep; pay over year-end headcount isn't the printed average (NC: 109 against 117백만원).

### Task L.7: Bookkeeping for v1 and v2 (owner, together)
- [x] One ADR for the two-pipeline framing (owner, 2026-12-07): v1 (6a pipeline mode) and v2 (the lean agent) on one foundation, compared on our evals and Ragas with no winner declared; reports v2 only; the staged agent leaves the story, its code kept. It supersedes ADR 0014 (one agentic system instead of v1 + v2) and amends ADR 0035 (6b must beat 6a) and ADR 0060 (A10's keep rule); those, ADR 0069 (lead-following set) and the 6b component ADRs change status lines only
- [x] SPEC (architecture, §2: A10 becomes a reported v2 − v1 comparison with intervals, not a bar; build order) and CLAUDE.md (architecture, build order, the agent rule) rewritten for v1 and v2; `docs/DECISIONS.md` lines updated
- [x] The superseded 6b tasks (6b.10a–6b.10c, 6b.14–6b.18, checkpoints 6b-C and the old 6b) moved to `tasks/done.md` as superseded; 6b.3b stays deferred
- [x] The same ADR records the framework-first rule (owner, 2026-12-07; now at the top of CLAUDE.md) and what it changed: memory tables made by LangGraph's `setup()` and no scheduled cleanup for now (amends ADR 0045), no separate ask for a framework's own packages, Langfuse features allowed, process tiers and the fresh-session task cap dropped (ADR 0062 and 0074 status lines), docs-lint format rules and the coverage ratchet dropped. It also records why v2 stays on `create_agent`, not Deep Agents (owner, 2026-12-07): Q&A needs few tool calls, Deep Agents' extras add steps and cost and are harder to cap and measure; reports try `TodoListMiddleware` first (L.9)
- [x] `backend/agent/` stays: v1 is its pipeline mode
- Verify: `scripts/check.sh task` (docs lint)
- Files: `docs/adr/*` (new + status lines), `docs/DECISIONS.md`, `SPEC.md`, `CLAUDE.md`, `tasks/todo.md`, `tasks/done.md`
- Skills: `agent-skills:documentation-and-adrs`
- Depends on: L.6f · Size: M (docs only)
- Done 2026-12-07: ADR 0078; SPEC, CLAUDE.md, README and the plan tell the v1/v2 story; ten superseded sections moved to `tasks/done.md`. No code changed.
- Reviewed by the owner 2026-12-07, A9's split included (v1 keeps its bar, v2 reported).

### Task L.9: v2 report mode
- [x] `answer(..., mode="report")` on the same agent: a report schema (title, sections of cited sentences, what couldn't be found) filled by a separate structured-output call after the research, never `create_agent`'s `response_format` beside usable tools (it brings back L.6a's repeated calls), report-mode caps in code (more steps, time and cost, still bounds), the number check on every section
- [x] A key-figures table (owner, 2026-12-07): the model names each row and picks its figures by id; code fills the values, places them by period and refuses a row that mixes basis or kind (3개월, 누적, 기말)
- [x] `TodoListMiddleware` (LangChain's, not Deep Agents) tried on a few reports and kept only if it helps; a LangGraph fan-out per section only if one run can't finish a report within its caps
- [x] `python -m backend.lean --report "<request>"` prints the report, its sources and the tool trace
- Verify: `uv run pytest tests/test_lean_report.py` (new)
- Files: `backend/lean/agent.py`, `backend/lean/report.py` (new), `backend/lean/prompt.md` (or a report prompt beside it), `backend/lean/__main__.py`, `tests/test_lean_report.py` (new)
- Skills: `langchain-build-agent`, `agent-skills:source-driven-development` (`with_structured_output`, `TodoListMiddleware`), `agent-skills:api-and-interface-design` (the report schema the API and UI read)
- Depends on: L.7 · Size: M
- Done 2026-12-07: `backend/lean/report.py` and `report.md`; research ends in notes, one call with no tools writes the report, code fills the table and checks every part (one repair, then left out). Live on three requests: 22–34 s, $0.07–0.22, 2–4 model calls before the writing, nothing cut; LG asks back, 애플 refuses.
- `TodoListMiddleware` not kept (one run each on the three: same sections, gaps equal or more, cost up on two); no fan-out, no run came near a limit. Known limits: "not found" can still list something the request didn't ask for (then `partial`); a row's name is the model's.

### Task L.10: Report set and its scoring
- [x] A handful of report requests (company and period), written once and not edited to raise scores, beside the locked test set (untouched)
- [x] Scored with what we already have: Ragas faithfulness and relevancy, citations stored, sentences cut by the number check, key figures matched against structured data
- [x] One run of the set in `evals/results/` with its cost
- Verify: `uv run pytest tests/test_lean_report_eval.py`; the run in `evals/results/`
- Files: `evals/report_set.jsonl` (new), `evals/lean_reports.py` (new), `evals/lean.py`, `tests/test_lean_report_eval.py` (new)
- Depends on: L.9 · Size: S
- Done 2026-12-07: 8 requests locked before the run (its own commit, so the run is on a clean one); `evals/lean_reports.py`. One run, $0.83: gold figures 40 of 40, citations 71 of 71, faithfulness 0.975, outcome 3 of 8.
- Found by reading: complete reports labelled `partial` for gaps nobody asked about, and a Korean report for an English request that names its company in Hangul (`evals/results/README.md`). Not fixed here.

### Task L.10a: The two report problems L.10 found (owner, 2026-12-07)
- [x] The reply language follows the request's sentence, not any Hangul in it (an English request may name its company in Korean), for answers and reports; `text_language` stays as it is for the reranker's cutoffs
- [x] "Not found" holds only what the request asks for: each item quotes the request's words and code checks the quote; a failing item gets the report's one repair, then is removed and counted, so the report stays a partial
- [x] The report eval scores the language; tuned on new requests, then the locked eight run once more, unchanged
- Verify: `uv run pytest tests/test_lean_agent.py tests/test_lean_report.py tests/test_lean_report_eval.py`; the run in `evals/results/`
- Files: `backend/lean/agent.py`, `backend/lean/report.py`, `backend/lean/report.md`, `evals/lean_reports.py`, their tests
- Depends on: L.10 · Size: S
- Done 2026-12-07: both fixed; the locked eight rerun at `78584a3`: outcome 8 of 8 (was 3), language 8 of 8, gold figures still 40 of 40 (`evals/results/README.md`). The eight had been read before the fixes, so this isn't a score on unseen requests. Known limit: a Korean question quoting a long English sentence reads as English.

### Task L.11: Conversation memory in Postgres, v2 first (replaces 6b.14)
- Scope (owner, 2026-12-07): v2 only for now; v1 moves to the same store when its work resumes
- [x] `langgraph-checkpoint-postgres`'s `PostgresSaver` behind `open_checkpointer()` (`new_checkpointer()` stays the in-memory one), for v2's agent, keyed by thread id, in a store v1's graph can share later; its tables made by its own `setup()` in a schema the API doesn't expose; the serializer allowlist kept
- [x] v2's `turn` state (this turn's messages, tool results included) kept out of checkpoints: today it is saved with the thread, against SPEC's "filing text never enters a checkpoint" (found in L.9)
- [x] A follow-up resumes on the same thread after a process restart, for v2 (tested)
- Verify: `uv run pytest -m integration tests/test_memory.py`
- Files: `backend/memory/checkpointer.py`, `backend/lean/agent.py`, `backend/lean/__main__.py` (`--thread`), `pyproject.toml`, `tests/test_memory.py`, `tests/test_lean_agent.py`
- Skills: `agent-skills:source-driven-development` (LangGraph Postgres saver)
- Depends on: L.7 · Size: S
- Done 2026-12-07: v2's threads live in Postgres (schema `langgraph`); a live follow-up ("그럼 2024년은?") resumed in a second process. Surprise: LangGraph also saves a turn that crashes midway, filing text included, so `answer` now puts the thread back. Needs a direct or session-mode database URL, not a transaction-mode pooler (step 7).

### Task L.12: FastAPI with streaming, v2 first (replaces 6b.16)
- Scope (owner, 2026-12-07): v2 only for now; v1 joins the same endpoint (`pipeline: "v1"`, its `interrupt` resumed for an ask-back) when its work resumes
- [x] FastAPI and a server. `POST` a question with a thread id, `pipeline` (`v2`) and `mode` (`answer` or `report`): each step streamed as server-sent events from LangGraph's own `stream` (updates; not messages, so no figure is on screen before the number check), then the answer or report, citations and outcome
- [x] Ask-back: v2's ask-back is its reply, and the user's answer is the next turn on the same thread
- [x] Cancelled when the client disconnects, with no further model calls (tested). Inputs validated (length, thread id, pipeline, mode). Errors sent as typed events without internals. Time to first event measured (A8)
- [x] The event contract written down for step 7's UI; tests with the test client
- Verify: `uv run pytest tests/test_api.py` (new)
- Files: `backend/api/app.py` (new), `backend/api/events.py` (new), `backend/lean/agent.py` (`stream_answer`), `backend/lean/live.py` (new), `pyproject.toml`, `tests/test_api.py` (new)
- Skills: `agent-skills:api-and-interface-design` (FastAPI endpoints), `agent-skills:source-driven-development` (FastAPI streaming, LangGraph streaming), `agent-skills:security-and-hardening` (user input), `agent-skills:observability-and-instrumentation`
- Depends on: L.11 · Size: M
- Done 2026-12-07: `POST /ask` streams v2's steps, then one `result` or `error`; a client that leaves stops the agent before its next step. Live (3 questions, local): first event under 0.1 s, first tool step 1.9 and 2.2 s for a figure question, 4.7 s for a report, so A8's 2 s is borderline if it means the first tool step.

### Task L.13: Guardrails and request logging, v2 first (replaces 6b.17)
- Scope (owner, 2026-12-07): v2 only for now; v1's spend joins the same daily cap when it joins the endpoint
- [x] A rate limit per client and a daily cost cap (it refuses with a clear message and resets daily), on top of the per-question caps. No route triggers ingestion. A standard rate-limit library if one fits
- [x] A structured log line and an error report per request. A Langfuse trace per question with the thread as its session and the pipeline recorded. No keys or internals in logs, events or traces
- [x] Tests: the limit hit, the cap hit, a log and a trace checked for secrets
- Verify: `uv run pytest tests/test_api.py tests/test_guardrails.py` (new)
- Files: `backend/api/guardrails.py` (new), `backend/api/logs.py` (new), `backend/lean/agent.py`, `backend/api/app.py`, `backend/tracing.py`, `tests/test_guardrails.py` (new)
- Skills: `agent-skills:security-and-hardening` (rate limits, input handling), `agent-skills:observability-and-instrumentation`, `agent-skills:source-driven-development` (the limiter), `langfuse`
- Depends on: L.12 · Size: S
- Done 2026-12-07: 5 questions a minute and 50 a day per visitor, $3 a day in all (both settings); the cap's count matched the agent's own cost on a live answer and report ($0.101). Surprise: Langfuse's LangChain handler sent errors' full text to its cloud; it now gets the type name only. Counts reset when the process restarts.

### Task L.14: Docker image for the API, v2 first (replaces 6b.18)
- Scope (owner, 2026-12-07): v2 only for now; v1's question is checked in the image when it joins the endpoint
- [x] A Dockerfile (uv, a non-root user, no secrets in the image, `.dockerignore`) that serves the API against the local stack, with a health check. Where BGE-M3 runs stays a setting, decided at step 7
- Verify: `docker build`, then the health check and one v2 question against the local stack
- Files: `Dockerfile`, `.dockerignore`, `backend/api/app.py` (health route), `backend/api/logs.py`, `pyproject.toml` (CPU torch on Linux), `tests/test_guardrails.py`
- Skills: `agent-skills:security-and-hardening` (image contents), `agent-skills:source-driven-development` (uv in Docker), `agent-skills:observability-and-instrumentation`
- Depends on: L.13 · Size: S
- Done 2026-12-07: the API runs in Docker as a non-root user, 647 MB compressed (2.9 GB on disk) with no keys or weights inside; a live v2 question took 13 s and $0.04, with 2.2 GB of memory in use. Surprise: PyPI's Linux torch brings CUDA, so Linux now gets the CPU build. BGE-M3 loads in the API's process from a mounted volume; a hosted endpoint would need code (step 7).

### Quick v2 check before the UI (owner, 2026-12-07; not checkpoint 6b, which waits for v1)
- Done 2026-12-07 on `0b2e475`: 2,897 unit and 75 database tests pass; five live questions through the Docker image (figure, follow-up, refusal, English, report) ended as they should. `scripts/check.sh full` failed only on `diskcache` (through Ragas), a known vulnerability with no fix; the owner OK'd a 90-day exception (`CONSTRAINTS.md` E1).
- Found: `calculate_metric` refuses a plain difference between two years (97.15조 − 66.19조, or two margins), by a rule in `_like_for_like` (`backend/lean/figures.py`), so answers said they couldn't compute it. Fixed the same day (owner): `[a] - [b]` of one company's same figure in two periods, or of two margins (in %p), runs on `calculate`'s `difference`; every other mix of periods is still refused. Checked live on three questions; the eval sets not run again.

---

## Build step 6b: The staged agent (ADR 0035)

The staged agent's record, kept as written (ADR 0078). Its open tasks were superseded by the lean track above and sit in their own section of this file; 6b.3b stays deferred.

Planned 2026-12-02 (`/agent-skills:plan` with `planning-and-task-breakdown`), revised the same day after a fresh-context review (11 findings, all taken), on branch `step6b/agent`. The agent must beat the 6a pipeline on comparison and multi-year questions (A10), and every component stays only if it earns its place on the same questions.

Order:
1. The chunk fix first.
2. The rules that judge the agent and the spending plan, fixed before anyone reads a per-question result on the new chunks.
3. 6a measured again on those chunks.
4. The riskiest new pieces: tool calling through our model-call layer, run concurrently, and search that can take parallel loops.
5. The simple route end to end, with a go/no-go at checkpoint 6b-B.
6. The complex route and the extra tools.
7. Serving.

Headroom, from 6a's runs (`evals/results/README.md`): 64 of 78 misses were generation or verification, 14 search. On the 34 comparison and multi-year development questions the judge marked 21 correct, and 24 with the gold evidence. So A10 has to come mostly from planning and focused research per sub-question, not search alone.

Probe judging half: never read before checkpoint 6b (ADR 0055 decision 9). ADRs are numbered when written. Test files marked (new) don't exist yet.

```
6b.0 chunk fix ─ 6b.1 A10 + keep rules ADR ─ 6b.2 roles, caps, budget ADR ─ 6b.3 re-chunk + 6a rerun ─ CP A
   ─ 6b.3a passage-number ADR + generate fixes + drop topics ─ 6b.4 tool use, concurrent ─ 6b.5 search for parallel loops ─ 6b.6 tools ─ 6b.7 agent mode + eval format
   ─ 6b.8 research loop (simple route) ─ 6b.9 evidence check + retry ─ CP B (go/no-go)
   ─ 6b.11 router + planner + Send ─ 6b.12 browsing tools ─ 6b.12a comparison citations + calculate ─ 6b.13 get_table ─ 6b.14 Postgres memory ─ 6b.15 ask_user ─ CP C
   ─ 6b.16 FastAPI streaming ─ 6b.17 guardrails ─ 6b.18 Docker ─ checkpoint 6b
alongside 6b.4–6b.9: 6b.10 structured report facts (decided by CP B; build tasks before CP C only if adopted)
after CP B: 6b.10a lead-following set ADR + scan ─ 6b.10b set written and locked (owner) ─ 6b.10c eval code; read at checkpoint 6b and step 7
```

### Task 6b.0: Tables keep their notes and bracketed titles (chunker)
- [x] The draft note and failing tests from worktree `keen-goldwasser-050128` (`research/findings/chunker-table-context.md`, `tests/test_chunker_table_context.py`) brought onto this branch; its rules 1 (a notes-only table joins its table) and 2 (a bracketed title reaches its table past short title lines) in the chunker make them pass; rule 3 (text `※` paragraphs) stays out
- [x] ADR amending ADR 0032 (0032 changes its status line and `docs/DECISIONS.md` line only), SPEC §10.1's chunker line; a doubt review of the two rules before any re-chunk, findings in the ADR
- [x] A dry re-chunk of the 486 stored filings from `data/raw/` matches the note (151,413 → 150,639 chunks, 1,120 new texts, no chunk over 3,000 characters, 0 locked-set quotes lost), or each difference is explained
- Verify: `uv run pytest tests/test_chunker_table_context.py tests/test_chunker.py`; docs lint
- Files: `backend/ingest/chunker.py`, `tests/test_chunker_table_context.py`, the findings note, `docs/adr/*` (new), `docs/DECISIONS.md`, `SPEC.md`
- Skills: `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (a corpus change every score sits on)
- Depends on: checkpoint 6a · Size: M
- Done 2026-12-02: ADR 0059. Three doubt cycles changed the draft: notes capped at 300 each, titles move even after a table, only headings ride above a moved title (narrowed by the owner after cycle 3). Dry run: 150,844 chunks (−569), 1,305 new texts, 0 quotes lost; draft counts differ, ADR explains. Limits: ~44 titles miss their table.

### Task 6b.1: A10 and the component keep rules, fixed before any result is read
- [x] ADR, A10:
  - the measure: the judge's correctness verdict, the expected outcome, or both;
  - the questions: the 30 Korean comparison and multi-year development questions, with the 4 English duplicates reported apart (they move with their originals);
  - repeat runs per arm, fixed in advance, and the smallest gain that design can detect;
  - the baseline: a pipeline-mode run on the same commit as the agent run, with changes to shared nodes (generate, verify) applying to both modes and cutoffs kept per mode;
  - what an oracle run means for an agent that browses;
  - that A10 is in-sample (the agent is tuned on these questions), so step 7's held-out run adds a paired agent-vs-6a read on its comparison and multi-year questions, and pipeline mode is kept for it;
  - what happens on a miss: ADR 0035 says simplify until it beats 6a; the ADR says what happens if that ends back at 6a
- [x] The keep rule for each component (router + planner, evidence check + retry, section tools, `get_table` and its labelled render, loop ask-back, report facts if adopted): on which questions, against what (6a or the agent without it), and the guard on everything else (A3, A4, confidently wrong, cost p95, latency); probe tuning half only before checkpoint 6b
- [x] Doubt review, findings in the ADR; SPEC §2's A10 line and `evals/README.md` point to it; accepted by the owner before 6b.3's runs are read
- Verify: docs lint
- Files: `docs/adr/*` (new), `docs/DECISIONS.md`, `SPEC.md`, `evals/README.md`
- Skills: `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (eval and scoring design)
- Depends on: none · Size: S
- Done 2026-12-02: ADR 0060 (accepted). A10 on judge correctness, 5 runs per arm vs. same-commit pipeline; keep reads leave-one-out before A10. Three doubt cycles, 34 findings. Surprise: likely gain ≈ the smallest detectable gain; 6b.2 must price the runs.

### Task 6b.2: Agent roles, models, caps and the step's spending plan
- [x] ADR, roles: a model, a fallback (ADR 0029) and a deadline for each new role: the research loop (tool calling), the router's unclear cases, the planner, the evidence grader, the best-effort write-up. Tool calling on Anthropic and on the OpenAI fallback is checked against current docs
- [x] ADR, caps: all in code:
  - steps per loop, loops per question, retries ≤ 2, time and cost per question, an explicit `recursion_limit`;
  - a shared spend budget that reserves before each parallel call (review 6a-A);
  - Voyage tokens counted in it and in the run record;
  - ADR 0044's caps and A9 (ADR 0057) restated for the agent, with the owner's OK
- [x] The spending plan:
  - a table of every planned run in 6b against what's left of the month (Anthropic $25, Voyage free allowance + $2);
  - rerank results cached on disk per (query, pool) so repeat runs are free;
  - judge verdicts cached for unchanged (question, answer) pairs;
  - Voyage pacing in process for parallel loops, amending ADR 0048 decision 4;
  - the owner checks both consoles' usage before 6b.3;
  - doubt review, findings in the ADR; SPEC §10.3 updated
- Verify: docs lint
- Files: `docs/adr/*` (new), `docs/DECISIONS.md`, `SPEC.md`
- Skills: `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (choosing a model, agent caps), `agent-skills:source-driven-development` (Anthropic and OpenAI tool use, LangGraph `Send`, Voyage limits), `claude-api`
- Depends on: none (alongside 6b.0–6b.1) · Size: S
- Done 2026-12-02: ADR 0061 (accepted). Haiku 5.5 for every new role, fallback restarts a loop; reserve-before-call budget; Voyage paced. Plan: ~$69 Anthropic, ~637M Voyage tokens; limits raised (Jan $65, Voyage $30). Surprise: Voyage's free tokens are one-time.

### Task 6b.3: Re-chunk the stored filings; 6a measured again
- [x] An ingest mode that re-chunks only the stored filings from `data/raw/` with no DART list calls, so no new or corrected filing enters. Then:
  - the database is backed up first;
  - the set of stored `rcept_no` is unchanged after the run;
  - changed chunks are re-embedded, every chunk has a vector, and the counts go in the done note
- [x] The locked sets and `evals/corpus_snapshot.json` stay unchanged; any edit needed stops for the owner's OK. Checks after the re-chunk:
  - `tests/test_testset_quotes.py` (integration) passes;
  - the figure-map eval is rerun;
  - the results README notes that runs before the re-chunk can't be rescored or re-judged on the new chunks (citations key on `rcept_no#chunk_index`)
- [x] 6a measured again on the new chunks:
  - the retrieval target rows (3ps-rq, 6a-rr) as new rows in `rows.json`, the old ones labelled "before";
  - ADR 0055's cutoff rule rerun on its tuning data; if the values move, a new ADR, since the judging half was already read (ADR 0055 decision 9);
  - the answer runs, normal and oracle (tuning probes only), paired against the 6b4288d runs
- [x] Before those answer runs, the answer eval records every verify drop in full: the claim text, the drop reason and stage, and the cited ids. Old runs still load. Today only counts are kept, so whether a drop was right can't be read (side review of 6a's runs, 2026-12-02: verify dropped a claim in 23 of 68 answerable misses, 5 of them on A10's 30 questions)
- Verify: `uv run pytest -m integration tests/test_testset_quotes.py`; `uv run python -m evals.report --check`; the runs in `evals/results/`
- Files: `backend/ingest/__main__.py`, `backend/ingest/store.py`, `evals/answer.py`, tests, `evals/results/rows.json`, `evals/results/README.md`
- Skills: `supabase`, `supabase-postgres-best-practices` (backup, bulk reload), `agent-skills:observability-and-instrumentation` (unattended ingest), `agent-skills:doubt-driven-development` (deletes and rewrites chunks)
- Tier: 1 (rewrites stored chunks; scores rest on it)
- Depends on: 6b.0, 6b.1, 6b.2 · Size: M (long runs)
- Done 2026-12-03: backed up (`local-20261202.dump`), then `--rechunk`: 486 filings, receipts and 41,509 financial lines unchanged, 151,413 → 150,844 chunks (ADR 0059's count), 1,283 re-embedded, 0 without a vector. Quotes and figure map unchanged; retrieval rows unchanged except fu-006-en (rank 10 → 11). Answer runs inside noise against 6b4288d (normal outcome +0.014, oracle +0.029); 35 verify drops now logged in full.
- Cutoff rule rerun: ko 0.6666 → 0.6669, en 0.649 → 0.6489, same kept counts, under the 0.001 margin; The owner recorded it as noise, so `CUTOFFS` is unchanged and there is no new ADR. Surprise: a test called `main --rechunk` unstubbed and rewrote part of the real DB before it was stopped (the full run redid it); the test now patches `store.connect` and `--no-embed` is refused. One doubt cycle (drop ids recorded as written, not folded; `stored_filings` filter removed).

### Checkpoint 6b-A: rules before code
- [x] The owner approves the 6b.1 and 6b.2 ADRs and reads 6b.3's results on the new chunks; no agent code has run on the eval sets
- Passed 2026-12-03: the owner approved, after 6b.3's results (cutoff move recorded as noise).

### Task 6b.3a: Passage-number ADR; generate claims no gap the evidence covers; the dropped-claim line names its topic (shared node)
Shared by both modes, so A10 stays fair (ADR 0060 decision 4). Cause, from reading 6a's runs and `backend/agent/prompts/generate.md`: a calculation's inputs may only be figure ids from `get_financials` ("Never a passage id"). So a number printed in a text table (headcount, shares, dividends per share, business-section figures) can be cited but never used in a difference or growth rate. my-002 had all three headcounts and could only say it couldn't compute; the model followed the rules. The owner split the build into 6b.3b (2026-12-03): code reads three standard DART tables into figures.
- [x] ADR 0063 amending ADR 0050: code reads three standard DART form tables (직원 등 현황, 주식의 총수 현황, 주요배당지표) into figures with code-built period, kind, unit and basis; nothing else from passages enters a calculation. Doubt review (3 cycles max), findings in the ADR; the owner's OK before 6b.3b's code
- [x] Generate:
  - doesn't state "not in the evidence" for a fact its passages hold (text-004, nt-np1);
  - answers every side of a comparison it has evidence for, and a comparing claim cites every side (my-008, cmp-009, my-010)
- [x] Verify's dropped-claim line names the companies and periods each dropped claim was about (ADR 0064, read from its text by code, no model text), instead of only the generic "일부 내용은 공시로 확인되지 않아 답변에서 제외했습니다" (cmp-009, my-008, my-010, num-001)
- [x] Tests: the dropped-claim line (ADR 0064's list: companies and periods from the claim text, a wrong citation, merging, over 3, no company, a refusal, the not-covered line kept)
- [x] One paired answer run against 6b.3's runs, in pipeline mode (agent mode comes at 6b.7): normal and oracle, development set plus probe tuning half.
  - A3, A4 and confidently wrong mustn't worsen (ADR 0060 decision 9's bounds).
  - The drop log shows whether verify removes the new comparison claims
- Done 2026-12-03: ADR 0063 (code reads three DART forms) accepted after three doubt cycles, build deferred as 6b.3b; generate comparison rules and ADR 0064's drop line landed. Runs inside noise; guards pass (oracle wrong 9 → 12 once, pooled 9.0). Surprise: verify drops unsourced `제N기` labels and misread 백만원 in par-003. The oracle rerun ran the judging half by mistake; stripped (owner).
- Verify: `uv run pytest tests/test_generate.py tests/test_verify.py`; docs lint; the runs in `evals/results/`
- Files: `docs/adr/0063-*`, `docs/adr/0064-*`, `docs/DECISIONS.md`, `SPEC.md`, `backend/agent/prompts/generate.md`, `backend/agent/prompts/verify.md`, `backend/agent/verify.py`, tests, `evals/results/README.md`
- Skills: `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (number-check logic, answer/partial/refuse), `claude-api` (prompt changes)
- Tier: 1 (answer/partial/refuse logic, number claims)
- Depends on: checkpoint 6b-A, 6b.3's drop log · Size: M

### Task 6b.3b: Figures read by code from three standard DART tables (ADR 0063) (deferred)
Readers superseded by ADR 0068 (6b.10d–e); decision 9 is kept there. Deferred by the owner (2026-12-03): 3 of 158 questions are missed for a calculation from a text table, against 35 misses with other causes (`tasks/plan.md`). Not on the path to 6b.8.
- [ ] Readers under ADR 0063: 직원 등 현황 (the company total only; skipped unless rows are 남/여, unique and add up), 주식의 총수 현황 (Ⅳ, Ⅴ, Ⅵ from 합계; skipped unless Ⅳ − Ⅴ = Ⅵ), 주요배당지표 (현금배당금총액; skipped unless the 기수 or year columns count down); `정정 전` copies and continuation chunks skipped; period from a period-end 기준일 or the dividend columns; the later filing wins when two disagree
- [ ] gather adds each read cell as a figure (id `<passage id>:<cell key>`, label, period, kind, unit, basis built in code) listed in `<figures>` and citing its passage; `명` as a dimension in display, `calculate` and the number check (a 명 or 주 amount in a claim citing a read passage must match its figures, never passed to the model)
- [ ] Tests on the reviewed chunks (ADR 0063 Consequences) and my-002; a findings note counting the form tables each reader takes and skips across the corpus
- [ ] One paired answer run against 6b.3a's runs (normal and oracle, development plus probe tuning): A3, A4 and confidently wrong mustn't worsen; the drop log counts claims on the new figures that verify removed
- [x] Done before any agent tuning or keep read (6b.8 on), or deferred with the deferral in `tasks/plan.md` (deferred, 2026-12-03). Cutoff drops before generate (text-004 answered only with the gold passages) are left to 6b.8's research loop and 6b.12's `read_section`
- Verify: `uv run pytest tests/test_forms.py tests/test_calculate.py tests/test_generate.py tests/test_verify.py`; docs lint; the runs in `evals/results/`
- Files: `backend/agent/forms.py` (new), `backend/agent/calculate.py`, `backend/agent/generate.py`, `backend/agent/verify.py`, `backend/agent/prompts/*`, tests, `SPEC.md`, `evals/results/README.md`
- Skills: `agent-skills:doubt-driven-development` (number-check logic), `agent-skills:api-and-interface-design` (the figure ids and fields calculate and verify depend on)
- Tier: 1 (number claims)
- Depends on: 6b.3a, the owner's OK on ADR 0063 · Size: L

### Task 6b.4: Tool use in the model-call layer, safe under parallel calls
- [x] Tool calling:
  - `backend/llm/` runs a tool-calling turn on Anthropic and on the OpenAI fallback from one tool definition (Pydantic inputs → each provider's schema);
  - the same deadlines, retries, fallback, budget and run record as structured calls;
  - tool definitions sit in the cached fixed part, in a fixed order
- [x] Every tool input the model sends is validated in code before it runs; an invalid one goes back to the model as a tool error and is counted
- [x] Concurrency, as 6b.2 decides (sync clients with a lock, or async):
  - the budget reserves before a call starts and is charged safely from parallel branches;
  - a call in flight can be cut off when the question is cancelled;
  - tests on recorded responses from both providers (one tool call, parallel calls, a text ending, a refusal, an invalid input) and on concurrent charging
- Done 2026-12-03: `backend/llm/tools.py` (one `Tool` → both strict schemas, inputs checked in code, whole-loop fallback) on `call`'s engine; every try reserves its worst case first (1,224 chars reserved vs 743 tokens billed live) and `Budget.cancel()` stops the next try (in flight runs to its deadline, ADR 0061). Live Haiku and gpt-5-mini replies recorded (gpt-5-mini added at 6b.5). Surprise: OpenAI has no credit, and its 429 `credit_balance_exhausted` was retried; now a stop.
- Verify: `uv run pytest tests/test_llm_tools.py tests/test_llm.py`
- Files: `backend/llm/call.py`, `backend/llm/tools.py` (new), `backend/llm/settings.py`, `tests/test_llm_tools.py` (new), `tests/test_llm.py`
- Skills: `claude-api`, `agent-skills:source-driven-development` (both SDKs' tool use), `agent-skills:api-and-interface-design` (tool definitions), `agent-skills:security-and-hardening` (model-written tool inputs)
- Tier: 2 (interface, tests pin it; its security checks on model-written inputs are Tier 1 if they change a rule)
- Depends on: checkpoint 6b-A · Size: M

### Task 6b.5: Search ready for parallel loops
- [x] Rerank results cached on disk per (query, pool), and Voyage calls paced in process across parallel loops (6b.2's ADR); Voyage tokens charged to the shared budget
- [x] Hybrid search falls back to keyword only when vector search fails, flagged and logged (left for 6b at task 6a.4)
- [x] Tests: cache hit and miss, pacing under concurrent calls, the fallback
- Done 2026-12-03: `CachedReranker` (disk, content-keyed) and one `Pacer` at 80% of Voyage's limits, settled on Voyage's count (live: 126 tokens, the repeat 0 from disk); tokens go to `Budget` (1M per question). From ADR 0061 too: `encode` under one lock; on the owner's OK, `psycopg-pool` (`store.open_pool()`, one connection per search; the evals keep `OneConnection` until 6b.7). Prep: real gpt-5-mini tool replies recorded.
- Verify: `uv run pytest tests/test_rerank.py tests/test_hybrid.py`
- Files: `backend/search/rerank.py`, `backend/search/hybrid.py`, `backend/agent/retrieve.py`, `backend/search/embed.py`, `backend/llm/call.py`, `backend/agent/graph.py`, `evals/answer.py`, tests
- Skills: `agent-skills:performance-optimization` (pacing, cache), `agent-skills:observability-and-instrumentation` (fallback flags), `agent-skills:source-driven-development` (Voyage limits)
- Tier: 2 (caching and pacing; tests pin them)
- Depends on: 6b.4 · Size: S

### Task 6b.6: Research tools over what 6a built
- [x] `search_filings`, `get_financials` and `calculate` as agent tools:
  - companies and periods only from the resolved query form, no free company names;
  - every result carries source ids;
  - filing text is marked as data;
  - each result is trimmed to a size cap with its ids kept
- [x] Citations still rendered in code from those ids (ADR 0042), near-miss ids repaired, unknown ids dropping their claim; counts logged
- [x] Tests per tool: valid input, each invalid input, empty result
- Verify: `uv run pytest tests/test_tools.py`
- Files: `backend/agent/tools.py` (new), `backend/agent/retrieve.py`, `tests/test_tools.py` (new)
- Skills: `agent-skills:api-and-interface-design` (agent tools), `agent-skills:security-and-hardening` (untrusted text), `langchain-build-agent` (with the ADR 0014 override)
- Tier: 2 (interface over existing search; untrusted-text marking follows existing rules)
- Depends on: 6b.5 · Size: M
- Done 2026-12-03: `backend/agent/tools.py` (`TOOLS`, `Scope`, `ResearchTools`; ADR 0065, accepted): companies by exact name or code from the form, results as data within 6,000 chars with every id kept, refused/invalid/failed/empty counted and logged; `evidence()` feeds 6a's `gather`, so repair and drop are unchanged. 46 tests. No `retrieve.py` change was needed. Surprise: loop `calc:N` ids would collide with generate's, so the loop's calculations stay its own working.

### Task 6b.7: Agent mode beside pipeline mode, and the eval format
- [x] `answer_question(..., mode="agent" | "pipeline")`, the CLI flag and `evals.answer --agent`. The run record names the mode, and the cutoffs are kept per mode
- [x] The eval output gains the agent's fields (tool calls, loops, caps hit, best-effort used), and old runs still load and compare
- [x] `evals.compare` reads several runs per arm, a question scored by its mean over the runs, with a 95% or 99% interval; on correctness a verdict still missing after one re-judge scores 0, and the judge model and prompts must match (ADR 0060 decisions 1, 3, 7; Consequences)
- [x] Judge verdicts cached on disk by judge model, prompt and content (ADR 0061 decision 8)
- Verify: `uv run pytest tests/test_graph.py tests/test_answer_eval.py`
- Files: `backend/agent/graph.py`, `backend/agent/__main__.py`, `evals/answer.py`, `evals/compare.py`, tests
- Skills: `agent-skills:api-and-interface-design` (the eval format other runs depend on), `langchain-build-agent`
- Tier: 1 (the multi-run comparison is scoring design (ADR 0060))
- Depends on: 6b.6 · Size: S
- Done 2026-12-03: `answer_question(mode=)` on `Deps.research` (6b.8 fills it), per-mode cutoffs, agent fields, multi-run `evals.compare` (ADR 0060), judge cache. Doubt review (1 cycle, cross-model skipped by the owner): partial counts kept on a cap, `--agent --facts` refused, bad cache entries miss. Trade-offs: wrong mode raises; detectable-gain output left for the checkpoint; cache keys on question text.

### Task 6b.8: The research loop, simple route, end to end
- [x] A research subgraph per sub-question: the model calls tools until it stops or a cap in code is hit. A cap leads to the best-effort step, which writes up only what was found and names what's missing. Its evidence goes through the existing generate and verify
- [x] Each tool call streamed as a step and traced as a Langfuse span
- [x] A small paired run against a pipeline-mode run on the same commit, on the questions 6b.1 allows for tuning; cost, latency and calls per question recorded
- Verify: `uv run pytest tests/test_research.py tests/test_graph.py`; the run in `evals/results/`
- Files: `backend/agent/research.py` (new), `backend/agent/prompts/research.md` (new), `backend/agent/graph.py`, `tests/test_research.py` (new)
- Skills: `langchain-build-agent` (explicit `StateGraph`, no `create_agent`, ADR 0014), `agent-skills:source-driven-development` (LangGraph subgraphs), `agent-skills:observability-and-instrumentation`, `langfuse`, `agent-skills:doubt-driven-development` (agent caps)
- Tier: 1 (agent caps)
- Depends on: 6b.7, 6b.3a (or its recorded deferral) · Size: M
- Done 2026-12-03: a per-loop `StateGraph` with its own budget, caps in code and a best-effort step whose gap lines code writes (ADR 0066, accepted). Paired on 30 tuning questions: outcome 0.767 both, correct −0.017 [−0.117, +0.083]; agent $0.0030 vs $0.0022 p50, 21 vs 14 s, 3.4 tool calls. Surprises: off-catalog financials gave a false partial (fixed); the 4-search cap bites multi-company questions. Doubt review 2 cycles, cross-model offered to the owner.

### Task 6b.9: Evidence check and retry
- [x] Per sub-question, rules first (ADR 0055 decision 8):
  - pass on a passage at or above the cutoff, or on a figure from `get_financials`;
  - the LLM grades only between the floor and the cutoff, or on a reranker fallback, under the strict relevance rule;
  - a fail rewrites and retries ≤ 2 (counter in state) and stops early when a retry brings no new chunk ids;
  - after the last retry the sub-question is reported missing
- [x] ADR 0055 decision 8: the agent-mode cutoff and floor run on the agent's own sub-question searches (development set and probe tuning half), before 6b's eval. The values are recorded, and pipeline mode's are unchanged
- [x] Every drop logged with its stage (ADR 0051); a test for each branch
- Verify: `uv run pytest tests/test_evidence.py tests/test_research.py`
- Files: `backend/agent/evidence.py` (new), `backend/agent/prompts/grade.md` (new), `backend/agent/research.py`, `evals/rerank_eval.py`, `tests/test_evidence.py` (new)
- Skills: `agent-skills:doubt-driven-development` (evidence check, answer/partial/refuse logic), `langchain-build-agent`
- Tier: 1 (answer/partial/refuse logic)
- Depends on: 6b.8 · Size: M
- Done 2026-12-03: a `check` node in each loop; retries are notes to the loop's model within its caps; grader verdicts move band and fallback passages (ADR 0067, accepted). Agent cutoffs ko 0.6669, en 0.5714, floors 0.6318 / 0.5363. One question per run retried. Surprise: English 0.078 under pipeline's. Doubt cycle 1: 11 findings, 10 taken; cross-model offered.

### Task 6b.10: Structured report facts (decision, alongside 6b.4–6b.9)
- [x] ADR:
  - which DS002 / DS005 items (dividends, share counts, buybacks, shareholders, pay, event terms);
  - how a fact is cited: the filing section plus a link, marked as DART data;
  - whether it shares a design with the XBRL facts (ADR 0037);
  - how many of 6b.3's misses it would address, counted from the saved runs;
  - its cost against 6b.2's spending plan;
  - the owner decides by checkpoint 6b-B
- [x] If adopted: its tasks (migration + fetch, then the tool and its keep-rule run) are written here and run before checkpoint 6b-C. If deferred or rejected: the ADR says why (step 9 is the fallback slot)
- Verify: docs lint
- Files: `docs/adr/*` (new), `docs/DECISIONS.md`, `research/findings/dart-api.md`
- Skills: `agent-skills:documentation-and-adrs`, `agent-skills:doubt-driven-development` (structured-facts ADR), `agent-skills:source-driven-development` (DART DS002 / DS005)
- Tier: 1 (schema and data if adopted)
- Depends on: checkpoint 6b-A · Size: S
- Done 2026-12-03: ADR 0068 accepted, option A (owner): build in 6b as 6b.10d–e. Of 6b.3's 61 misses, 13 rest on DS002/DS005 items; about 7 likely gains after the 6b-B agent run (my-006, my-004 on A10). Three doubt cycles; the first two drafts recommended deferring, and the third's evidence (my-004, ev-001, ev-004) turned it.

### Checkpoint 6b-B: the simple-route agent (go/no-go)
- [x] An agent run read with the owner on the tuning questions (outcomes, tool traces in Langfuse, cost and latency per question, spend so far against 6b.2's plan)
- [x] Go/no-go for the complex route under 6b.1's rules; 6b.10 decided (go; 6b.10 adopted, ADR 0068)
- Read 2026-12-03 (`evals/results/README.md`, checkpoint 6b-B): outcome +0.081 [+0.024, +0.138] over pipeline on the 123 tuning questions, false refusals 11 → 7, confidently wrong 11 → 14 (one run each, indicative). **The owner gave go for the complex route.** 6b.10 still open: its ADR isn't written, so the second box waits on it.
- `/review` 2026-12-03 (four fresh-context reviewers over 6b.3a–6b.9): 7 required fixes made, each test checked against a mutation: tests pin the evidence-retry cap and the budget release at a time cap; the judge check survives a run with no judge record; the probe set defaults to its tuning half; the agent cutoff refuses `--ids`/`--limit` runs and mixed commits; a hybrid `evals.run` that fell back to keyword only exits 1. No stored score changed (the saved cutoff runs pass the new guards). Left as Consider: Voyage pacing ignores caps and cancel, agent runs record pipeline's caps, Korean chars-vs-tokens unmeasured.

### Task 6b.11: Router, planner and parallel research loops
- [x] Router: rules from the query form (one company × period target → simple; the owner chose rules only over an LLM for unclear cases, 2026-12-04, ADR 0070). Planner: splits only what tools can't batch (text per company × period, figures in one `get_financials` call), sub-questions in report terms
- [x] Loops run in parallel (`Send`) under the shared budget and Voyage pacing; each sub-question's evidence reaches generate under its own label; latency and cost reported by route
- [x] A development run (probe tuning half) read under 6b.1's rules; the A10 verdict waits for checkpoint 6b
- Verify: `uv run pytest tests/test_route.py tests/test_plan.py tests/test_graph.py`
- Files: `backend/agent/route.py` (new), `backend/agent/plan.py` (new), `backend/agent/prompts/plan.md` (new), `backend/agent/graph.py`, `tests/test_route.py` + `tests/test_plan.py` (new)
- Skills: `langchain-build-agent`, `agent-skills:source-driven-development` (`Send`), `agent-skills:doubt-driven-development` (agent caps)
- Tier: 1 (agent caps)
- Depends on: checkpoint 6b-B · Size: M
- Done 2026-12-04: ADR 0070 (rules-only router, planner wording, one loop budget, one write-up; Voyage cap stops searches only) and ADR 0071 (one $90 limit). Two doubt cycles. Dev run vs 6b-B: outcome −0.049, inside noise, complex route p95 $0.0146.
- Surprise: verify's 3-citation cap drops comparison sentences, and `calculate` fell to 1 call (code-fetched figures aren't its input).

### Task 6b.12: Browsing tools: `list_filings`, `list_sections`, `read_section`
- [x] `list_filings(company)`: the covered periods and events with dates and types, and what isn't covered. `list_sections(filing)`: the standard I–XII contents from stored section paths. `read_section(filing, section_path)`: the whole section, capped in length, one source id per chunk
- [x] Compared under 6b.1's keep rule; the result in the done note
- Verify: `uv run pytest tests/test_tools.py tests/test_sections.py`
- Files: `backend/agent/tools.py`, `backend/agent/sections.py` (new), `backend/agent/prompts/research.md`, `tests/test_sections.py` (new)
- Skills: `agent-skills:api-and-interface-design` (agent tools), `supabase-postgres-best-practices` (the queries), `agent-skills:security-and-hardening` (untrusted text)
- Tier: 2 (read-only tools; kept by ADR 0060's rule); raised to 1 for the evidence rule a read needed (answer/partial/refuse logic)
- Depends on: 6b.11 · Size: S
- Done 2026-12-04: three scoped tools over `backend/agent/sections.py`; a read is ≤ 10 chunks, carried as a search result whose chunks the evidence check grades like fallback passages; oracle runs see only gold filings (ADR 0075, accepted). Indicative read on the 23 target questions: correct +0.109 [+0.000, +0.217], 6 better, 1 worse; outcome −0.043.
- Surprise: the first draft passed any read ungraded; doubt cycle 1 found it would hide gaps and let oracle runs read non-gold filings (both blockers, fixed); cycle 2 found no blocker. Cross-model skipped by the owner.

### Task 6b.12a: Comparison claims keep their citations; calculations on code-fetched figures
Added by the owner 2026-12-04, before 6b.13 and before any early A10 read: two shared-node defects that hit exactly A10's comparison and multi-year questions (6b.11's surprises in `evals/results/README.md`). Shared nodes reach both modes (ADR 0060 decision 4).
- [x] Verify's citation cap (`verify.MAX_IDS = 3`, ALCE) no longer drops a claim that compares companies or periods for needing one source per side (cmp-001: 4 ids, dropped as `citation_cap`): either a wider cap for a claim whose ids span two or more companies or periods, or generate splits such a claim into one claim per side; the choice and its bound in an ADR. Unneeded ids are still dropped, and every id still has to be needed (citation precision)
- [x] ~~Figures code fetched for the complex route reach generate's ledger~~ (they already do: my-013's 111.32% came from `calculate` and is right). Moved by the owner 2026-12-05 to: verify's model no longer redoes a calculation's arithmetic from rounded display amounts; it sees each input's exact value and judges inputs and wording only (code reruns the arithmetic)
- [x] Measured: the 30 comparison and multi-year development questions, agent and pipeline mode on this commit, one run each, paired with 6b.12's runs where they overlap; `citation_cap` drops and generate-computed numbers counted before and after; result in the done note (tuning read, listed under ADR 0060 decision 5)
- Verify: `uv run pytest tests/test_verify.py tests/test_generate.py tests/test_research.py`
- Files: `backend/agent/verify.py`, `backend/agent/generate.py`, `backend/agent/research.py`, `backend/agent/prompts/generate.md` (if the split is chosen), `docs/adr/*` (new), tests
- Skills: `agent-skills:doubt-driven-development` (the citation rule: claim-checking logic), `agent-skills:documentation-and-adrs`, `langchain-build-agent`
- Tier: 1 (claim verification and number checks)
- Depends on: 6b.12 · Size: S
- Done 2026-12-05: verify's cap counts sides (company, period): one side 3 ids, a comparison 2 per side and 6 in all; verify's model sees exact input values and leaves arithmetic to code (ADR 0076, accepted). 30 questions: `citation_cap` drops 1 → 0, rounded-arithmetic drops 3 → 0; agent outcome 0.733 → 0.900, pipeline 0.767 → 0.667 (older baseline commit, inside noise).
- Surprise: my-013 was never generate computing; the 111.32% was `calculate`'s and right. Doubt cycles found two blockers (one side could hold most ids; a derived Q4 counted as its inputs), both fixed. Cross-model skipped by the owner.

### Task 6b.13: `get_table` and its labelled render
- [x] `get_table(filing, table_no)`: the split pieces rejoined in order, header rows, unit and section path, one source id per piece (ADR 0042); built as `get_table(passage)`, any piece's source id (ADR 0077)
- [x] A render that puts each value beside its row label and column header, measured against the plain table under 6b.1's rule and kept only if better; the stored index unchanged
- Verify: `uv run pytest tests/test_tables.py`; the paired runs in `evals/results/`
- Files: `backend/agent/tools.py`, `backend/agent/tables.py` (new), `tests/test_tables.py` (new)
- Skills: `agent-skills:api-and-interface-design`, `supabase-postgres-best-practices` (the query), `agent-skills:doubt-driven-development` (the measurement)
- Tier: 2 (read-only tool; kept by ADR 0060's rule)
- Depends on: 6b.11 · Size: S
- Done 2026-12-05: `get_table` reads a whole table from any piece's id, split pieces say so in their headings, and a switch sets the render (plain, labelled) or turns the tool off (ADR 0077, accepted). Both indicative reads failed (render number +0.047 [−0.047, +0.141]; tool −0.094 [−0.188, +0.000]), so it is off by default.
- Surprise: the tool was called on 1–2 of 64 questions per run, so both reads were mostly run noise. The split-piece marks were added between the reads (owner's call). Cross-model skipped by the owner.

### Task 6b.10d: Report facts: migration and DART fetch (ADR 0068)
- [x] Migration for `report_facts` (`rcept_no`, item, base or filing date, key, value, unit, raw row): RLS on, no policies or grants (ADR 0016), a pgTAP test; the owner's OK before it is applied
- [x] Fetch for the stored filings: DS002 items (직원 현황, 최대주주 현황, 배당, 주식의 총수, 자기주식 취득 및 처분, 회계감사인) per regular filing; DS005 (자기주식 취득 결정, 신탁계약 체결 결정, 유상증자 결정; 처분·해지·회사합병 결정 once their detail pages are read and recorded in `research/findings/dart-api.md`) per company and date range. Cached in `data/raw/`, never re-downloaded; only rows whose `rcept_no` is a stored filing kept, mismatches logged; a findings note with counts per item and what was skipped
- [x] Company headcount summed under ADR 0068's rules (no repeated 사업부문 × 성별 pair, rows 남/여), skipped otherwise; tests on the cases ADR 0063 lists (NC's duplicate rows, 셀트리온 H1)
- Verify: `supabase test db`; `uv run pytest tests/test_report_facts.py` (new); the fetch run's log
- Files: `supabase/migrations/*` (new), `supabase/tests/*`, `backend/ingest/report_facts.py` (new), `research/findings/dart-api.md`, tests
- Skills: `supabase`, `supabase-postgres-best-practices`, `agent-skills:source-driven-development` (DART DS002 / DS005), `agent-skills:observability-and-instrumentation` (unattended fetch), `agent-skills:doubt-driven-development` (schema)
- Tier: 1 (schema and stored data)
- Depends on: 6b.11; local DB backup first · Size: M
- Done 2026-12-04: ADR 0072 (one row per fact under a natural key, values as printed; headcount reads a printed 성별합계 total only when the parts add up). 1,404 DART calls; 27,290 facts on 422 filings, 138 headcounts (NC 2024 refused). Two doubt cycles.
- Surprise: ADR 0068's headcount rule would double count 셀트리온's and NC's tables; half-year dividend and pay figures are year to date.

### Task 6b.10e: `get_report_facts`, citations and number checks (ADR 0068)
- [x] `get_report_facts(company, period, item)` under ADR 0065's scope rules, one source id per fact, DS005 items listed by date; registered in the research loop
- [x] Citation as `dart_data` with its own label (section path + DART link, "DART data"), not "구조화 재무데이터"; the answer eval counts report facts apart from `get_financials`
- [x] Number checks: a 명, 주 or % amount in a claim citing a fact must match it in code (ADR 0063 decision 9, triggered by the fact's source id; % new); tests
- [x] Indicative read under ADR 0060 decision 8 (at most two, 1 run per arm) on the 8 Korean `ds002` development questions; result in the done note. The binding read is checkpoint 6b's
- Done: `get_report_facts` (newest decision first, ids from the natural key, `DART 데이터` citations counted apart) and 명/주/% held in code, ADR 0073 (accepted; three doubt cycles, cross-model skipped by the owner). Read on the 8 `ds002` questions: correct 1 better, 0 worse; outcome 6/8, ev-002 answer → partial. Paired with 6b.11, indicative only.
- Surprise: the first read caught "2024년 사업보고서의 기초" read as a period (fixed). The rule now drops sums written in text (ev-002) and a passage % beside a fact (num-006, open for the owner).
- Verify: `uv run pytest tests/test_tools.py tests/test_verify.py tests/test_citations.py tests/test_answer_eval.py`
- Files: `backend/agent/tools.py`, `backend/agent/citations.py`, `backend/agent/verify.py`, `backend/agent/prompts/research.md`, `evals/answer.py`, tests
- Skills: `agent-skills:api-and-interface-design` (an agent tool), `agent-skills:doubt-driven-development` (number-check logic), `langchain-build-agent`
- Tier: 1 (number checks)
- Depends on: 6b.10d · Size: M
