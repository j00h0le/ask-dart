# Page numbers in DART XML vs. what a reader can open (task 6a.11, 2026-12-01)

Question: for which filings does "page N", counted from `<PGBRK>` page breaks (ADR 0007), point at a page a reader can find? ADR 0025 planned to show a page only for filings below a threshold of characters per page break, set by checking filings on both sides of it.

## Characters per page break, all 486 stored filings
Characters = the stored chunks' text; pages = the highest `page_end`. Regular reports run from 1,550 (한미반도체 FY2023) to over 100,000. The low end: 28 regular filings sit between 1,550 and 5,667 (삼성전자's reports, JB금융지주's, 한미반도체's quarterlies, several mid-caps' FY2023 reports), then a gap to 7,340 (현대백화점 FY2024).

## DART's viewer shows no page numbers
In DART's HTML viewer (`dsaf001/main.do`), a page break is a blank paragraph, `<p class="pgbrk">`, styled `height: 24px`. Nothing numbers pages. The only paged form a reader can open is the PDF behind the viewer's 다운로드 button.

## The PDF's pages drift away from ours
Four filings, two each side of the gap; the PDFs from DART's download page, read with pypdf. For about every third prose chunk, a 25-character run of its first line was looked up in the PDF's pages; only runs found on exactly one page count.

| Filing | Chars per break | Breaks | PDF pages | Matched | Stored page = PDF page | Stored → PDF (sample) |
|---|--:|--:|--:|--:|--:|---|
| 한미반도체 FY2023 (20240314001257) | 1,550 | 162 | 229 | 28 | 0 | 6 → 7, 50 → 81, 162 → 229 |
| 삼성전자 2026 Q3 (20261116001482) | 5,667 | 96 | 322 | 22 | 0 | 7 → 9, 46 → 51, 96 → 287 |
| 현대백화점 FY2024 (20250318001045) | 7,340 | 93 | 419 | 28 | 0 | |
| 한섬 2026 Q3 (20261113001132) | 8,374 | 26 | 156 | 20 | 0 | |

The gap grows through each document: the breaks are page breaks the filer inserted, and text between two of them spills onto more printed pages, plus the PDF has a cover and table of contents. Even the filing with the densest breaks in the corpus is off by about 40% by its end, so every filing with fewer breaks is off by more. No threshold gives a page a reader can find.

## Consequence
Citations carry no page (ADR 0052). `page_start`/`page_end` stay on chunks for ordering passages and for our own source viewer.
