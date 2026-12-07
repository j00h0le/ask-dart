# ADR 0077: `get_table` takes a passage id, split pieces say so, and the labelled render is measured

Date: 2026-12-05 · Status: accepted (owner, 2026-12-05); the staged agent's record (ADR 0078) · Task 6b.13 · Tier 2 · Amends ADR 0042 decision 2 · Builds on ADR 0060, 0075

## Context
- ADR 0042 decision 2 named the tool `get_table(filing, table_no)`. The research loop never sees a `table_no`: search results, section reads and the evidence show each passage by its `rcept_no#chunk_index` id only.
- 3,969 of 114,221 stored tables are split into pieces (at most 64; the chunker repeats the caption and header rows on every piece, ADR 0017). The header rows aren't stored, only the chunker knew them.
- ADR 0060 decision 8 keeps "`get_table` + labelled render (vs. the plain table)" only if it earns its place on the number metric, with at most two indicative reads during the step.

## Decision
1. **Input:** `get_table(passage)`, the source id of any piece of the table. Code reads every chunk of that filing with the same `table_no`, in chunk order, at most 10 pieces, the rest named as unread. The filing opens under ADR 0075's scope rules (gold filings only in an oracle run), with a basis the question wrote.
2. **Evidence as a read** (ADR 0075 decision 3–4): one search result with `read` = the table's section path, one unscored passage per piece, graded like a section read. The model sees the caption and header once; the evidence keeps each piece whole.
3. **Render switch** `table_render` (`Deps`, `evals.answer --table-render`): `plain`, the stored table; `labelled`, each data row written as `- row label | column label: value; ...` at read time (the stored index unchanged); `off`, no `get_table`, for checkpoint 6b's leave-one-out read. Header rows are inferred: a row right after the separator whose value cells are all filled and none a number, up to five rows in all; a header row spanning every value column is written once above the rows.
4. **Split pieces say so** (added after read 1, owner, 2026-12-05): while `get_table` is on, a search or section passage that is one piece of a split table carries `(table piece k of n: get_table for the rest)` in its heading, from one grouped lookup per result; a failed lookup drops the marks, never the passages. Read 1 found the tool called on 1 of 64 questions: nothing told the model a passage was part of a larger table.
5. **Measured in two reads, fixed before either ran** (owner, 2026-12-05): read 1, labelled vs plain, both with `get_table`, picks the render; read 2, the winning render in a fresh run (with the marks) vs `off`, decides whether `get_table` stays. Both arms on one commit, 1 run each, the 64 Korean development questions with gold figures, metric `number`, judged so confidently wrong is seen beside it. ADR 0060 decision 8's rule (gain ≥ 0.02, lower bound ≥ −0.03); a `compare` warning that the arms differ in models, prompts, judge or context figures, or an incomplete run, voids a read (both arms run from the same uncommitted tree, which `compare` also notes).

## Alternatives
- **`(filing, table_no)` as ADR 0042 wrote it:** the model would need table numbers it is never shown; adding them to every passage changes search's output for one tool.
- **Re-derive header rows from the cached ZIPs, or store them:** a re-ingest or a migration for an inferred field the render can mostly guess; not worth it before the render has shown a gain.
- **One read, `get_table` + labelled vs `off`:** the task asks for the render against the plain table; two reads keep both questions within ADR 0060's limit, without a third comparison that picks the best arm.

## Consequences
- Known limits: the number metric checks that the asked gold figures appear, not that no wrong figure does; 1 run per arm detects only a gain of a few questions (one question is 0.016); the render's rules were tuned on a handful of random stored tables, not the eval's, but every read is in-sample; the `off` arm's tool list is one tool shorter; generate shows each passage cut to 1,500 characters (`MAX_PASSAGE_CHARS`) whatever the render.
- The trace counts a table read under `sections_read`. The marks cost one indexed query per search or read that shows a table piece; with `get_table` off, none.
- Doubt cycle (one, fresh context, on the measurement): 11 findings. Taken: judged runs (the metric rewards listing more figures), two reads instead of three with a best-arm pick, read 2 on a fresh run, warnings void a read, `get_table` calls counted per arm. Noted: low power, in-sample tuning, the `off` arm's shorter tool list, later components read against this default. Cross-model offered; the owner skipped it.

## Outcome
Both reads failed ADR 0060 decision 8's rule ([results](../../evals/results/README.md#task-6b13-get_table-and-its-render-adr-0077)): read 1 kept plain over labelled, and read 2 kept `get_table` off. `TABLE_RENDER` defaults to `off`; the tool, the render and the marks stay behind the switch for checkpoint 6b's binding leave-one-out read and step 9's ablation rows. The tool was called on 1–2 of 64 questions per run, so neither read says much about the tool itself.
