# Tables cut off from their notes or their title: what to change in the chunker

Date: 2026-12-01 · Source: the AI judge check (task 6a.12) found two answers misled by chunking; this note counts the pattern across the local DB (151,413 chunks, 486 filings) and re-chunks every cached filing with a proposed fix. **Proposal as written on 2026-12-01; rules 1 and 2 were implemented in task 6b.0 with changes from its doubt review (ADR 0059), so the counts below are the draft's; the measured ones are in ADR 0059.** Failing tests: `tests/test_chunker_table_context.py`.

## The two cases and why they happen
1. **SK하이닉스 FY2025 사업보고서 (`20260317000635`, eval answer cmp-007).** The staff table (chunk 869, total 1인평균급여액 185백만원) has three `※` notes under it, but DART lays them out as a `<TABLE>` with one note per row. ADR 0032 only joins **one-row** caption tables, so the notes table became chunk 870 on its own. The pipeline read 869 alone and published that the figure covers only the semiconductor division. The note "직원수는 … 본사 재직자 기준" would have stopped that.
2. **휴젤 FY2024 사업보고서 (`20250321000621`, num-010).** The blocks run: heading `다. 임직원의 개인별 보수현황`, a one-row caption table `<보수지급금액 5억원 이상 중 상위 5명의 개인별 보수현황>`, a title line `1) 개인별 보수지급금액`, then the table. ADR 0032 binds a title caption only to a table **directly** after it. Here a text line comes first, so the caption stayed alone (chunk 704, with the heading). The table (705) begins with `1) 개인별 보수지급금액`, the same as the directors' table (701, under `나. 이사ㆍ감사 개인별 보수현황`), so the two can't be told apart.

## How common (query over `chunks`, each chunk compared with its neighbours in the same filing and section)
| Lone chunk beside a table in its section | Chunks | Fixed by |
|---|---|---|
| Notes-only table of several rows (every row starts with a note marker), right after a table | 324 | rule 1 |
| One-row caption table, table right before (and not joined) | 341 | rule 2, for bracketed titles |
| One-row caption table, table right after | 522 | rule 2, for bracketed titles (most of the rest are `정 정 신 고 (보고)` cover lines) |
| Text paragraph starting with `※`, `*`, `(*`, `주)` right after a table | 3,879 | not proposed (rule 3, below) |

## Proposed rules (an amendment to ADR 0032)
1. **A notes-only table is a note.** A table whose rows each hold one text (merged cells repeat a text; empty rows are skipped), every text starting with a note marker (`※`, `*`, `(*`, `주)`, `(주)`, `[△`), with no caption line and at most 1,500 characters in all (`NOTES_MAX_CHARS`, half the table limit), joins the table before it as note lines, one per row. It falls back to the table after it, like any note caption. Split tables keep ADR 0032's rule: the notes ride on the last piece if they fit, or else become their own chunk.
2. **A bracketed title reaches its table past short title lines.** A caption in brackets (`<…>`, `[…]`, `【…】`, `〈…〉`, `《…》`), that isn't a note and has no table right before it, travels with the title lines after it (together at most `TITLE_MAX_CHARS`, the same section) onto the next table. The existing title rule then also puts the heading above the caption on top. Result for 휴젤: `다. 임직원의 개인별 보수현황 / <…상위 5명의 개인별 보수현황> / 1) 개인별 보수지급금액 / (단위 : 백만원) / table`.

My first, wider version of rule 2 (any title caption, past any title lines) made three kinds of false join in a corpus sample: a caption right under a table jumping a new heading (`라. …`) to the next table (JB금융지주), a prose caption moving into the next numbered note (`3. 중요한 판단과 추정` into `4. 영업부문`), and a `주1)` note going onto the next table. The bracket condition and the "no table right before" condition remove all three. The two guard tests cover them.

**Rule 3 (rejected for now): text `※` paragraphs under the table before them.** Re-chunking with it changes 11,258 chunks (KB금융 alone 1,597) and moves 99 quote placements across all three sets. A sample shows false joins: DART often packs a note and the next items into one `<P>` (`※ … 나. 소수주주권의 행사 여부 - 해당사항 없음 다. 경영권 경쟁 …`, `(*) … 이연법인세자산에 대한 실현가능성은 …`). It needs sentence-level splitting first. ADR 0032 already left text footnotes for later. Worth its own task, measured on its own.

## What rules 1 and 2 change (every stored filing re-chunked from `data/raw/`)
- The current chunker reproduces the stored chunks exactly for all 486 filings, so this diff is what a re-ingest would write.
- **151,413 → 150,639 chunks** (−774). 175 filings in 30 companies change. **1,120 chunks have new embedded text** and need a BGE-M3 vector. 1,883 old chunk texts go away. No chunk goes over 3,000 characters.
- Of the new chunks: 497 have a title on top (rule 2), 305 have notes underneath (rule 1), and 312 are pieces of split tables that now repeat a joined caption. Most of those are 현대자동차's 채무증권 발행실적 tables, which now start with `[채무증권의 발행 등과 관련된 사항]`. By company: 현대자동차 297, SK하이닉스 108, 삼성전자 67, KB금융 64, 셀트리온 52, all others ≤ 43.
- A random sample of 30 joins across the corpus held no false join made by the new rules. In one (롯데정밀화학), a text note of the table above (`*** [(기말주가 - 기초주가) …]`) rides along on top. The existing text-title rule already put it on the caption chunk; rule 3's problem, not a new one. Most common: `[지분증권의 발행 등과 관련된 사항]` on 가. 증자(감자)현황, `<이사ㆍ감사 전체의 보수현황>` on 가. 주주총회 승인금액, and `(*1) …` notes under the notes tables in the financial statement notes.
- Left unfixed: a heading carries only to the first table under it. 휴젤's `2) 산정기준 및 방법` table still doesn't say it belongs to `다.`. `주1)`-style markers aren't note markers.

## Cost of applying it
- **Locked sets:** every quote in the test set, the probe set and the notes set is still found in its filing (0 lost: the quote check that `tests/test_testset_quotes.py` runs, `quote_in_chunks`, applied to the re-chunked text). **10 test-set source placements in 6 questions now sit in a changed chunk:** cmp-007, cmp-007-en, num-010, my-002, my-007, qu-006. Their retrieval scores can move. Other questions can move a little too, because 1,883 old chunks leave the search pools. No set or snapshot edit is needed: the snapshot lists filings, and they don't change.
- **Work:** back up the DB (~70 s), re-ingest the 30 companies from the cache, re-embed the 1,120 changed chunks. At the embedding spike's 7.9 chunks/s on MPS that is about 3 minutes, more for long chunks. Unchanged chunks keep their vectors (same text hash).
- **Eval reruns:** the retrieval targets rows on the new chunks (keyword, hybrid, hybrid + rerank with `--periods --split`; Voyage spend in cents), added to `evals/results/rows.json` as new rows, with the old rows labelled "before". Also the provisional score cutoff report (`rerank.PROVISIONAL_CUTOFF` is computed on reranker scores over these chunks). And the judge check's two affected answers.
- **Timing:** before task 6a.13 is cheapest. 6a.13 fixes the cutoff rule before any probe run, and 6a.14 runs the first answer-level eval, so both would then be measured once, on the final chunks. After step 6a, the cutoff and the answer-level eval would have to be measured again.
- **Paperwork:** a new ADR amending ADR 0032 (its status line and `docs/DECISIONS.md` line only), SPEC's chunker line (notes-only tables, bracketed titles), and a fresh-context review of the rule (doubt-driven) before the re-ingest.
