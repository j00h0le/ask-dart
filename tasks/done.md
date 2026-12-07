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
- Run 2026-11-27: 489 unit + 46 integration tests, pgTAP, ruff and `scripts/check.sh task` pass. All 10 rows rerun on `9501451` (`2026-11-27T213437_*`–`213741_*`), every question's ranks equal its earlier run; row 2ps R@10 0.61, R@20 0.78, R@50 0.90, search median 23 ms / p95 39 ms: S1, S2, S5 met; English R@10 0.19. New row Haiku + question: R@10 0.76, R@50 0.97 (vs 2ps R@10 +0.156 [+0.086, +0.230]). Size: 1.76 GB local, ~1.3–1.4 GB fresh; free tier no, Pro (8 GB) yes (`research/findings/corpus-stats.md`). - Review (2026-11-27, `/review`, tasks 4.8–4.9 read by a fresh-context reviewer with 8 mutation tries; the rest of step 4 by me): approve, one required fix, done: the embed job's vector copy had no test that it never copies across models (dropping `o.model_id = %s` passed every test); new integration test with a second model writing `labels`, which kills that mutant. Optional, done: rewrite caches pinned to their method (`PINNED_METHODS`: a hash of prompt, schema, effort and limits; editing one without a new `PROMPT_VERSION` is refused by both writing and loading; both cached files still load); `dirty` no longer counts `evals/results/`; the rewrite rows' latency caveat in the results README. No `/code-simplify` (nothing flagged). Left as nits: `<` not escaped in the question tag, SDK errors end a rewrite run, `△` cells in `labels` text. Integration tests run only by hand (no DB in CI).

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
- Done 2026-11-29: `/review` (two fresh-context reviewers): 6a.1 approved, 6a.2 changes requested; fixes in e4ed394. Owner approved.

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
  - Answer evals rerun on the fixes (045256d): outcome 0.73 → 0.71, A4 0.128 → 0.111, A5 0.66 unchanged; every paired difference inside noise, the 9 worse outcomes run-to-run variance (`evals/results/README.md`).
- [x] The owner approves; `step6a/pipeline` merged to `main`
  - Approved 2026-12-02 by the owner, with ADR 0058; merged the same day.
- Skills: `/review` (`agent-skills:code-review-and-quality`), `/code-simplify` (`agent-skills:code-simplification`)

---

## Build step 6b: superseded tasks (never finished; owner, 2026-12-07, ADR 0078)

The staged agent's open tasks when the project turned to v1 and v2, kept as written. L.11–L.14 and the new checkpoint 6b in `tasks/todo.md` replace 6b.14, 6b.16–6b.18 and the two checkpoints; the lead-following set (6b.10a–6b.10c) and `ask_user` (6b.15) are dropped.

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
