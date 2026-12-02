# ADR 0032: Caption-only tables join the table beside them

Date: 2026-11-25 · Status: accepted (owner, task 3.6); amended by 0059 · Amends ADR 0017 (table titles)

## Context
DART often lays out a title (`[주요 사업장 현황]`, `【자기주식 취득금액 한도】`, `전기`) or a note (`※ 연결 기준입니다.`, `(*) 지분율 기준입니다.`, `[△는 부(-)의 값임]`) as a bordered `<TABLE>` of one row. ADR 0017's title rule only moved short **text** lines onto the next table, so each of these became a chunk of its own: 50,831 of 175,503 chunks were under 150 characters. In the keyword baseline (task 3.5) they filled 26% of the top-10 slots. BM25's length normalisation favours short chunks, and a chunk that is only a heading holds none of the facts below it. In one Samsung filing, notes starting with `※` or `(*)` followed the table they describe in every case looked at, and bracketed titles came before theirs.

## Decision
A one-row table of at most 300 characters (`CAPTION_MAX_CHARS`) is a caption. It joins a table beside it in the same section:
- A **note** (starts with `※`, `*`, `(*`, `주)`, `(주)` or `[△`, or ends a sentence with `.` or `다`) goes under the table right before it, or else on top of the table right after it.
- A **title** (anything else) goes on top of the table right after it, or else under the table right before it. Consecutive captions travel together (`【...】` then `전기` then the table).
- A caption with no table beside it in its section stays its own chunk.
- DART viewer's `☞ 본문 위치로 이동` link is dropped.
- A note under a table that gets split rides on the last piece if it fits the 3,000-character limit, or else becomes its own chunk. No chunk goes over the limit.

## Alternatives
- **Leave the chunks and let later layers push them down.** Rejected: the vector layer and the reranker would get credit for removing a chunking artefact, and the layer table would overstate their gain.
- **Drop short chunks from search.** Rejected: many short chunks are real answers (`해당사항 없습니다.`), and dropping text breaks citations.
- **One rule for every short block (text and table).** Rejected for now: text footnotes (`* 이행현황기준일은 ...`) are fewer and more varied. They can be revisited if the vector layer shows them crowding.

## Consequences
- Re-ingested from the cache: 151,753 chunks (was 175,503); 27,401 under 150 characters (was 50,831); 2,730 under 40 (was 10,564). Event filings: 93 under 40 (was 724). All test-set quotes are still found in their filings.
- Keyword baseline, paired against task 3.5: recall@10 +0.014 [0.000, +0.034], 3 better, 0 worse (p = 0.25). Short chunks now fill 17% of the top-10 slots instead of 26%. Small and not proven for keyword search, but every later layer now scores the same, cleaner chunks.
- The remaining short chunks are mostly real short content (`해당사항 없습니다.`, `목 차`) or captions with no table beside them.

## Amendment (task 3.8, 2026-11-25)
The checkpoint 3 review found 114 table chunks ending in a line that introduces the *next* table: 70 ending in `아래와 같습니다.`, which the rule above read as a note (a sentence ending in `다.`), and 44 like `(*) …계산내용은 다음과 같습니다.`, where the note marker won. Both now go on top of the table after them: `아래와 같습니다` joins `다음과 같습니다` as an intro ending (for text lines before a table too), and an intro ending wins over a note marker. Re-ingested from the cache: 151,413 chunks (was 151,753), no table chunk ends in either phrase except one with no table after it, all 290 test-set quotes still found. Keyword recall@10 unchanged; with period filters +0.008 (one question better, none worse).
