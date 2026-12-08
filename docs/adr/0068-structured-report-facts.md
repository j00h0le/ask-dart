# ADR 0068: Structured report facts (DART DS002 / DS005) are built in step 6b

Date: 2026-12-03 · Status: accepted, option A (owner, 2026-12-03); amended by 0072, 0078 (no keep read; a v2 tool) · Task 6b.10 · Tier 1 · Relates to ADR 0021, 0037, 0049, 0060, 0063, 0065

## Context
- **What DART serves as data:** DS002 (30 endpoints from regular reports) and DS005 (36 event types).
  - The guide was checked 2026-12-03 (`research/findings/dart-api.md`).
  - DS002 is keyed by (`corp_code`, `bsns_year` from 2015, `reprt_code`) and returns `rcept_no` and `stlm_dt`. DS005 takes a filing-date range and has no base date.
  - 증자(감자) 현황 returns only decreases.
  - 직원 현황 comes per 사업부문 and 성별, with no company total.
- **6b.3's misses** (`2026-12-03T000012`), counting a miss as an outcome that is not ok or a judge verdict that is not correct:
  - 61 in all (45 development, 10 probe, 6 notes).
  - 13 have gold resting on these items: my-001, my-001-en, my-002, my-006, my-007, num-006, my-003-en, text-003, text-003-en, ev-002, ev-004, ev-006, pr-d2-t.
- **One simple-route agent run** (checkpoint 6b-B, `2026-12-03T211645`; indicative), going by the judge's `missing` fields:
  - It got 6 of the 13 right.
  - **Still missing fields these items give:** my-001-en's 2024 headcount, text-003's key audit matters, my-006's stakes, ev-002's decision split and the shares bought in 2024 (also the oracle's gaps), and ev-004's latest trust contract (it picked 2024-09-24, not 2024-11-12).
  - **Lost from 6b.3 on the same items:** num-004 (dividend per share), pr-c1-t, ev-001 (the buyback decision's size, amount, period and method) and my-004 (that every audit opinion was 적정). ev-006's number check fails.
  - **Out of reach:** pr-d2-t (headcount found, the calculation missed) and my-003-en (wrong framing in every arm).
  - **Likely gains:** about seven: my-006, ev-002, ev-004, ev-001, my-004, my-001-en, text-003.
- **A10:** among its 30, my-001, my-002, my-003, my-004, my-005, my-006, my-007 and cmp-007 rest on these items. my-004 and my-006 are partial in the agent run: about two questions of headroom, from one run.
- **The binding keep read (ADR 0060 decision 8):**
  - Leave-one-out from the full agent at checkpoint 6b on the 8 Korean development questions tagged `ds002`, both arms run 3 times (decision 10).
  - Counts rule: at least 2 better and none worse, at a per-question mean difference of at least 1/3, guards holding.
  - In the run above, num-004 and ev-002 are partial. Both are covered by these fields (dividend per share; the decision's split). The other 6 are correct, and my-001 and num-006 only just flipped.
  - So the room is at least two questions, and it is a lower bound from one run. The targets are fixed, and ADR 0060's alternatives rejected reading facts on 6b.3's misses.
- ADR 0063 (accepted, build deferred) reads headcount, shares and dividends from stored table text.

## Decision
**Option A, build in 6b (chosen by the owner).** Tasks 6b.10d–e run after 6b.11 and before checkpoint 6b-C, then the binding read judges it at checkpoint 6b.
- About seven likely gains, two of them on A10. A missed A10 stays missed (ADR 0060 decision 7), and A10 is the step's headline.
- The read's two partial targets are both covered by the fields.

**Option B, not in 6b (not chosen).** A later build needs a new ADR, read on the same `ds002` targets; any other read is in-sample description. Its held-out reads aren't out of sample (step 7's run will have been read; ho-005, ho-009 and ho-018 are tagged `ds002`). With no such ADR, step 9's ablation row and SPEC §15 item 5 say "not built".

**Design:**
- **Items:**
  - DS002: 직원 현황, 최대주주 현황, 배당, 주식의 총수, 자기주식 취득 및 처분, 회계감사인 (with `core_adt_matter`).
  - DS005: 자기주식 취득 결정, 신탁계약 체결 결정, 유상증자 결정 (detail pages read), plus 처분·해지·회사합병 결정 once their pages are read.
- **Fetch:**
  - A `report_facts` table: `rcept_no`, item, base date (DS002) or filing date (DS005), key, value, unit, raw row.
  - Cached in `data/raw/`; about 1,000 calls, far under the limit.
  - Only rows whose `rcept_no` is a stored filing are kept, and mismatches are logged. A correction (정정) is kept only if it is the stored filing.
- **Company headcount:** rows summed only when no 사업부문 and 성별 pair repeats and every row is 남 or 여. ADR 0063's check that rows add up to a printed total is lost, because the API gives no total.
- **Tool:** `get_report_facts(company, period, item)`, under ADR 0065's scope rules, one source id per fact. DS005 items are listed by date, so "the latest" is decided by code.
- **Citation:** the item's standard section path plus the DART viewer link (ADR 0021), marked as DART data.
  - The source kind is `dart_data` with a label of its own. `citations.py` today labels it "구조화 재무데이터", so the label changes, and the answer eval counts report facts apart from `get_financials`.
  - It does not reuse ADR 0037's chunk citation: ADR 0049's mapping is untested outside statement sections, and ADR 0037 found coincidental matches under 1,000 in up to 22% of tries.
- **Number checks:** a 명 or 주 amount in a claim citing a fact must match it in code (ADR 0063 decision 9, triggered by the fact's source id). % is a new extension with the same rule.
- ADR 0063's readers for these items are superseded when option A's build lands.

## Alternatives considered
- **DS002 only, in place of 6b.3b.** Misses ev-001, ev-002 and ev-004's event fields.
- **Reject with no design.** The failure write-up and the deployed app's figure checks still want it.

## Consequences
- **Option A:** a migration and DART fetch (Tier 1, owner's OK on the migration), a tool, citation and number-check work, and the binding read's $2.2 and 20M Voyage tokens, plus two indicative reads to be priced. The read may still drop it.
- **Option B:** 6b keeps its schedule and that row leaves the plan. The failure write-up lists the likely gains as "structured data available, not used".
- Step 7's hosted ingest fetches these facts only under option A.
