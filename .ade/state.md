# State

Current status only. Replace these lines when a step ends; don't append. History lives in git and `tasks/todo.md`.

- **Phase:** Build
- **Step:** Build step 4 (vector search + RRF) on branch `step4/vector-search`. Tasks 4.0–4.5 done. 4.0–4.1 (2026-11-25) came from an outside review after checkpoint 3: retrieval scored per sub-question (`evals.run --split`), recall@50, quote guard; row 1ps (period filters, per sub-question) R@10 0.37, R@50 0.65 is the targets baseline. Targets restated (ADR 0034): S2 R@50 ≥ 0.80, R@20 ≥ 0.65; S3 reranked top 50 R@10 ≥ 0.65 and ≥ 0.80 × R@50. Agent plan changed (ADR 0035): step 6 is 6a plain pipeline then 6b agent (must beat 6a), leaner graph, section tools, figure-to-chunk citations. Embedding model: BGE-M3 (ADR 0036, 2026-11-26): on 20 questions hybrid R@10 0.59 vs keyword 0.39; KURE-v1 slightly worse; Solar dropped; kept conditional on the full-set run (4.6). Local DB: 486 filings, 151,413 chunks, 41,509 financial lines.
- **Next:** checkpoint 4a (the owner reviews slice rows, `/review`, OK to embed the full corpus). Task 4.5 done 2026-11-26: `search_hybrid` (keyword + vector top 100 each, RRF k = 60, per-layer ranks on each hit). Slice rows on 10 questions (`evals/results/README.md`): keyword R@10 0.23 / R@50 0.50, vector 0.55 / 0.68, hybrid 0.33 / 0.90; hybrid's top 10 is worse than vector alone (paired −0.27 [−0.54, −0.02]), its top 50 the best pool; open question for the owner below. Task 4.4: `search_vector` (exact scan by default, `hnsw` opt-in; task 4.7 decides). Slice embedded (task 4.3): 삼성전자, 클래시스, KB금융, 21,100 chunks; embed job `uv run --group embed python -m backend.ingest.embed`; a re-ingest keeps vectors of unchanged chunks. Full corpus ≈ 6.1 h locally, waits for checkpoint 4a; task 4.9 needs the owner's OK on spend. Floor guard refined (2026-11-26, owner's OK): an assertion replaced in the same diff hunk is listed for review, not failed.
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

- Checkpoint 4a: RRF (k = 60, equal weights) drops vector-only hits near the top on the slice; keep as specified and let task 4.6 decide on the full set, or measure a weighted/shallower fusion first. Step 5's reranker sees the top 50, where hybrid is best.
- Before step 7: budget Supabase Pro ($25/month) for the hosted database; the corpus outgrows the free tier (ADR 0018).
- Step 4: a monthly API spending limit; no longer drives the embedding model (local, $0), still drives the task 4.9 query-rewrite row and step 6a.
- Step 7: where questions get embedded (BGE-M3 needs a server with ~1.1–2.3 GB RAM or a hosted endpoint); M5 CPU 43 ms median, cloud CPU unmeasured (ADR 0036).

## Environment

- DART key in `.env` (git-ignored). Cached filings: `data/raw/` (all 486 corpus filings; the 14 `[첨부정정]` finals with no document re-ask DART on each run). Local DB URL in `.env` as `SUPABASE_DB_URL`.
- GitHub: private repo `j00h0le/ask-dart` (`origin`); CI runs `scripts/check.sh full` on every push. Make it public later (e.g. step 7 demo) only on the owner's say-so.
- semgrep, gitleaks and osv-scanner installed via Homebrew; CI pins the same versions.
- Local Supabase: running (data kept across `supabase stop`); `supabase start` (Docker must be running); CLI v3.2 (Homebrew; commands target the local stack by default; hosted ones need `--remote`). DB tests: `supabase test db` (local only, not in CI).
