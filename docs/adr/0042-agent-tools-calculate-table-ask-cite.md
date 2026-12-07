# ADR 0042: Agent tools gain `calculate`, `get_table`, ask-back from the loop, and citations built in code

Date: 2026-11-28 · Status: accepted (owner, 2026-11-28); amended by ADR 0063, 0078 (v2 has its own five tools) · Amends ADR 0035 (the 6b tool set) and SPEC §2 (ablation list), §7, §10.3, §15 item 4

## Context
- ADR 0035 kept the 6b tool set small: `search_filings`, `get_financials`, `list_filings`, `list_sections`, `read_section` (plus `get_facts` / `get_report_facts` if their ADRs adopt them). Deterministic work went into fixed code steps rather than model-chosen tools: companies and periods are resolved in code inside query understanding, and ask-back happens only there.
- A review of the stack against common production RAG tool sets (owner, 2026-11-28) found four gaps that the fixed steps don't cover:
  1. **Arithmetic is the model's.** Generation shows calculated figures (영업이익률, growth, sums across years) with their inputs, and verification recomputes them afterwards. A wrong sum is caught only after the answer is written, and then the claim is dropped rather than fixed.
  2. **Tables arrive in pieces.** 82% of the corpus is tables; long tables are split into chunks (task 3.0's pieces record their parent row). `read_section` returns a whole section, often far more than the one table needed; SPEC §15 item 4 deferred a table expansion until 6b's eval showed a need.
  3. **Ask-back only before research.** An ambiguity found mid-research (two share classes, a restated year, consolidated vs. separate figures that disagree) has no way back to the user except a partial answer.
  4. **Citation text is the model's to type.** The model writes numbered citations; a mistyped section path or link is caught only by verification.
- Three other tools from that review already exist under other names and are not added: company/period resolution (code inside query understanding, stricter than a tool), a comparison tool (`get_financials` already takes several companies and periods in one call), and an events tool (`list_filings` already lists events by date and type).

## Decision
1. **`calculate(op, inputs)`**: a fixed set of operations (sum, difference, ratio, percent change, CAGR, Q4 = FY − Q3) over named inputs, each input a figure returned by a tool with its source id. Evaluated in code with exact decimals and explicit units; returns the result, the formula and the input source ids. Generation must take every derived figure from `calculate`; verification still recomputes. No free-form expressions, no code execution.
2. **`get_table(filing, table_no)`**: one whole table (header row, unit, section path, every piece rejoined in order) with one source id per piece. It replaces the table expansion that SPEC §15 item 4 held back.
3. **`ask_user(question, options)` from the research loop**: the same LangGraph `interrupt` that query understanding uses, at most once per question (cap in code); a question asked counts as the clarify outcome. On a timeout or no reply, the loop continues with the stated default (e.g. consolidated) and the answer says which it used.
4. **Citations built in code**: every tool result carries source ids; the model cites ids only; code renders each citation (section path, DART viewer link, the page where ADR 0025 allows it). An id the model invents fails validation, and that claim is dropped.
5. Each new tool is **kept only if it earns its place**: the step 9 ablations switch `calculate`, `get_table` and loop ask-back off one at a time; 6b compares them with 6a like every other component.

## Alternatives considered
- **Keep ADR 0035's tool set.** Rejected by the owner: the four gaps above hit number accuracy and table questions, the system's two hardest areas.
- **A general code-execution tool for arithmetic.** Rejected: a large attack surface (filing text is untrusted) for what a handful of operations covers.
- **Resolution, comparison and events as their own tools.** Not added: each duplicates an existing step or tool (see Context).
- **Citations in the model's own text, checked afterwards (as before).** Rejected: an id is cheaper to validate than a typed path and link.

## Consequences
- 6a gains the citation renderer and source ids (generation already needs them); `calculate` is built in 6a too, since generation and the number check use it. 6b adds `get_table` and loop ask-back.
- More tools mean a longer fixed prompt part (cached, SPEC §10.3) and more ways to misuse a tool: each input is validated in code; unit tests cover every operation, units and invalid ids.
- The ablation list (SPEC §2 item 5, plan phase 9) gains three rows.
