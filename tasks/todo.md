# Tasks

The only place work gets ticked. Each task ends with one commit (change + tests + ticked boxes + a 1–3 line done note). Phases and the outline for later steps: `tasks/plan.md`. Finished steps (1–4, setup) move to `tasks/done.md` at their checkpoint.

Each task's `Skills:` line lists what to load before starting it, on top of the `/build` pair (`agent-skills:incremental-implementation` + `agent-skills:test-driven-development`), which every task uses even when started without `/build`.

Commands used below: `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .` (exist after task 0.1).

---

## Build step 5: Reranker (branch `step5/reranker`)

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
- [ ] The owner approves; `step5/reranker` merged to `main`
- Skills: `/review` (`agent-skills:code-review-and-quality`), `/code-simplify` (`agent-skills:code-simplification`)

---

Later build steps (6a–10): tasks are added here from `tasks/plan.md` when each step starts.
