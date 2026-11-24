# State

Current status only. Replace these lines when a step ends; don't append. History lives in git and `tasks/todo.md`.

- **Phase:** Build
- **Step:** Build step 2 (ingestion) on `step2/ingestion`. Tasks 2.1–2.8a done; 2.8 = 20 mid-caps (list in `corpus.py` and `corpus-stats.md`), 2.8a = parser coverage check. Local DB: 30 companies, 180 filings, 171,824 chunks, 41,509 financial lines.
- **Next:** `/build` task 2.9 (주요사항보고서): the migration is shown to the owner before it's applied. Reuse `DartClient.download_document`'s fallback for `[첨부정정]` versions with no document.
- **Corpus:** 2.9 adds event filings for all 30; it lands before the corpus snapshot (task 3.3).

## From tasks 2.6–2.8 (`research/findings/corpus-stats.md`)

- **Oversized chunks:** 1,450 chunks (0.8%) over 3,000 chars, up to 22,680 (one row = prose in a cell). Needs a split rule before embeddings (step 4); not yet a task.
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

- DART key in `.env` (git-ignored). Cached filings: `data/raw/` (all 180 regular filings of the 30 companies + 1 event filing). Local DB URL in `.env` as `SUPABASE_DB_URL`.
- GitHub: private repo `j00h0le/ask-dart` (`origin`); CI runs `scripts/check.sh full` on every push. Make it public later (e.g. step 7 demo) only on the owner's say-so.
- semgrep, gitleaks and osv-scanner installed via Homebrew; CI pins the same versions.
- Local Supabase: running (data kept across `supabase stop`); `supabase start` (Docker must be running); CLI v3.2 (Homebrew; commands target the local stack by default; hosted ones need `--remote`). DB tests: `supabase test db` (local only, not in CI).
