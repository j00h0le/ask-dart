# State

Current status only. Replace these lines when a step ends; don't append. History lives in git and `tasks/todo.md`.

- **Phase:** Build
- **Step:** Build step 2 (ingestion) on `step2/ingestion`. Tasks 2.1–2.9 done; 2.9 = 주요사항보고서 (306 event filings, migration `20261124053228_event_filings.sql`). Local DB: 30 companies, 486 filings, 175,639 chunks, 41,509 financial lines.
- **Next:** Checkpoint 2 (owner's spot-check, then `/review`). Open question first: fix the event chunk shapes (below) as a task before the checkpoint, or leave them for step 3/4?
- **Corpus:** complete for step 2; frozen as a snapshot in task 3.3.

## From tasks 2.6–2.9 (`research/findings/corpus-stats.md`)

- **Oversized chunks:** 1,808 chunks over 3,000 chars, up to 23,976 (one row = prose in a cell; events: 358, mostly 회사분할결정). Needs a split rule before embeddings (step 4); not yet a task.
- **Tiny event chunks:** 724 of 3,815 event chunks are one-cell heading tables (`【자기주식 취득금액 한도】`) cut off from their table; the title rule needs to cover one-cell tables. Not yet a task.
- **Event corrections on rerun:** an event has no period, so a later `[기재정정]` would sit beside the stored version. Fine for the frozen snapshot; the live app (step 7) needs a rule.
- **DS002/DS005 (structured report facts):** planned as a step 6 tool, decided by ADR then (`tasks/plan.md`, SPEC §15.5); task 3.4 includes ~8 questions on those topics.
- **Parser coverage check:** built in (task 2.8a). The ingest command fails any filing where raw sections or body tables never reach the parser; all 180 filings pass. Event filings in 2.9 get the same check for free.
- **For query understanding (step 6):** company aliases (NC = 엔씨소프트, LIG디펜스앤에어로스페이스 = LIG넥스원, 리가켐바이오 = 레고켐); resolve by stock code.
- **For `get_financials` (step 6):** match accounts by `account_id` (names drift between years), look in `CIS` when there's no `IS`, banks need their own accounts; Q4 alone = FY `ytd_amount` − Q3's.
- **Pages:** `PGBRK` breaks are per page only in some filings (Samsung, CJ CGV FY2023, JB금융, 휴젤 …), coarse in the rest; quality is per filing. Owner's call on the citation format (ADR 0007).

## Open questions

- `step2/ingestion` pushed through task 2.8a.
- Before step 7: budget Supabase Pro ($25/month) for the hosted database; the corpus outgrows the free tier (ADR 0018).
- Before step 3: a monthly API spending limit (drives model choice and how often full evals run).
- Before task 3.4: the owner's time block for hand-checking ~110 test answers.

## Environment

- DART key in `.env` (git-ignored). Cached filings: `data/raw/` (all 486 corpus filings; the 14 `[첨부정정]` finals with no document re-ask DART on each run). Local DB URL in `.env` as `SUPABASE_DB_URL`.
- GitHub: private repo `j00h0le/ask-dart` (`origin`); CI runs `scripts/check.sh full` on every push. Make it public later (e.g. step 7 demo) only on the owner's say-so.
- semgrep, gitleaks and osv-scanner installed via Homebrew; CI pins the same versions.
- Local Supabase: running (data kept across `supabase stop`); `supabase start` (Docker must be running); CLI v3.2 (Homebrew; commands target the local stack by default; hosted ones need `--remote`). DB tests: `supabase test db` (local only, not in CI).
