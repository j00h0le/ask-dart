# Reranker APIs: which to test for Korean filings

Date: 2026-11-28 · After task 5.1 (`reranker-spike.md`: local BGE-reranker-v2-m3 is too slow on a CPU and ranks overview prose above the tables that hold answers) · The owner asked for an API reranker. No decision yet: this note picks what to measure.

## What we need
- One Korean question + 50 candidates (median ~390 tokens, longest ~2,400; 82% markdown tables) → top 5–10, at p95 ≤ 1.5 s (S5).
- Few thousand searches a month, plus eval runs (~160 searches per development-set row).
- A score usable for a cutoff (task 5.4, and the evidence check in step 6a).

## The main finding: no public evidence answers our question
- **No independent benchmark scores the API rerankers on Korean**, let alone Korean financial tables. The only Korean head-to-heads are open-model cards on a small AutoRAG finance set (~114 questions, author-run): bge-reranker-v2-m3-ko 0.912, bge-reranker-v2-m3 0.877, jina-v2-multilingual 0.807 (Top-1 F1; https://huggingface.co/dragonkue/bge-reranker-v2-m3-ko). Allganize's Korean RAG set scores pipelines without rerankers.
- **The only independent cross-vendor board is English** (Agentset, GPT-5 pairwise judging, before the autumn 2026 releases): zerank-2 ≈ Cohere Rerank 4 Pro > Voyage 2.5 > … > bge-reranker-v2-m3 near the bottom; ~400–600 ms for 50 docs (https://agentset.ai/rerankers).
- **Our failure has a name in recent work.** "Semantically Similar, Yet Not Answerable" (arXiv 2607.17742, 2026): table retrievers "favor semantic volume over sufficiency"; dense retrievers put the target table first only 18.2% of the time, and judging *can this passage answer?* helps. Table-retrieval papers find LLM rerankers beat zero-shot cross-encoders on tables (NIFT-SQL, arXiv 2611.12731: top-100 table coverage 63% cross-encoder vs 92% 8B LLM, self-reported), at 10× or more the time.
- **No Korean vendor sells a score-and-sort reranker:** Upstage has none; Naver CLOVA Studio's "Reranker" returns a generated answer with cited documents, not scores (https://api.ncloud-docs.com/docs/en/clovastudio-reranker).

So the choice has to be made by measuring a short list on our own questions, the way the embedding model was chosen (ADR 0036).

## Candidates (prices checked 2026-11-28; one search ≈ 24k tokens)

| | Cohere Rerank 5 Pro / Fast | Voyage rerank-3 / -lite | Claude Haiku 5.5 as a listwise reranker | Qwen3-Reranker-8B (DeepInfra) | zerank-2 (ZeroEntropy) |
|---|---|---|---|---|---|
| Released | Oct 2026 | 2026-09-30 | in the stack (rewrites, step 6a) | 2025, open weights (Apache-2.0) | 2025–26 |
| Korean | **named**: "focus on English, Chinese, Korean, …" (docs) | 31 languages, list not published | strong Korean; same model as our query rewrites | "100+ languages" (authors) | vendor says Korean is in training data |
| Tables | claims JSON/tables/YAML and finance gains, no numbers | finance lead vs Cohere 4 (vendor) | reads the passage and judges answerability | not stated | not stated |
| Instructions | **no** ("doesn't support instructions that change how relevance is judged") | **yes** (kept from 2.5) | yes (it's a prompt) | yes | yes |
| Context | 32k per query+doc | 32k per pair, 1,000 docs | 200k+ total | 32k | 32k |
| Scores | 0–1, "consistent across queries and domains, so you can set one threshold" | 0–1, calibrated to rerank-2.5 | a ranking (or labels we define), not a calibrated score | logits | "calibrated" (vendor) |
| Price, 1k searches | **unverified**: no figure on Cohere's pages; third party says $0.05 / $0.02 per 1M (~$1.20 / $0.48); Rerank 4 was $2.50 / $2.00 | **$1.20 / $0.48**; first 200M tokens free (~8,000 searches) | ~$2.40 (+~30% for Korean tokenization) | ~$1.20 | $0.60–1.20 (vendor pages disagree) |
| Latency, 50 docs | ~600 ms (Rerank 4 Pro, Agentset) | ~600 ms (2.5, Agentset) | **unknown**: ~24k input tokens per search may exceed 1.5 s | unknown | p50 150 ms (vendor) |
| Data | kept 30 days; zero retention enterprise only | **used for training unless an admin opts out** (then zero-day retention; payment method needed; can't opt back in) | not used for training by default (commercial terms) | DeepInfra policy unchecked | unchecked |
| Verified here | ids, context, Korean, score claim, no instructions | price, free tokens, counting, limits, release, instructions, training opt-out | price (agent report) | price (agent report) | **no**: vendor site unreachable from here |

Ruled out: Pinecone's hosted bge-reranker-v2-m3 (1,024-token cap per pair, and it's the model that ranked prose over tables); Google Vertex ranking (1,024-token cap, Korean not confirmed); AWS Bedrock (500-token cap splits half our chunks; no Seoul region); Jina v3.5 and Contextual AI (non-commercial open weights; free tiers too small, no Korean evidence); Mixedbread (no standalone rerank API now); self-hosted GPU endpoints (always-on cost for a demo).

## Recommendation
**Measure three on the task 5.1 cache, then pick by the numbers:**
1. **Voyage rerank-3**: verified price, 200M free tokens cover every spike and eval run, and it takes an instruction, the lever the table literature points at (e.g. "a passage is relevant only if it contains the figure or fact that answers the question"), tested with and without. Opt out of training before sending any data.
2. **Cohere Rerank 5 Pro**: the only API that names Korean, and the score-consistency claim fits the cutoff in task 5.4. Needs its price confirmed in the dashboard first.
3. **Claude Haiku 5.5 listwise** (one call ranks the 50 by answerability): the approach the table research favours, no new vendor; latency is the open risk, so it is measured, not assumed.

Skip for now: Qwen3-Reranker on DeepInfra (a reasonable cheap fallback if 1–2 fail), zerank-2 (nothing verifiable from here).

**How it would run:** add an API backend to `research/spikes/reranker.py`: the 27 questions × 2 pools from the cached lists, so no database work; about 2M tokens per model, cents in total. Report R@5/R@10/R@20 paired against the hybrid order (as in task 5.1), p50/p95 latency for 50 candidates from here, and the score spread. These 27 questions pick the model; ADR 0041's keep rule then runs once on the 81 (task 5.3). A different model than ADR 0041's needs a new ADR that supersedes its decision 1.

**What the owner would need to approve:** Voyage and Cohere API keys in `.env`; spend (Voyage within its free tokens; Cohere and Haiku a few cents); calls over plain HTTPS with `httpx` (already a direct dependency in `pyproject.toml`), so no new dependency unless we prefer the vendor SDKs; and sending filing excerpts (public documents) and the test questions to these vendors.

## Could not verify
- Cohere Rerank 5's price (no figure on its pricing page or docs).
- Any vendor's Korean scores, or table-specific results with numbers.
- Latency from Korea or from this machine for any API (to be measured).
- ZeroEntropy's price, Korean support, and data policy (site unreachable).
- Whether Korean is among Voyage's 31 evaluation languages.

## Sources
Voyage: https://docs.voyageai.com/docs/pricing · https://docs.voyageai.com/docs/reranker · https://docs.voyageai.com/docs/faq · https://blog.voyageai.com/2026/09/30/rerank-3/ · Cohere: https://docs.cohere.com/changelog/rerank-v5 · https://docs.cohere.com/docs/rerank · https://cohere.com/pricing · https://cohere.com/enterprise-data-commitments · Others: https://agentset.ai/rerankers · https://arxiv.org/abs/2607.17742 · https://arxiv.org/pdf/2611.12731 · https://huggingface.co/Qwen/Qwen3-Reranker-4B · https://deepinfra.com/models/reranker · https://docs.pinecone.io/models/bge-reranker-v2-m3 · https://docs.aws.amazon.com/bedrock/latest/userguide/rerank-supported.html · https://platform.claude.com/docs/en/about-claude/pricing · https://huggingface.co/dragonkue/bge-reranker-v2-m3-ko

## Measured (2026-11-28): Cohere Rerank 5 Pro on the task 5.1 cache
The owner chose to test Voyage and Cohere (not Haiku). Run: `uv run python -m research.spikes.reranker api --vendor cohere` then `api-report` (per-call scores cached in git-ignored `data/processed/spike_cache/reranker_api_*.json`; raw results under `"api"` in `research/spikes/reranker_results.json`). The same 27 questions, 39 searches, the top 50 of each pool reranked against the question text, one call per search per pool (78 calls, trial key, paced to 10 per minute).

| Row | R@5 | R@10 | R@20 | Paired R@5 | Paired R@10 |
|---|---|---|---|---|---|
| 2ps (hybrid) | 0.457 | 0.522 | 0.756 | | |
| + local BGE (uncut, task 5.1) | 0.505 | 0.648 | 0.787 | +0.048 [−0.09, +0.20], 5 / 4 | +0.127, 7 / 3 |
| **+ Cohere Rerank 5 Pro** | **0.769** | **0.833** | 0.833 | **+0.312 [+0.10, +0.53], 12 / 3** | **+0.312 [+0.13, +0.50], 12 / 1** |
| 2ps-rq (hybrid, rewrites + question) | 0.664 | 0.731 | 0.889 | | |
| + local BGE (uncut) | 0.554 | 0.759 | 0.944 | −0.109 [−0.32, +0.09], 5 / 9 | +0.028, 5 / 4 |
| **+ Cohere Rerank 5 Pro** | **0.852** | **0.926** | 0.926 | **+0.188 [+0.00, +0.39], 8 / 3** | **+0.194 [+0.04, +0.36], 8 / 1** |

- **Latency (50 candidates, one HTTPS call from this machine):** median 568 ms, p95 798 ms, max 982 ms, so within S5's 1.5 s.
- **Scores spread out:** quartiles 0.10 / 0.19 / 0.34, 90th percentile 0.49, top 0.87, unlike local BGE's bunching at 0.8–0.93. That leaves room for task 5.4's cutoff.
- **It fixes most of BGE's table failures:** my-008 (expected table: hybrid 1, BGE 18, Cohere 2), my-009 (20 → 2), num-009 (27 → 1), num-001 (15 → 3), par-003 (all five sources at rank 1).
- **Its losses:** rq-008 (both sources, rank 1 → 22), my-010 (1 → 5–8), rq-006 (1 → 4), text-001's first source (5 → 8). These are worth reading before task 5.3.
- **On ADR 0041's rule, read here only as a signal** (the rule runs once on the 81 at task 5.3): on 2ps-rq the R@5 mean is +0.19 with its lower bound at 0.00, and R@10's at +0.04, so this sample would pass both bounds (≥ −0.03).

## Measured (2026-11-28): Voyage rerank-3, plain and with an instruction
Run after the owner added a payment method and opted out of training (zero-day retention). Same cache, same 78 calls per run. The instruction (`INSTRUCTION` in the script, sent before the question as Voyage's docs describe) says a passage is relevant only if it holds the specific figure, table row or statement that answers the question, not a general overview of the topic. It was written after seeing local BGE's failures on these same 27 questions, so its gain here may flatter it; it is frozen now, before any run on the 81.

| Row | R@5 | R@10 | R@20 | Paired R@5 vs pool | Paired R@10 vs pool |
|---|---|---|---|---|---|
| 2ps (hybrid) | 0.457 | 0.522 | 0.756 | | |
| + Cohere Rerank 5 Pro | 0.769 | 0.833 | 0.833 | +0.312 [+0.10, +0.53], 12 / 3 | +0.312, 12 / 1 |
| + Voyage rerank-3 | 0.741 | 0.833 | 0.870 | +0.284 [+0.09, +0.48], 10 / 1 | +0.312, 12 / 1 |
| + Voyage rerank-3 + instruction | **0.796** | **0.870** | 0.870 | +0.340 [+0.15, +0.54], 12 / 1 | +0.349 [+0.20, +0.52], 12 / 0 |
| 2ps-rq (hybrid, rewrites + question) | 0.664 | 0.731 | 0.889 | | |
| + Cohere Rerank 5 Pro | **0.852** | 0.926 | 0.926 | +0.188 [+0.00, +0.39], 8 / 3 | +0.194 [+0.04, +0.36], 8 / 1 |
| + Voyage rerank-3 | 0.815 | 0.926 | 0.963 | +0.151 [−0.04, +0.35], 8 / 3 | +0.194 [+0.06, +0.35], 7 / 1 |
| + Voyage rerank-3 + instruction | 0.815 | **0.944** | **0.963** | +0.151 [−0.04, +0.35], 8 / 3 | +0.213 [+0.09, +0.36], 7 / 0 |

**Head to head, Voyage + instruction minus Cohere:** 2ps R@5 +0.028 [−0.09, +0.12], R@10 +0.037; 2ps-rq R@5 −0.037 [−0.17, +0.07] (2 better, 2 worse), R@10 +0.019 [−0.06, +0.11]. **A tie on this sample:** every difference is within ±0.04 and every interval crosses 0. Where they differ on 2ps-rq: Voyage fixes Cohere's two worst cases (rq-008 22 → 7, my-010 5–8 → 1) and tops my-008 and my-009; Cohere does better on num-004 (1 vs 5), fu-005 (1 vs 5), ev-007 (2 vs 6) and text-001's second source (3 vs 18).

| | Cohere Rerank 5 Pro | Voyage rerank-3 + instruction |
|---|---|---|
| Quality here | tied | tied (slightly ahead at R@10 and R@20, behind at R@5 on 2ps-rq) |
| Latency, 50 candidates | p50 568 ms, p95 798 ms | p50 428 ms, p95 614 ms (the plain run's p95 1,214 ms includes waits from a 429 while the new limit took effect) |
| Score spread | 0.01–0.87, median 0.19; "consistent across queries" (vendor) | 0.34–0.93, median 0.55: narrower, so a cutoff has less room |
| Price | **unverified** (no figure on Cohere's pages) | $0.05 per 1M tokens (~$1.20 per 1k searches), first 200M free (~8,000 searches) |
| Keys and limits | trial: 10 per minute, 1,000 calls a month, no commercial use; a production key for step 7 | standard limits now (payment method on file) |
| Data | kept 30 days | zero-day retention (opted out) |
| Instructions | not supported | supported; the lever for table answers |
| Korean | named in docs | not named |

**Spend:** Cohere: 79 trial calls (no charge). Voyage: about 4M tokens within the 200M free.

## Cutoff separation, and the decision (2026-11-28)
A doubt review of the owner's pick (Voyage + instruction) pointed out that the overall score spread doesn't show whether a cutoff separates the right passages from the rest. So separation was computed from the cached scores, with no API spend. Positives are the top-50 chunks that hold an expected source; negatives are the other top-50 chunks. The cutoff is the highest that keeps an expected source above it for ≥ 95% of sub-questions with one in the top 50 (the task 5.4 method).

| Run | Pool | AUC (expected vs others) | Cutoff | Others above the cutoff | Median score: expected / others |
|---|---|---|---|---|---|
| Cohere Rerank 5 Pro | 2ps | 0.854 | 0.311 | 26% | 0.453 / 0.173 |
| Cohere Rerank 5 Pro | 2ps-rq | 0.851 | 0.311 | 28% | 0.453 / 0.187 |
| Voyage rerank-3 | 2ps | 0.886 | 0.617 | 22% | 0.736 / 0.504 |
| Voyage rerank-3 | 2ps-rq | 0.885 | 0.616 | 23% | 0.735 / 0.517 |
| Voyage rerank-3 + instruction | 2ps | 0.896 | 0.626 | 23% | 0.751 / 0.536 |
| Voyage rerank-3 + instruction | 2ps-rq | 0.889 | 0.626 | 25% | 0.751 / 0.551 |

Voyage separates slightly better, despite its narrower overall range, and its cutoff sits at the same value on both pools. The instruction shifts Voyage's scores up by about 0.02–0.03, so a cutoff is tied to the instruction text.

The review also found these, all carried into ADR 0043:
- **Voyage + instruction would miss ADR 0041's floor on this sample.** Its R@5 lower bound on 2ps-rq is −0.043, against −0.03. Cohere's is 0.000.
- **The instruction leaves 2ps-rq's R@5 unchanged** (0.815 both ways).
- **Selection bias:** the API choice, the instruction and the vendor were all fitted on these 27 questions, which sit inside the 81 that judge. So task 5.3 also reports the 54 questions outside the spike.

**Decision:** Voyage rerank-3 with the frozen instruction (owner, 2026-11-28; ADR 0043). The pick rests on operational grounds after a recall tie: verified price, free tokens, zero-day retention, no trial caps. Separation also favours Voyage slightly.
