# State

Current status only. Replace these lines when a step ends; don't append. History lives in git and `tasks/todo.md`.

- **Phase:** Build
- **Step:** Build step 5 (reranker), not started; build step 4 merged to `main` 2026-11-27 (checkpoint 4 approved). Step 4 result, row 2ps (hybrid, BGE-M3 + keyword, RRF k = 40, vector × 2): R@10 0.61, R@20 0.78, R@50 0.90, search p95 39 ms (S1, S2, S5 met); report-term rewrites + question R@10 0.76–0.80, R@50 0.91–0.97, English 0.19 → 0.78+. Targets for step 5 (ADR 0034): S1 on the `ps` rows (Korean, English reported); S3 reranked top 50 R@10 ≥ 0.65 and ≥ 0.80 × R@50 (0.72 for row 2ps); S5 reranking 50 candidates p95 ≤ 1.5 s. Agent plan (ADR 0035): 6a plain pipeline then 6b agent (must beat 6a). Local DB: 486 filings, 151,413 chunks (all with a BGE-M3 `full` vector; `chunk_embeddings` 813 MB incl. its 390 MB HNSW index), 41,509 financial lines.
- **Next:** `/agent-skills:plan` (not the bare `/plan`, which is Claude Code's plan mode) for build step 5 on a new branch `step5/reranker`: write tasks 5.x into `tasks/todo.md` from `tasks/plan.md` Phase 4 (two multilingual rerankers tested, ADR; top 50 of hybrid reordered (100 tested); top k with score cutoff; checkpoint 5 with rows 3, 3p, 3s, 3ps). Carried from step 4: escape `<`/`>` when visitors' questions go into prompts (step 6a); near-duplicates measured again after step 5.
- **Step 5 keep rule (owner agreed 2026-11-27, before any reranker runs; first task of `/agent-skills:plan`: a fresh-context doubt review of this rule, findings in the step 5 ADR):** the reranker is scored on two rows: **3ps** (row 2ps reranked, question text as typed; ADR 0034's targets row) and **3ps-rq** (the Haiku 5.5 rewrites + question pool, `evals/rewrites/claude-haiku-5-5.rw-1.jsonl --with-question`, reranked against the original question). It stays only if it passes S1 and S3 on 3ps **and** doesn't lose on 3ps-rq (paired R@10 mean ≥ 0, interval not wholly below 0). If the two rows disagree, the owner decides from both, recorded in the ADR. The score cutoff is tuned on both rows and how far it moves is reported. Why: step 6a searches rewrites + question, not the typed question alone (task 4.9), and rewrites and a reranker may fix the same wording gap, so 3ps alone could keep or drop the reranker wrongly (the ADR 0034 lesson: don't score only a search the agent won't run).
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

- Before step 7: budget Supabase Pro ($25/month) for the hosted database; the corpus outgrows the free tier (ADR 0018; measured at checkpoint 4: ~1.3–1.4 GB fresh, ~17% of Pro's 8 GB).
- Step 6a: a monthly API spending limit (task 4.9 spent $0.31 on 2 × 97 rewrites).
- Step 7: where questions get embedded (BGE-M3 needs a server with ~1.1–2.3 GB RAM or a hosted endpoint); M5 CPU 43 ms median, cloud CPU unmeasured (ADR 0036).

## Environment

- DART and Anthropic keys in `.env` (git-ignored). Cached filings: `data/raw/` (all 486 corpus filings; the 14 `[첨부정정]` finals with no document re-ask DART on each run). Local DB URL in `.env` as `SUPABASE_DB_URL`.
- GitHub: private repo `j00h0le/ask-dart` (`origin`); CI runs `scripts/check.sh full` on every push. Make it public later (e.g. step 7 demo) only on the owner's say-so.
- semgrep, gitleaks and osv-scanner installed via Homebrew; CI pins the same versions.
- Local Supabase: running (data kept across `supabase stop`); `supabase start` (Docker must be running); CLI v3.2 (Homebrew; commands target the local stack by default; hosted ones need `--remote`). DB tests: `supabase test db` (local only, not in CI).
