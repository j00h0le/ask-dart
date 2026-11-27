# State

Current status only. Replace these lines when a step ends; don't append. History lives in git and `tasks/todo.md`.

- **Phase:** Build
- **Step:** Build step 4 (vector search + RRF) on branch `step4/vector-search`. Tasks 4.0–4.8 and checkpoint 4b done. 4.0–4.1 (2026-11-25) came from an outside review after checkpoint 3: retrieval scored per sub-question (`evals.run --split`), recall@50, quote guard; row 1ps (period filters, per sub-question) R@10 0.37, R@50 0.65 is the targets baseline. Targets restated (ADR 0034): S2 R@50 ≥ 0.80, R@20 ≥ 0.65; S3 reranked top 50 R@10 ≥ 0.65 and ≥ 0.80 × R@50. Agent plan changed (ADR 0035): step 6 is 6a plain pipeline then 6b agent (must beat 6a), leaner graph, section tools, figure-to-chunk citations. Embedding model: BGE-M3 (ADR 0036, 2026-11-26): on 20 questions hybrid R@10 0.59 vs keyword 0.39; KURE-v1 slightly worse; Solar dropped; full-set condition met at 4.6. Local DB: 486 filings, 151,413 chunks (all with a BGE-M3 `full` vector, and a `labels` one from task 4.8), 41,509 financial lines.
- **Next:** task 4.9 (query-rewrite row): code ready (`evals/rewrite.py`, uncommitted), blocked on an API key: `ANTHROPIC_API_KEY` in `.env` is empty. Doubt review set Opus 5.5, effort low, cap $5 (an upper bound; Haiku 5.5 run beside it for a few cents). Then checkpoint 4. Task 4.8 (2026-11-27, ADR 0040 proposed): `full` stays the embedding text; `labels` rejected (Korean R@10 −0.08); `no-notes` passes S1 on all 97 questions but not the 81 Korean, gains mostly English (0.19 → 0.41), loses notes answers: held back for the owner, who also decides which pool S1 is read on and whether to delete the `labels` vectors (296 MB) before checkpoint 4's size check. Task 4.6 (2026-11-26): full corpus embedded; row 2ps (hybrid, RRF k = 40, vector × 2, ADR 0038): R@10 0.61, R@20 0.78, R@50 0.90; vs 1ps R@10 +0.24 [+0.15, +0.34]; S1 and S2 met; English R@10 0.19 (vector alone 0.38). Task 4.7 (ADR 0039): HNSW query is the default vector scan; S5 met (hybrid per search median 22–24 ms, p95 35–42 ms).
- **XBRL (2026-11-26, `research/findings/xbrl-coverage.md`):** DART serves XBRL for all 180 regular filings, 159 with the notes; notes passages are the hardest for search (top-50 0.30 vs 0.63). Spike done (task 4.3a, 9 filings): facts explain 73–96% of numeric note cells, 86% of non-zero notes facts citable to one chunk, small values match by coincidence (up to 22%). ADR 0037 (accepted): staged go, a `get_facts` prototype + notes diagnostic set at step 6a, the `xbrl_facts` table only if they show a gain; facts with no clear chunk cited by the notes section + filing link, marked as DART data.
- **Corpus:** frozen as `evals/corpus_snapshot.json` (486 filings, as of 2026-11-25). Ingest never prunes snapshot filings; eval search is limited to them (ADR 0030). Step 7: decide whether the hosted ingest keeps them too.

## Carried over from step 2 (`research/findings/corpus-stats.md`)

- **Tiny event chunks:** 724 of 3,815 event chunks are one-cell heading tables (`【자기주식 취득금액 한도】`) cut off from their table; the title rule needs to cover one-cell tables. Fixed in task 3.6 (ADR 0032): 93 event chunks under 40 chars remain.
- **Event corrections on rerun:** an event has no period, so a later `[기재정정]` would sit beside the stored version. Fine for the frozen snapshot; the live app (step 7) needs a rule.
- **DS002/DS005 (structured report facts):** planned as a step 6b tool, decided by ADR then (`tasks/plan.md`, SPEC §15.5); task 3.4 includes ~8 questions on those topics.
- **Parser coverage check:** built in (task 2.8a). The ingest command fails any filing where raw sections or body tables never reach the parser; all 486 filings pass.
- **For query understanding (step 6a):** company aliases (NC = 엔씨소프트, LIG디펜스앤에어로스페이스 = LIG넥스원, 리가켐바이오 = 레고켐); resolve by stock code.
- **For `get_financials` (step 6a):** match accounts by `account_id` (names drift between years), look in `CIS` when there's no `IS`, banks need their own accounts; Q4 alone = FY `ytd_amount` − Q3's.
- **Pages:** decided (ADR 0025): citations show the page only for filings whose page breaks are per page (about 30 of 180, under ~6,000 chars per break); flag and threshold set in step 6a.
- **Eval design (ADR 0024):** sources carry a verbatim quote (recall by containment); layers compared on the same questions; held-out set is scored only at steps 7 and 9.
- **Near-duplicates:** 8% of top-10 slots repeat a listed passage from another filing (after task 3.6); owner's call: no change now, measure again after step 5 (SPEC §15 item 6).

## Open questions

- Before step 7: budget Supabase Pro ($25/month) for the hosted database; the corpus outgrows the free tier (ADR 0018).
- Step 4: a monthly API spending limit; no longer drives the embedding model (local, $0), still drives the task 4.9 query-rewrite row and step 6a.
- Step 7: where questions get embedded (BGE-M3 needs a server with ~1.1–2.3 GB RAM or a hosted endpoint); M5 CPU 43 ms median, cloud CPU unmeasured (ADR 0036).

## Environment

- DART key in `.env` (git-ignored). Cached filings: `data/raw/` (all 486 corpus filings; the 14 `[첨부정정]` finals with no document re-ask DART on each run). Local DB URL in `.env` as `SUPABASE_DB_URL`.
- GitHub: private repo `j00h0le/ask-dart` (`origin`); CI runs `scripts/check.sh full` on every push. Make it public later (e.g. step 7 demo) only on the owner's say-so.
- semgrep, gitleaks and osv-scanner installed via Homebrew; CI pins the same versions.
- Local Supabase: running (data kept across `supabase stop`); `supabase start` (Docker must be running); CLI v3.2 (Homebrew; commands target the local stack by default; hosted ones need `--remote`). DB tests: `supabase test db` (local only, not in CI).
