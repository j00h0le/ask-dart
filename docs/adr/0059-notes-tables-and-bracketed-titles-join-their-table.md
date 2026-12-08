# ADR 0059: Notes-only tables join their table; bracketed titles reach their table past headings

Date: 2026-12-02 · Status: accepted (owner, 2026-12-02; task 6b.0) · Amends ADR 0032

## Context
- At checkpoint 6a two wrong answers traced to chunking (`research/findings/chunker-table-context.md`):
  - **cmp-007:** SK하이닉스's staff-table notes ("※ 직원수는 … 본사 재직자 기준") are a `<TABLE>` of one note per row. ADR 0032 joins only one-row captions, so the notes became their own chunk and the answer misread the table.
  - **num-010:** 휴젤's `<보수지급금액 5억원 이상 중 상위 5명의 개인별 보수현황>` is followed by a heading line, then its table. ADR 0032 binds a title only to a table directly after it, so the top-5 table read like the directors' table.
- The owner decided at checkpoint 6a to fix this first in 6b, so 6a and 6b are measured on the same chunks.

## Decision
1. **A notes-only table is a note.** This covers a table whose rows each hold one text: merged cells repeat a text, and empty rows are skipped. Every text must start with a note marker and be at most 300 characters (`CAPTION_MAX_CHARS`), with no caption line and at most 1,500 in all.
   - It joins the table before it in its section, one note per line.
   - With no table before, it goes on top of the table after only if the notes total 300 or less.
   - A table of several notes always goes to the table before.
2. **A bracketed title reaches its table past heading lines.** This covers a one-row caption that is exactly one bracketed span (`<…>`, `[…]`, `【…】`, `〈…〉`, `《…》`), is not a note, a sign convention (`(-)`) or a unit, and is followed by heading lines and then a data table of two or more columns. The caption and the lines together must be at most 150 characters, all in one section.
   - The caption moves onto that table, whether or not a table comes right before it.
   - A heading line is a title line that is not a "해당사항" statement and holds no finished sentence. If it starts with a note or item mark (`※`, `-`, `*`, `주1)` …), it also has to be at most 25 characters and must not end like a sentence.
   - Above a moved title, the title rule adds only heading lines.
3. **Unchanged:** text `※` paragraphs under a table (the findings note's rule 3: DART packs a note and the next item into one paragraph, so it needs sentence splitting first). Lines above a caption joined directly to its table keep ADR 0032's rule.

## Doubt review (three fresh-context cycles)
- **Cycle 1:**
  - Fixed: notes and "none" lines from the previous item rode onto data tables above a moved caption; a caption reached a one-column regulation table (KB금융); a caption jumped a note line; 181 long single cells joined as notes, several of them notes glued to body text; long notes could become a title repeated on every split piece.
  - Tests: one per guard, each failing with its guard off.
- **Cycle 2:**
  - Fixed: 194 bracketed titles were glued as notes under the table before them, because rule 2 required no table before (now 170 move to their own table); spaced "해당 사항", "주1)" and other sentence endings passed as headings; a viewer link blocked a move; a notes table ending in an intro was sent on whole.
- **Cycle 3:**
  - Rule 2's moves were all on the right table (616 checked).
  - Extending the heading-only rule above every bracketed title dropped about 70 real headings ("주1) 정정전/정정후", "- 평가보상위원회", "(*1) …의 계산내역"). The owner chose to narrow it to moved titles and to judge marked lines by length and ending.
- **Limits kept:**
  - About 44 bracketed titles still miss their table. Between title and table sits a date caption, a `※` heading, or a "none" line.
  - A title covering several tables heads only the first.
  - Above a text title the old rule still carries the previous item's note ("주) 상기 계획은…" above `[KB증권]`).
  - 426 one-column "각주 :" tables are not notes tables.
  - Cross-model review: offered to the owner; proceeding with these three cycles.

## Alternatives
- **The heading-only rule above every bracketed title.** Rejected after cycle 3: it fixed some tops but dropped real headings from about 70 tables.
- **Allow long single-cell notes (the draft's 1,500-character cap per table).** Rejected: many are a note glued to the next item's text.
- **Text `※` paragraphs too (rule 3).** Left out, as the draft found: 11,258 chunks change, with false joins.

## Consequences
- **Dry re-chunk of the 486 stored filings:**
  - 151,413 → 150,844 chunks, with 180 filings changed across all 30 companies;
  - 1,305 chunk texts are new and need a BGE-M3 vector;
  - 148 notes tables and 623 moved titles;
  - no chunk over 3,000 characters, and every locked-set quote is still found.
  - 8 test-set source placements in 5 questions now sit in a changed chunk: cmp-007, cmp-007-en, my-002, my-007 and num-010.
- **Task 6b.3** re-chunks the stored filings and measures 6a again on the new chunks.
- **Tests:** `tests/test_chunker_table_context.py`.
