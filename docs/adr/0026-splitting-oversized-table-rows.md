# ADR 0026: Splitting oversized table rows; header rows, long merged cells and in-table units

Date: 2026-11-25 · Status: accepted (owner, task 3.0) · Amends ADR 0017 (table splitting) and ADR 0006 (merged cells)

## Context
ADR 0017 split big tables by rows and never cut a row. After step 2, 1,808 chunks (1% of 175,639) were over the 3,000-character table limit, up to 23,976. Before writing a rule, the oversized chunks were measured (all are a single row with the header repeated above it):
- **~950 had a long "header".** A table without `<THEAD>` uses its first row as the markdown header, and every split piece repeats it. When that first row is really prose (LIG디펜스앤에어로스페이스's 정관 신주인수권 row, ~4,000 characters), every piece goes over the limit.
- **Merged prose cells were written several times.** ADR 0006 repeats a merged cell's text in every position it covers. A 1,350-character cell over 3 columns became a 4,082-character line. The 회사분할결정 label `1. 분할방법` repeated the same way, which is harmless because it's short.
- **~550 were one genuinely long prose cell** (회사분할결정's 분할방법 row, articles of incorporation, contract terms).

Checkpoint 2 also found two table problems (folded into this task by the owner on 2026-11-24). Split tables repeated only the first of several `<THEAD>` rows (106k of the corpus's 337k tables have `<THEAD>`, and 38k of those have 2+ rows). And a unit written as a row inside the table, or with a prefix (`(원화 단위: 백만원)`), didn't fill `unit`.

## Decision
Parser (`backend/ingest/dart_xml.py`):
1. **Header rows** = every `<THEAD>` row. The block records how many (`header_rows`), so a split table repeats all of them. A table without `<THEAD>` keeps using its first row, unless that row is over 300 characters (`HEADER_MAX_CHARS`). Then it's prose, not labels: the markdown header row is left empty and the long row becomes the first data row.
2. **Merged cells** repeat their text in every position only up to 100 characters (`MERGE_REPEAT_MAX_CHARS`: labels and numbers). Longer text is written once and the other positions are left empty. This narrows ADR 0006 for long cells only.
3. **Units inside the table:** a row at the top of the table whose only text is a unit (`| (단위:천원) | (단위:천원) |`) moves into the caption and fills `unit`, so it can't become the header. A caption unit before the table still wins. A unit with a short prefix (`(원화 단위: 백만원)`) counts as a unit caption.

Chunker (`backend/ingest/chunker.py`):
4. **A row that doesn't fit with the caption and header** is split inside its long cells (over 100 characters), one at a time, at sentence ends. That includes Korean `다.` followed directly by the next item (`…합니다.①`, `…합니다.(2)`). A hard cut happens only when a single sentence is longer than the room left. Every piece repeats the caption, all header rows and the row's short cells (its labels). A row with no long cell (a very wide row of short values) can't be split this way and stays whole.
5. **Parent ids**, in two new nullable columns on `chunks` (migration `20261125014000_chunk_table_and_row`):
   - `table_no`: the table's order in the filing, from 0, on every table chunk.
   - `row_no`: the row's position below the header, from 0, only on pieces of a split row.

   The whole table is `rcept_no + table_no`, and the whole row adds `row_no`, both in `chunk_index` order. This is what "search small, read big" (SPEC §15 item 4) needs, with no re-chunking.
6. **Wide tables are split by column groups first.** This applies when the caption plus header rows are over 1,500 characters (`HEAD_MAX_CHARS`), or a row of short values can't fit beside them. Each group keeps the leading label columns (up to 2, `LABEL_MAX_COLUMNS`: the first column, plus the next one if it holds no numbers) and a slice of the other columns, with every header row sliced to match. Rule 4 then applies inside each group. The owner left this choice to Claude after rules 1–5 left 2,706 chunks over the limit.
7. A title line attached to a table that ends in a unit (`나. 연결 손익계산서 (단위 : 백만원)`) fills `unit` when no caption gave one.

## Alternatives
- **Only split long cells, keep header and merged-cell behaviour:** a smaller change, but ~950 chunks stay over the limit, because the repeated header alone exceeds it.
- **Derive the parent with no new columns** (consecutive chunks with the same section and header text): no migration, but it breaks when two neighbouring tables share a caption. The owner chose the columns.
- **Treat every long row as text** (drop the table form): simpler, but the row's labels would no longer sit next to its pieces.
- **For wide tables, repeat only one header row** (the ADR 0017 behaviour): fits more often, but the second and third header levels (`측정 전체` › `수준 1` › column name) disappear from continuation pieces, which is the problem checkpoint 2 found.
- **Leave wide tables over the limit:** no extra code, but 2,573 chunks of up to 39,262 characters would go into the embedding model (step 4) and dilute keyword scores.

## Consequences
- Corpus (re-ingested from the cache): 0 chunks over 3,000 characters (from 1,808, largest 23,976); 175,503 chunks in all (from 175,639). 215 rows are split into 731 pieces. Table chunks with big numbers and no unit fell from 8,008 to 4,768. Details in `research/findings/corpus-stats.md` (task 3.0).
- Pieces of a wide table come group by group (all rows for the first column group, then the next), so a single row's values can sit in several chunks; `table_no` joins them.
- ADR 0017's "a single row is never cut" and "only the first header row repeats" no longer hold. ADR 0006's "text repeated" holds for cells up to 100 characters.
- A table without `<THEAD>` whose first row is long now starts with an empty header row (`|  |  |`).
- Pieces of one long cell are separate chunks, so a passage that runs across a sentence boundary between pieces can be split. "Search small, read big" can rejoin them by `row_no`.
