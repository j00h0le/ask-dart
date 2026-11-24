# Corpus stats: the first 10 companies' regular reports

Date: 2026-11-24 · Source: task 2.6, `uv run python -m backend.ingest` into local Supabase (run `fed6fe1e6662`).

## Totals
- 60 filings (10 companies × 3 사업보고서 + 2026 Q1, H1, Q3), 0 failures, 70,449 chunks, 16.6 s for a cached run. Row counts in `filings` and `chunks` match the log for every filing.
- First run: 54 documents downloaded (Samsung's 6 were cached), 64 DART calls in all (10 list + 54 documents). Reruns: 0 document downloads (each run still makes 1 `list.json` call per company, plus the cached corpCode lookup).
- 84% of chunks are tables (77% POSCO홀딩스 to 89% NAVER). Average chunk 741 chars.
- 7 filings are corrected reports (`[기재정정]`) and replace their originals: KB금융 FY2023–FY2025, 카카오 FY2023, FY2024 and 2026 H1, LG화학 FY2024, POSCO홀딩스 FY2023.

## What the run turned up
1. **Angle-bracket labels in the text broke the parse (fixed in this task).** Text like `<기후변화>`, `<정정 전>`, `<신 설>`, `<표1>`, `<주요종속회사>` parses as an unclosed element, because a Korean word is a valid XML tag name. It swallowed everything after it. POSCO홀딩스 FY2025 came out with 4 sections and 18 tables (out of 61 and 1,083), and KB금융 FY2025 with 0 sections. Every company had some, Samsung included (`<보수지급금액>`). The parser now escapes any `<` that can't start a DART tag (DART's tags are all ASCII).
2. **Broken quotes in `ENG="..."` attributes cut documents short (fixed in this task).** For example `ENG=""Snow Corporation"` (NAVER) or `ENG="Provisions ... contracts ""` (KB금융). After enough of these errors, lxml's recovery gives up and drops the rest of the file. LG화학 FY2025 lost about half its tables, and KB금융's quarterlies lost everything after the notes. `ENG` (a cell's English name) is unused, so the parser removes it. After both fixes, every section and table in each raw file reaches the parse tree. The remaining parser errors (81 tag mismatches, a few undefined `&lsquo;`) are local, and lxml recovers from them.
3. **Page numbers are only real for Samsung.** Pages come from `PGBRK` page breaks. Samsung's reports have one per page (FY2025: 189 pages). Most others have a handful (SK하이닉스 FY2025: 18 breaks, so "19 pages"; KB금융 quarterlies: 6). So "page" means "the n-th page break", and only Samsung's map to printed pages. Citations (ADR 0007: section path + page) should lean on the section path and the DART viewer link (ADR 0021). **Owner's call:** keep the page in citations, or drop it for filings with few breaks?
4. **754 table chunks (1.1%) are over the 3,000-char limit.** Each is one table row, which the chunker never cuts (ADR 0017). Usually it's prose put in a table cell, with merged cells repeated. Worst: POSCO홀딩스's 분할방법 row, 22,680 chars. 208 are over 6,000 and 171 over 10,000. By company: POSCO홀딩스 379, NAVER 154, KB금융 114, SK하이닉스 37, Samsung 34, others ≤ 15. Embedding models have input limits, so these need a rule before step 4, such as splitting a long cell by sentences and repeating the row label.
5. **KB금융's layout.** It's a financial holding company, so II. 사업의 내용 has 영업의 현황 / 파생상품거래 현황 / 영업설비 instead of products and raw materials. Its 사업보고서 are the longest in the corpus (up to 2,951 chunks, 2026-06 correction of FY2025). It also has the most tiny chunks (473 under 40 chars).
6. **Short chunks.** 2,802 chunks are under 40 chars across the corpus (4%), mostly one-line tables and labels. Worth checking during the keyword-search eval (step 3), not before.

## Per filing
\* Pages = the last page-break count reached (see 3).

| Company | Report | rcept_no | Sections | Tables | Chunks | Pages* | Seconds |
|---|---|---|--:|--:|--:|--:|--:|
| 삼성전자 | 사업보고서 (2025.12) | 20260310002820 | 59 | 919 | 1,216 | 189 | 0.28 |
| 삼성전자 | 사업보고서 (2024.12) | 20250311001085 | 53 | 885 | 1,172 | 204 | 0.22 |
| 삼성전자 | 사업보고서 (2023.12) | 20240312000736 | 53 | 759 | 1,048 | 230 | 0.22 |
| 삼성전자 | 분기보고서 (2026.03) | 20260515002181 | 59 | 563 | 734 | 102 | 0.13 |
| 삼성전자 | 반기보고서 (2026.06) | 20260814003699 | 59 | 774 | 1,032 | 204 | 0.2 |
| 삼성전자 | 분기보고서 (2026.09) | 20261116001482 | 59 | 562 | 741 | 97 | 0.14 |
| SK하이닉스 | 사업보고서 (2025.12) | 20260317000635 | 58 | 876 | 1,077 | 19 | 0.48 |
| SK하이닉스 | 사업보고서 (2024.12) | 20250319000665 | 52 | 875 | 1,078 | 22 | 0.27 |
| SK하이닉스 | 사업보고서 (2023.12) | 20240319000684 | 52 | 768 | 1,006 | 27 | 0.21 |
| SK하이닉스 | 분기보고서 (2026.03) | 20260515002287 | 58 | 508 | 631 | 17 | 0.11 |
| SK하이닉스 | 반기보고서 (2026.06) | 20260814003509 | 58 | 709 | 881 | 20 | 0.17 |
| SK하이닉스 | 분기보고서 (2026.09) | 20261116001715 | 58 | 514 | 632 | 16 | 0.12 |
| 현대자동차 | 사업보고서 (2025.12) | 20260318001394 | 64 | 872 | 1,230 | 35 | 0.31 |
| 현대자동차 | 사업보고서 (2024.12) | 20250312001148 | 58 | 863 | 1,199 | 30 | 0.36 |
| 현대자동차 | 사업보고서 (2023.12) | 20240313001451 | 58 | 978 | 1,269 | 38 | 0.27 |
| 현대자동차 | 분기보고서 (2026.03) | 20260515002418 | 64 | 562 | 741 | 25 | 0.14 |
| 현대자동차 | 반기보고서 (2026.06) | 20260814003521 | 64 | 690 | 966 | 23 | 0.21 |
| 현대자동차 | 분기보고서 (2026.09) | 20261116001437 | 64 | 566 | 776 | 23 | 0.18 |
| LG에너지솔루션 | 사업보고서 (2025.12) | 20260312000217 | 58 | 815 | 1,061 | 16 | 0.2 |
| LG에너지솔루션 | 사업보고서 (2024.12) | 20250312000405 | 52 | 755 | 980 | 17 | 0.17 |
| LG에너지솔루션 | 사업보고서 (2023.12) | 20240314001110 | 52 | 928 | 1,067 | 14 | 0.16 |
| LG에너지솔루션 | 분기보고서 (2026.03) | 20260514001046 | 58 | 585 | 695 | 16 | 0.12 |
| LG에너지솔루션 | 반기보고서 (2026.06) | 20260813000255 | 58 | 670 | 825 | 15 | 0.16 |
| LG에너지솔루션 | 분기보고서 (2026.09) | 20261113000421 | 58 | 581 | 698 | 15 | 0.13 |
| LG화학 | 사업보고서 (2025.12) | 20260313001195 | 59 | 904 | 1,154 | 32 | 0.24 |
| LG화학 | [기재정정]사업보고서 (2024.12) | 20250731000339 | 54 | 1,109 | 1,361 | 16 | 0.23 |
| LG화학 | 사업보고서 (2023.12) | 20240315000957 | 53 | 1,136 | 1,345 | 33 | 0.21 |
| LG화학 | 분기보고서 (2026.03) | 20260514001264 | 59 | 676 | 835 | 15 | 0.17 |
| LG화학 | 반기보고서 (2026.06) | 20260814002655 | 59 | 771 | 986 | 15 | 0.21 |
| LG화학 | 분기보고서 (2026.09) | 20261116000765 | 59 | 695 | 870 | 26 | 0.18 |
| POSCO홀딩스 | 사업보고서 (2025.12) | 20260311004517 | 61 | 1,083 | 1,590 | 29 | 0.31 |
| POSCO홀딩스 | 사업보고서 (2024.12) | 20250312001016 | 56 | 1,133 | 1,701 | 49 | 0.3 |
| POSCO홀딩스 | [기재정정]사업보고서 (2023.12) | 20240322000986 | 57 | 1,218 | 2,042 | 39 | 0.44 |
| POSCO홀딩스 | 분기보고서 (2026.03) | 20260515000988 | 61 | 552 | 773 | 29 | 0.14 |
| POSCO홀딩스 | 반기보고서 (2026.06) | 20260814000957 | 61 | 737 | 1,037 | 39 | 0.18 |
| POSCO홀딩스 | 분기보고서 (2026.09) | 20261113001097 | 61 | 567 | 795 | 27 | 0.14 |
| NAVER | 사업보고서 (2025.12) | 20260313001021 | 59 | 1,183 | 1,426 | 23 | 0.23 |
| NAVER | 사업보고서 (2024.12) | 20250318000645 | 53 | 1,121 | 1,396 | 29 | 0.23 |
| NAVER | 사업보고서 (2023.12) | 20240318000844 | 53 | 1,090 | 1,452 | 39 | 0.29 |
| NAVER | 분기보고서 (2026.03) | 20260515001511 | 59 | 456 | 563 | 15 | 0.09 |
| NAVER | 반기보고서 (2026.06) | 20260814002266 | 59 | 572 | 754 | 15 | 0.16 |
| NAVER | 분기보고서 (2026.09) | 20261113001140 | 59 | 453 | 570 | 15 | 0.09 |
| 카카오 | 사업보고서 (2025.12) | 20260318001423 | 63 | 1,097 | 1,447 | 15 | 0.3 |
| 카카오 | [기재정정]사업보고서 (2024.12) | 20250324000901 | 58 | 1,169 | 1,497 | 17 | 0.28 |
| 카카오 | [기재정정]사업보고서 (2023.12) | 20240418000375 | 58 | 1,255 | 1,541 | 23 | 0.29 |
| 카카오 | 분기보고서 (2026.03) | 20260515001802 | 63 | 511 | 694 | 15 | 0.17 |
| 카카오 | [기재정정]반기보고서 (2026.06) | 20260819000055 | 64 | 668 | 926 | 19 | 0.2 |
| 카카오 | 분기보고서 (2026.09) | 20261113001344 | 63 | 565 | 765 | 16 | 0.17 |
| 셀트리온 | 사업보고서 (2025.12) | 20260316001415 | 58 | 1,087 | 1,320 | 54 | 0.22 |
| 셀트리온 | 사업보고서 (2024.12) | 20250317000929 | 52 | 1,128 | 1,363 | 55 | 0.21 |
| 셀트리온 | 사업보고서 (2023.12) | 20240318000913 | 52 | 1,104 | 1,275 | 61 | 0.16 |
| 셀트리온 | 분기보고서 (2026.03) | 20260515002932 | 58 | 641 | 746 | 22 | 0.11 |
| 셀트리온 | 반기보고서 (2026.06) | 20260814003751 | 58 | 725 | 897 | 22 | 0.18 |
| 셀트리온 | 분기보고서 (2026.09) | 20261116001228 | 58 | 625 | 734 | 20 | 0.13 |
| KB금융 | [기재정정]사업보고서 (2025.12) | 20260619000667 | 70 | 2,266 | 2,951 | 21 | 0.61 |
| KB금융 | [기재정정]사업보고서 (2024.12) | 20260324000822 | 64 | 1,649 | 2,508 | 43 | 0.41 |
| KB금융 | [기재정정]사업보고서 (2023.12) | 20240326000894 | 42 | 1,350 | 2,272 | 47 | 0.37 |
| KB금융 | 분기보고서 (2026.03) | 20260515002888 | 69 | 1,506 | 1,837 | 15 | 0.36 |
| KB금융 | 반기보고서 (2026.06) | 20260814004200 | 69 | 1,788 | 2,268 | 15 | 0.45 |
| KB금융 | 분기보고서 (2026.09) | 20261116002225 | 69 | 1,601 | 2,003 | 15 | 0.41 |

## Structured financials (task 2.7)
- 15,293 statement lines for the 60 filings (171–425 per filing). Every filing has consolidated statements; each line's `rcept_no` is its filing's. 58 DART calls the first time (Samsung's FY2025 and Q3 were fetched earlier), cached in `data/raw/financials/`.
- What DART's amount field means depends on the statement and report: the quarter alone in a quarterly or half-year income statement, year to date for cash flow, the period-end balance for the balance sheet. Stored as three separate columns (ADR 0023).
- Account names drift between years and reports (Samsung 매출액 / 영업수익; 현대자동차 연결당기순이익; 반기순이익 in half-year reports), but the XBRL `account_id` stays the same. Every non-bank company has `ifrs-full_Revenue` in all 6 filings.
- SK하이닉스, NAVER, POSCO홀딩스, 카카오 and KB금융 have no `IS`, so revenue and profit are in `CIS`.
- KB금융 (bank) has no revenue line. Its income statement starts with 순이자이익; `dart_OperatingIncomeLoss` appears in only one of its six filings.
- Spot checks: Samsung FY2025 revenue 333.61조 matches the report text (3,336,059억원). 2026 Q3 year to date 500.63조 = H1 305.37조 + Q3 alone 195.25조; SK하이닉스's adds up the same way.
