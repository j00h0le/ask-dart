# State

Current status only. Replace these lines when a step ends; don't append. History lives in git and `tasks/todo.md`.

- **Phase:** Build
- **Step:** Build step 3 (keyword search) on branch `step3/keyword-search`. Tasks 3.0–3.8 done (2026-11-25): oversized rows (ADR 0026), keyword search spike (ADR 0027) and `backend/search/keyword.py` (median 16 ms), eval harness (ADR 0030), locked test set `evals/testset.jsonl` (103 development incl. 15 English duplicates, 20 held-out; ADR 0031, rules in `evals/README.md`), keyword baseline R@10 0.16, 0.28 with period filters (`evals.run --periods`, ADR 0030 amendment; `evals/results/README.md`), caption-only tables joined to their table (ADR 0032); task 3.8 from the checkpoint review: table intros ("아래와 같습니다.", note-marked intros) go with the next table, row 1 R@10 0.16, row 1p 0.28. Local DB: 486 filings, 151,413 chunks, 41,509 financial lines.
- **Next:** checkpoint 3: `/review` done (one fix, task 3.8; no `/code-simplify` needed); numeric targets agreed (SPEC §2, ADR 0033: search targets S1–S5 for steps 4–5, answer targets drafted for step 6); the owner reviews and merges `step3/keyword-search` to `main`.
- **Corpus:** frozen as `evals/corpus_snapshot.json` (486 filings, as of 2026-11-25). Ingest never prunes snapshot filings; eval search is limited to them (ADR 0030). Step 7: decide whether the hosted ingest keeps them too.

## Carried over from step 2 (`research/findings/corpus-stats.md`)

- **Tiny event chunks:** 724 of 3,815 event chunks are one-cell heading tables (`【자기주식 취득금액 한도】`) cut off from their table; the title rule needs to cover one-cell tables. Fixed in task 3.6 (ADR 0032): 93 event chunks under 40 chars remain.
- **Event corrections on rerun:** an event has no period, so a later `[기재정정]` would sit beside the stored version. Fine for the frozen snapshot; the live app (step 7) needs a rule.
- **DS002/DS005 (structured report facts):** planned as a step 6 tool, decided by ADR then (`tasks/plan.md`, SPEC §15.5); task 3.4 includes ~8 questions on those topics.
- **Parser coverage check:** built in (task 2.8a). The ingest command fails any filing where raw sections or body tables never reach the parser; all 486 filings pass.
- **For query understanding (step 6):** company aliases (NC = 엔씨소프트, LIG디펜스앤에어로스페이스 = LIG넥스원, 리가켐바이오 = 레고켐); resolve by stock code.
- **For `get_financials` (step 6):** match accounts by `account_id` (names drift between years), look in `CIS` when there's no `IS`, banks need their own accounts; Q4 alone = FY `ytd_amount` − Q3's.
- **Pages:** decided (ADR 0025): citations show the page only for filings whose page breaks are per page (about 30 of 180, under ~6,000 chars per break); flag and threshold set in step 6.
- **Eval design (ADR 0024):** sources carry a verbatim quote (recall by containment); layers compared on the same questions; held-out set is scored only at steps 7 and 9.
- **Near-duplicates:** 8% of top-10 slots repeat a listed passage from another filing (after task 3.6); owner's call: no change now, measure again after step 5 (SPEC §15 item 6).

## Open questions

- Before step 7: budget Supabase Pro ($25/month) for the hosted database; the corpus outgrows the free tier (ADR 0018).
- Now (step 3 has started): a monthly API spending limit (drives model choice and how often full evals run).

## Environment

- DART key in `.env` (git-ignored). Cached filings: `data/raw/` (all 486 corpus filings; the 14 `[첨부정정]` finals with no document re-ask DART on each run). Local DB URL in `.env` as `SUPABASE_DB_URL`.
- GitHub: private repo `j00h0le/ask-dart` (`origin`); CI runs `scripts/check.sh full` on every push. Make it public later (e.g. step 7 demo) only on the owner's say-so.
- semgrep, gitleaks and osv-scanner installed via Homebrew; CI pins the same versions.
- Local Supabase: running (data kept across `supabase stop`); `supabase start` (Docker must be running); CLI v3.2 (Homebrew; commands target the local stack by default; hosted ones need `--remote`). DB tests: `supabase test db` (local only, not in CI).
