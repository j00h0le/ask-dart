# State

Current status only. Replace these lines when a step ends; don't append. History lives in git and `tasks/todo.md`.

- **Phase:** Build
- **Step:** Build step 2 (ingestion) on `step2/ingestion`. Tasks 2.1–2.9 done; 2.9 = 주요사항보고서 (306 event filings, migration `20261124053228_event_filings.sql`). Local DB: 30 companies, 486 filings, 175,639 chunks, 41,509 financial lines.
- **Next:** Checkpoint 2: spot-check and `/review` done (2026-11-25; 3 fixes, uncommitted); the owner's approval, then merge to `main`.
- **Corpus:** complete for step 2; frozen as a snapshot in task 3.3.

## From tasks 2.6–2.9 (`research/findings/corpus-stats.md`)

- **Oversized chunks:** 1,808 chunks over 3,000 chars, up to 23,976 (one row = prose in a cell; events: 358, mostly 회사분할결정). Task 3.0 (first in step 3) splits them.
- **Pruning vs. the snapshot:** an ingest now deletes filings that left the corpus (rolling rule). Task 3.3 must keep the snapshot's filings queryable (box added there).
- **Table fixes (checkpoint 2, owner's call 2026-11-24: folded into task 3.0):** split tables repeat only the first header row, so multi-row `<THEAD>` headers are lost in continuation chunks (~5,900); units written inside the table or with a prefix don't fill `unit`.
- **Tiny event chunks:** 724 of 3,815 event chunks are one-cell heading tables (`【자기주식 취득금액 한도】`) cut off from their table; the title rule needs to cover one-cell tables. Owner's call (2026-11-24): wait for step 3, judge by the keyword-search eval.
- **Event corrections on rerun:** an event has no period, so a later `[기재정정]` would sit beside the stored version. Fine for the frozen snapshot; the live app (step 7) needs a rule.
- **DS002/DS005 (structured report facts):** planned as a step 6 tool, decided by ADR then (`tasks/plan.md`, SPEC §15.5); task 3.4 includes ~8 questions on those topics.
- **Parser coverage check:** built in (task 2.8a). The ingest command fails any filing where raw sections or body tables never reach the parser; all 486 filings pass.
- **For query understanding (step 6):** company aliases (NC = 엔씨소프트, LIG디펜스앤에어로스페이스 = LIG넥스원, 리가켐바이오 = 레고켐); resolve by stock code.
- **For `get_financials` (step 6):** match accounts by `account_id` (names drift between years), look in `CIS` when there's no `IS`, banks need their own accounts; Q4 alone = FY `ytd_amount` − Q3's.
- **Pages:** decided (ADR 0025): citations show the page only for filings whose page breaks are per page (about 30 of 180, under ~6,000 chars per break); flag and threshold set in step 6.
- **Eval design (ADR 0024):** sources carry a verbatim quote (recall by containment); layers compared on the same questions; the owner picks the templates and writes the ~20 held-out questions (task 3.4).
- **Near-duplicates:** 22% of regular chunks repeat word for word across a company's filings; measured in the step 3 baseline (task 3.5), then decided.

## Open questions

- `step2/ingestion` pushed through task 2.9.
- Before step 7: budget Supabase Pro ($25/month) for the hosted database; the corpus outgrows the free tier (ADR 0018).
- Before step 3: a monthly API spending limit (drives model choice and how often full evals run).
- Before task 3.4: the owner's time block for writing ~20 held-out questions and checking ~110 answers with their quotes.

## Environment

- DART key in `.env` (git-ignored). Cached filings: `data/raw/` (all 486 corpus filings; the 14 `[첨부정정]` finals with no document re-ask DART on each run). Local DB URL in `.env` as `SUPABASE_DB_URL`.
- GitHub: private repo `j00h0le/ask-dart` (`origin`); CI runs `scripts/check.sh full` on every push. Make it public later (e.g. step 7 demo) only on the owner's say-so.
- semgrep, gitleaks and osv-scanner installed via Homebrew; CI pins the same versions.
- Local Supabase: running (data kept across `supabase stop`); `supabase start` (Docker must be running); CLI v3.2 (Homebrew; commands target the local stack by default; hosted ones need `--remote`). DB tests: `supabase test db` (local only, not in CI).
