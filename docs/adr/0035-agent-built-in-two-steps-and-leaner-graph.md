# ADR 0035: The agent is built in two steps, with a plain-pipeline baseline and a leaner graph

Date: 2026-11-25 · Status: accepted (owner, after the outside review of checkpoint 3) · Amends ADR 0014 (agent shape), SPEC §10.2–§10.3, §13 · Extended by ADR 0037 (XBRL facts, loose fact citations), 0039 (filtered scan), 0040 (table embedding text), 0041 (reranker gate) · Amended by ADR 0042 (tool set), 0060 (A10 and the component keep rules), 0078 (6b no longer has to beat 6a; 6a's pipeline is v1)

## Context
The outside review after checkpoint 3 (see ADR 0034) found problems in the agent plan:
- **Step 6 was one huge step.** It covered query understanding, routing, planning, parallel loops, evidence check and retry, generation, verification, memory, FastAPI, streaming, guardrails and Langfuse, and produced no answer until all of it worked. So it couldn't be learned early whether quote recall predicts answer quality.
- **The agent was never compared with plain RAG.** ADR 0014 dropped the v1/v2 comparison for one system with ablations. Ablations switch off one component at a time, so "the agent vs. a straight pipeline on the same questions", the number reviewers find most persuasive, was never produced.
- **Steps that could each drop evidence added up:** the reranker cutoff, an LLM evidence check with retries, the best-effort step, then LLM claim verification. On top of that, contextualise and understand were separate model calls, and the plan made one loop per company × period, even though `get_financials` can fetch several periods in one call. The reviewer estimated 20–40 model calls for a complex question (not measured) and a real risk to A4 (false refusals ≤ 10%).
- **The vocabulary gap is the main miss** (everyday words vs. report terms; English 0.03 at R@10), and the cheapest fix, rewriting the query in report terms, wasn't planned or measured.
- **The standard table of contents was unused.** Every 사업보고서 follows the same regulator-set sections I–XII. Search can filter by section (`section_prefix`), but no tool let the agent browse sections the way analysts read reports.
- **Number citations had a gap.** SPEC promised that `get_financials` returns each figure's report location, but DART's structured financials carry none, and no design maps a figure to a stored chunk. Without one, A1 (every citation points to a stored passage) breaks for numbers.
- **Filtered vector search** with an approximate index can return too few rows. The index finds neighbours first and filters after, and a company-period slice is only about 300–1,500 chunks.
- **Number-heavy tables** (82% of chunks are tables, 65% sit under III. 재무에 관한 사항) are known to embed poorly.

## Decision
**Step 6 becomes two steps, each with a checkpoint and a full eval:**
- **6a, plain pipeline:**
  - understand (typed query form, company/period resolution in code, ask back or refuse) → search per sub-question (no loop) → generate with citations → verify claims;
  - the model-call layer, conversation memory, the AI judge, the probe set (ADR 0034) and the number-citation design;
  - the answer-level eval runs here first. This is the **plain RAG + query understanding** baseline.
- **6b, the agent:**
  - router, planner, research loops with tools, evidence check and retry, best-effort step;
  - FastAPI with streaming, guardrails, Langfuse and Docker;
  - each component kept only if it beats 6a on the same questions.
- **New answer target A10:** on comparison and multi-year questions, the full agent's answer accuracy beats 6a in a paired comparison with the 95% interval above 0. Otherwise the agent is simplified until it does. 6a stays in the ablation table as its own row.

**A leaner graph (SPEC §10.3):**
- **Understand absorbs contextualise:** one structured call turns a follow-up into a standalone question, fills the query form, and writes **1–3 search queries in the filings' Korean terms** (also for English questions). Step 4 measures the rewritten query as its own eval row (an LLM call on the 103 development questions, cached to a file so reruns are free and repeatable). The model and its spend need the owner's OK first.
- **The planner splits only where tools can't batch:** `get_financials` takes several periods (and companies) in one call. Text search is split per company × period.
- **The evidence check is rules first:** a sub-question passes when a reranked passage clears the score cutoff or `get_financials` returned the figure. The LLM grades only unclear cases. Retries stay ≤ 2, enforced in code.
- **Section tools:** `list_sections(filing)` and `read_section(filing, section_path)` let the agent open a section, such as II. 사업의 내용, the way an analyst would. This also covers "search small, read big" (SPEC §15 item 4). Query understanding may also set `section_prefix` on a search.

**Number citations:** a figure from `get_financials` is cited by mapping (account label, period, basis) to the statement table's chunk in the same filing (`table_no` and row). Designed with an ADR in 6a. When no chunk matches, the citation names the statement section, links the filing on DART, and is marked as from DART's structured data; A1 is reported with these counted separately.

**Step 4 measured options:**
- **How tables are embedded:** full text vs. caption, header and row labels without the number cells, plus whether XBRL notes tables are embedded at all. Decided by the eval, keyword index unchanged.
- **Filtered vector search** uses pgvector's iterative index scans (pgvector 0.8; the local stack has 0.8.2), or an exact scan for small filtered slices. Checked against S5. *Settled at task 4.7 (ADR 0039): the HNSW query by default (ef_search 1000), the planner compares whole slices on narrow filters and reads the index on wide ones, exact fallback when fewer than k rows come back; S5 met (row 2ps hybrid per search median 24 ms, p95 42 ms).*

## Alternatives
- **Keep step 6 whole.** Rejected: the first answer-level number would arrive only after every agent component works, and the agent would have no baseline to beat.
- **Bring back the v1/v2 split as two products (pre-ADR 0014).** Rejected: 6a is a build stage and a baseline row, not a second product; the deployed app is still one system.
- **LLM evidence grading on every sub-question.** Rejected as the default: it adds a model call per sub-question and is one more place to drop evidence. Rules settle the clear cases.
- **No query rewriting; rely on vector search for wording.** Rejected without a measurement: rewriting may close the gap for less money, and the layer table should show which helps.

## Consequences
- Build order: 6a then 6b, each with a checkpoint and a full eval; step 7 still deploys the 6b system.
- 6a's checkpoint is the first answer-level eval. It confirms or moves the draft answer targets A1–A9 (SPEC §2), and A10 is checked at 6b.
- Fewer model calls per question: contextualise merged, rule-based evidence checks, batched financials.
- Two new tools and a figure-to-chunk mapping to build and test in 6b and 6a respectively.
- Step 4 gains two measured options (table embedding text, filtered-scan setting) and a query-rewrite row, which needs a model choice and the owner's OK on its spend.
