# Corpus stats: the 30 companies' regular reports and event filings

Date: 2026-11-24 · Source: task 2.6, `uv run python -m backend.ingest` into local Supabase (run `fed6fe1e6662`).

## Totals
- 60 filings (10 companies × 3 사업보고서 + 2026 Q1, H1, Q3), 0 failures, 70,449 chunks, 16.6 s for a cached run. Row counts in `filings` and `chunks` match the log for every filing.
- First run: 54 documents downloaded (Samsung's 6 were cached), 64 DART calls in all (10 list + 54 documents). Reruns: 0 document downloads (each run still makes 1 `list.json` call per company, plus the cached corpCode lookup).
- 84% of chunks are tables (77% POSCO홀딩스 to 89% NAVER). Average chunk 741 chars.
- 7 filings are corrected reports (`[기재정정]`) and replace their originals: KB금융 FY2023–FY2025, 카카오 FY2023, FY2024 and 2026 H1, LG화학 FY2024, POSCO홀딩스 FY2023.

## What the run turned up
1. **Angle-bracket labels in the text broke the parse (fixed in this task).** Text like `<기후변화>`, `<정정 전>`, `<신 설>`, `<표1>`, `<주요종속회사>` parses as an unclosed element, because a Korean word is a valid XML tag name. It swallowed everything after it. POSCO홀딩스 FY2025 came out with 4 sections and 18 tables (out of 61 and 1,083), and KB금융 FY2025 with 0 sections. Every company had some, Samsung included (`<보수지급금액>`). The parser now escapes any `<` that can't start a DART tag (DART's tags are all ASCII).
2. **Broken quotes in `ENG="..."` attributes cut documents short (fixed in this task).** For example `ENG=""Snow Corporation"` (NAVER) or `ENG="Provisions ... contracts ""` (KB금융). After enough of these errors, lxml's recovery gives up and drops the rest of the file. LG화학 FY2025 lost about half its tables, and KB금융's quarterlies lost everything after the notes. `ENG` (a cell's English name) is unused, so the parser removes it. After both fixes, every section and table in each raw file reaches lxml's parse tree. (Task 2.8 found this wasn't enough: a swallowed section still sits in that tree, nested inside the label, so KB금융 FY2023 was missing 21 sections from the parser's output. See 2.8 point 1.) The remaining parser errors (81 tag mismatches, a few undefined `&lsquo;`) are local, and lxml recovers from them.
3. **Page numbers are only real for Samsung.** Pages come from `PGBRK` page breaks. Samsung's reports have one per page (FY2025: 189 pages). Most others have a handful (SK하이닉스 FY2025: 18 breaks, so "19 pages"; KB금융 quarterlies: 6). So "page" means "the n-th page break", and only Samsung's map to printed pages. Citations (ADR 0007: section path + page) should lean on the section path and the DART viewer link (ADR 0021). **Owner's call:** keep the page in citations, or drop it for filings with few breaks? (Settled by task 6a.11: no filing's breaks match its printed pages, `page-numbers.md`; ADR 0052.)
4. **754 table chunks (1.1%) are over the 3,000-char limit.** Each is one table row, which the chunker never cuts (ADR 0017). Usually it's prose put in a table cell, with merged cells repeated. Worst: POSCO홀딩스's 분할방법 row, 22,680 chars. 208 are over 6,000 and 171 over 10,000. By company: POSCO홀딩스 379, NAVER 154, KB금융 114, SK하이닉스 37, Samsung 34, others ≤ 15. Embedding models have input limits, so these need a rule before step 4, such as splitting a long cell by sentences and repeating the row label.
5. **KB금융's layout.** It's a financial holding company, so II. 사업의 내용 has 영업의 현황 / 파생상품거래 현황 / 영업설비 instead of products and raw materials. Its 사업보고서 are the longest in the corpus (up to 2,951 chunks, 2026-06 correction of FY2025). It also has the most tiny chunks (473 under 40 chars).
6. **Short chunks.** 2,802 chunks are under 40 chars across the corpus (4%), mostly one-line tables and labels. Worth checking during the keyword-search eval (step 3), not before.

## Per filing (first 10 companies)
\* Pages = the last page-break count reached (see 3). † Re-parsed in task 2.8 after the tag-whitelist fix (section 2.8, point 1); 7 filings changed.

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
| 현대자동차 | 사업보고서 (2025.12) | 20260318001394 | 64† | 872† | 1,231† | 35 | 0.31 |
| 현대자동차 | 사업보고서 (2024.12) | 20250312001148 | 58 | 863 | 1,199 | 30 | 0.36 |
| 현대자동차 | 사업보고서 (2023.12) | 20240313001451 | 58 | 978 | 1,269 | 38 | 0.27 |
| 현대자동차 | 분기보고서 (2026.03) | 20260515002418 | 64† | 562† | 742† | 25 | 0.14 |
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
| POSCO홀딩스 | 사업보고서 (2025.12) | 20260311004517 | 61† | 1,084† | 1,582† | 29 | 0.31 |
| POSCO홀딩스 | 사업보고서 (2024.12) | 20250312001016 | 56† | 1,134† | 1,694† | 49 | 0.3 |
| POSCO홀딩스 | [기재정정]사업보고서 (2023.12) | 20240322000986 | 57† | 1,219† | 2,034† | 39 | 0.44 |
| POSCO홀딩스 | 분기보고서 (2026.03) | 20260515000988 | 61 | 552 | 773 | 29 | 0.14 |
| POSCO홀딩스 | 반기보고서 (2026.06) | 20260814000957 | 61 | 737 | 1,037 | 39 | 0.18 |
| POSCO홀딩스 | 분기보고서 (2026.09) | 20261113001097 | 61 | 567 | 795 | 27 | 0.14 |
| NAVER | 사업보고서 (2025.12) | 20260313001021 | 59 | 1,183 | 1,426 | 23 | 0.23 |
| NAVER | 사업보고서 (2024.12) | 20250318000645 | 53 | 1,121 | 1,396 | 29 | 0.23 |
| NAVER | 사업보고서 (2023.12) | 20240318000844 | 53† | 1,099† | 1,464† | 39 | 0.29 |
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
| KB금융 | [기재정정]사업보고서 (2023.12) | 20240326000894 | 63† | 1,641† | 2,471† | 47 | 0.37 |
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

## Task 2.8: 20 mid-caps

Date: 2026-11-24 · Source: `uv run python -m backend.ingest` for the 20 new companies (run `e7153a6d6a3b`), then the whole corpus again after the parser fix (run `09ed33478dd8`), then 제주항공 after the fallback fix (run `6a1e8ce50c58`).

### Selection
All 20 were checked on DART's `company.json` and `list.json` (150 calls for 50 candidates): listed (`corp_cls` Y or K), December year-end (`acc_mt` 12), final 사업보고서 for FY2023–FY2025, and their count of 주요사항보고서 since 2023-01-01. The owner picked "peers + hot names" over the first list: 삼양식품, 에이피알, 하이브 and 리가켐바이오 replaced 농심, 코스맥스, 하나투어 and 한전KPS.

| Code | Company | Market | Industry | Peer of | Events since 2023 |
|---|---|---|---|---|--:|
| 042700 | 한미반도체 | KOSPI | Chip equipment | SK하이닉스 | 14 |
| 011210 | 현대위아 | KOSPI | Car parts | 현대자동차 | 3 |
| 247540 | 에코프로비엠 | KOSDAQ | Battery materials | LG에너지솔루션 | 9 |
| 004000 | 롯데정밀화학 | KOSPI | Chemicals | LG화학 | 0 |
| 001430 | 세아베스틸지주 | KOSPI | Special steel (holding co.) | POSCO홀딩스 | 0 |
| 036570 | NC | KOSPI | Games | NAVER, 카카오 | 5 |
| 145020 | 휴젤 | KOSDAQ | Botulinum toxin | 셀트리온 | 14 |
| 175330 | JB금융지주 | KOSPI | Regional bank group | KB금융 | 22 |
| 020000 | 한섬 | KOSPI | Fashion | | 4 |
| 003230 | 삼양식품 | KOSPI | Food (ramen exports) | | 3 |
| 278470 | 에이피알 | KOSPI | Cosmetics, beauty devices | | 7 |
| 079160 | CJ CGV | KOSPI | Cinemas | | 7 |
| 035900 | JYP Ent. | KOSDAQ | Music, entertainment | 하이브 | 4 |
| 352820 | 하이브 | KOSPI | Music, entertainment | JYP Ent. | 13 |
| 089590 | 제주항공 | KOSPI | Airline | | 3 |
| 375500 | DL이앤씨 | KOSPI | Construction | | 9 |
| 069960 | 현대백화점 | KOSPI | Department stores | | 5 |
| 079550 | LIG디펜스앤에어로스페이스 | KOSPI | Defence | | 2 |
| 214150 | 클래시스 | KOSDAQ | Medical devices | | 8 |
| 141080 | 리가켐바이오 | KOSDAQ | Biotech (ADC) | | 10 |

### Totals
- The corpus is now 30 companies, 180 filings, 0 failures, 171,824 chunks and 41,509 financial lines. Row counts in `filings`, `chunks` and `financials` match the log for every filing. A cached run of all 30 takes 40 s.
- The 20 new companies: 120 filings, 101,185 chunks, 26,216 financial lines (125–367 per filing, all consolidated). The first run made about 260 DART calls (120 documents, 20 lists, 120 financial statements). 20 of the 120 are corrections (19 `[기재정정]`, 1 `[첨부정정]`).
- 84.5% of chunks are tables (new companies: 78% 한섬 to 91% 하이브). Average chunk 627 chars.
- **Parse coverage:** in all 180 filings, every `<SECTION-n>` and every `<TABLE>` inside `<BODY>` reaches the parser. The 4 cover-page tables per filing sit outside `<BODY>` and are skipped by design. Since task 2.8a the ingest command checks this on every filing and fails any filing that misses something.

### What the run turned up
1. **ASCII labels in angle brackets broke the parse (fixed in this task).** Task 2.6 escaped `<` before non-ASCII text such as `<기후변화>`. Labels that start with an ASCII letter still opened elements and swallowed the rest of the document: `<JB금융지주`, `<JB우리캐피탈` (JB금융지주) and `<Ataturk>`, `<Olumlu dunya>` (CJ CGV). JB금융지주's three 사업보고서 came out with 4–5 sections out of 50–56, and CJ CGV's FY2023 with 9 of 52. The parser now escapes every `<` that doesn't start one of DART's own tags. That list holds the 30 tag names found in all 180 filings, plus `SECTION-n`; `<ESG>`, `<KB>` and `<A사>` stay text. The fix also changed 7 of the first 60 filings (marked † below), mostly by a chunk or two. The exception is KB금융's FY2023 report: 42 → 63 sections and 2,272 → 2,471 chunks, after a `<KB...` label. Task 2.6 had checked raw tags against lxml's tree, where the swallowed sections still exist, nested inside the label. This task checks against the parser's output.
2. **A `[첨부정정]` final version can have no document (fixed, owner's call).** 제주항공's FY2025 사업보고서 is final as `[첨부정정]` 20260515002339, a correction of the attachments only. DART's `document.xml` answers 014 (no file) for it. The client now falls back to the newest earlier version of the same report that has a document (20260318001439, filed 2026-03-18), found with `list.json` `last_reprt_at=N`. That version's receipt number and date are stored, so the DART link opens a real document. Cost: the 014 answer isn't cached, so each rerun spends 2 calls on this filing and logs it as downloaded. Task 2.9's event filings can have `[첨부정정]` versions too; the same method applies.
3. **Real page numbers aren't Samsung-only.** Several filings have one page break per printed page: CJ CGV FY2023 (244), JB금융지주 (up to 234), 에이피알 (181), 휴젤 (180), 한섬 (179), 세아베스틸지주 (171), 한미반도체 (162), 리가켐바이오 (139), 제주항공 FY2023 (122). Even one company can mix the two styles (CJ CGV's later filings have about 20). So page quality is per filing, not per company. The owner's ADR 0007 question (point 3 above) still stands. (Task 6a.11 later found none of these match the printed PDF either: `page-numbers.md`.)
4. **Oversized chunks: 1,450 over 3,000 chars (0.8%), up from 754.** 173 are over 10,000. Among the new companies, the most are 하이브 (233), DL이앤씨 (139) and 제주항공 (45). Largest: 현대위아 10,142 and NC 9,628. The split rule needed before step 4 covers these too.
5. **Company names change.** DART's current names are NC (엔씨소프트 until its FY2025 report, filed March 2026), LIG디펜스앤에어로스페이스 (LIG넥스원; its older filings say 엘아이지넥스원) and 리가켐바이오 (its FY2023–FY2024 filings say 레고켐 바이오사이언스). `filings.company` takes DART's current name, while each document's text uses the name at filing time. Query understanding (step 6) needs an alias list, so that "엔씨소프트" or "LIG넥스원" resolves by stock code.
6. **JB금융지주 has a bank layout,** like KB금융: II. 사업의 내용 has 영업의 현황 / 파생상품거래 현황 / 영업설비. `get_financials` (step 6) needs the bank accounts for both.
7. **Short chunks:** 9,840 under 40 chars (5.7%). The most are in 현대위아 (1,019), DL이앤씨 (769) and LIG디펜스앤에어로스페이스 (765). Same plan as point 6 above: look at them during the keyword-search eval.
8. **삼양식품 filed a FY2022 사업보고서 correction in 2024.** The selection rule ignores it, as intended: it keeps the latest three fiscal years, not the latest filings.
9. **Fewer event filings than ADR 0019 estimated:** about 142 for the new 20. Task 2.9 will give the real total for all 30.

### Per filing (20 mid-caps)
\* Pages = the last page-break count reached (see point 3 above and 2.8 point 3).

| Company | Report | rcept_no | Sections | Tables | Chunks | Pages* | Financial lines |
|---|---|---|--:|--:|--:|--:|--:|
| 한미반도체 | 사업보고서 (2025.12) | 20260312001230 | 58 | 563 | 667 | 67 | 244 |
| 한미반도체 | 사업보고서 (2024.12) | 20250313001171 | 52 | 524 | 646 | 73 | 202 |
| 한미반도체 | 사업보고서 (2023.12) | 20240314001257 | 52 | 316 | 505 | 162 | 226 |
| 한미반도체 | 분기보고서 (2026.03) | 20260515001572 | 58 | 471 | 544 | 67 | 209 |
| 한미반도체 | 반기보고서 (2026.06) | 20260814003665 | 58 | 503 | 584 | 77 | 223 |
| 한미반도체 | 분기보고서 (2026.09) | 20261113001455 | 58 | 484 | 560 | 75 | 228 |
| 현대위아 | 사업보고서 (2025.12) | 20260317000785 | 61 | 1,000 | 1,254 | 15 | 215 |
| 현대위아 | [기재정정]사업보고서 (2024.12) | 20250313000158 | 55 | 957 | 1,214 | 17 | 205 |
| 현대위아 | [기재정정]사업보고서 (2023.12) | 20240329002076 | 55 | 1,644 | 1,805 | 18 | 199 |
| 현대위아 | 분기보고서 (2026.03) | 20260514001049 | 61 | 621 | 775 | 15 | 188 |
| 현대위아 | 반기보고서 (2026.06) | 20260814002618 | 61 | 711 | 878 | 15 | 192 |
| 현대위아 | 분기보고서 (2026.09) | 20261113000731 | 61 | 657 | 806 | 15 | 190 |
| 에코프로비엠 | 사업보고서 (2025.12) | 20260318001622 | 59 | 748 | 924 | 19 | 185 |
| 에코프로비엠 | [기재정정]사업보고서 (2024.12) | 20250325000761 | 54 | 738 | 917 | 27 | 187 |
| 에코프로비엠 | [기재정정]사업보고서 (2023.12) | 20240417000540 | 54 | 791 | 937 | 31 | 186 |
| 에코프로비엠 | 분기보고서 (2026.03) | 20260515001109 | 59 | 473 | 605 | 19 | 148 |
| 에코프로비엠 | 반기보고서 (2026.06) | 20260814002535 | 59 | 481 | 635 | 19 | 158 |
| 에코프로비엠 | 분기보고서 (2026.09) | 20261116001828 | 59 | 414 | 541 | 19 | 165 |
| 롯데정밀화학 | [기재정정]사업보고서 (2025.12) | 20260814002211 | 59 | 763 | 896 | 18 | 188 |
| 롯데정밀화학 | [기재정정]사업보고서 (2024.12) | 20250327000664 | 53 | 790 | 920 | 21 | 189 |
| 롯데정밀화학 | [기재정정]사업보고서 (2023.12) | 20240329003375 | 53 | 1,269 | 1,347 | 25 | 189 |
| 롯데정밀화학 | 분기보고서 (2026.03) | 20260515001167 | 58 | 384 | 470 | 17 | 163 |
| 롯데정밀화학 | 반기보고서 (2026.06) | 20260814002262 | 58 | 406 | 496 | 16 | 168 |
| 롯데정밀화학 | 분기보고서 (2026.09) | 20261116001072 | 58 | 381 | 463 | 20 | 170 |
| 세아베스틸지주 | 사업보고서 (2025.12) | 20260316001503 | 58 | 975 | 1,207 | 16 | 244 |
| 세아베스틸지주 | 사업보고서 (2024.12) | 20250318000465 | 52 | 961 | 1,157 | 26 | 245 |
| 세아베스틸지주 | 사업보고서 (2023.12) | 20240312000629 | 52 | 581 | 830 | 171 | 245 |
| 세아베스틸지주 | 분기보고서 (2026.03) | 20260515002787 | 58 | 628 | 755 | 15 | 216 |
| 세아베스틸지주 | 반기보고서 (2026.06) | 20260814003802 | 58 | 661 | 795 | 15 | 224 |
| 세아베스틸지주 | 분기보고서 (2026.09) | 20261116001409 | 58 | 656 | 790 | 15 | 228 |
| NC | 사업보고서 (2025.12) | 20260318001448 | 59 | 941 | 1,092 | 15 | 350 |
| NC | [기재정정]사업보고서 (2024.12) | 20250328002285 | 54 | 988 | 1,127 | 22 | 302 |
| NC | [기재정정]사업보고서 (2023.12) | 20240322000989 | 54 | 1,043 | 1,175 | 27 | 325 |
| NC | 분기보고서 (2026.03) | 20260515002636 | 59 | 698 | 797 | 15 | 316 |
| NC | 반기보고서 (2026.06) | 20260814003764 | 59 | 788 | 938 | 15 | 336 |
| NC | 분기보고서 (2026.09) | 20261116002195 | 59 | 717 | 829 | 15 | 367 |
| 휴젤 | 사업보고서 (2025.12) | 20260320000349 | 59 | 689 | 852 | 31 | 272 |
| 휴젤 | 사업보고서 (2024.12) | 20250321000621 | 53 | 705 | 867 | 20 | 238 |
| 휴젤 | 사업보고서 (2023.12) | 20240321001843 | 53 | 469 | 699 | 180 | 172 |
| 휴젤 | 분기보고서 (2026.03) | 20260515000615 | 59 | 589 | 720 | 41 | 189 |
| 휴젤 | 반기보고서 (2026.06) | 20260814001402 | 59 | 614 | 758 | 46 | 223 |
| 휴젤 | 분기보고서 (2026.09) | 20261113000357 | 59 | 617 | 752 | 24 | 266 |
| JB금융지주 | 사업보고서 (2025.12) | 20260318001225 | 56 | 1,547 | 1,925 | 212 | 310 |
| JB금융지주 | 사업보고서 (2024.12) | 20250319000926 | 50 | 1,278 | 1,723 | 42 | 292 |
| JB금융지주 | [기재정정]사업보고서 (2023.12) | 20240507000432 | 51 | 1,266 | 1,716 | 206 | 272 |
| JB금융지주 | 분기보고서 (2026.03) | 20260515002210 | 56 | 1,270 | 1,564 | 234 | 243 |
| JB금융지주 | [기재정정]반기보고서 (2026.06) | 20261116000949 | 57 | 1,153 | 1,340 | 49 | 261 |
| JB금융지주 | 분기보고서 (2026.09) | 20261116001635 | 56 | 1,076 | 1,250 | 52 | 271 |
| 한섬 | 사업보고서 (2025.12) | 20260313001074 | 58 | 680 | 850 | 32 | 179 |
| 한섬 | [기재정정]사업보고서 (2024.12) | 20250829000928 | 53 | 576 | 767 | 38 | 193 |
| 한섬 | 사업보고서 (2023.12) | 20240315000735 | 52 | 404 | 709 | 179 | 186 |
| 한섬 | 분기보고서 (2026.03) | 20260515001264 | 58 | 395 | 483 | 26 | 135 |
| 한섬 | 반기보고서 (2026.06) | 20260814003340 | 58 | 424 | 515 | 26 | 139 |
| 한섬 | 분기보고서 (2026.09) | 20261113001132 | 58 | 405 | 490 | 26 | 148 |
| 삼양식품 | 사업보고서 (2025.12) | 20260318001082 | 59 | 775 | 918 | 18 | 205 |
| 삼양식품 | 사업보고서 (2024.12) | 20250318001186 | 52 | 739 | 895 | 30 | 194 |
| 삼양식품 | 사업보고서 (2023.12) | 20240320001358 | 52 | 397 | 659 | 86 | 171 |
| 삼양식품 | 분기보고서 (2026.03) | 20260513000571 | 59 | 366 | 445 | 18 | 161 |
| 삼양식품 | 반기보고서 (2026.06) | 20260814003053 | 59 | 497 | 578 | 19 | 192 |
| 삼양식품 | 분기보고서 (2026.09) | 20261116001082 | 59 | 378 | 456 | 19 | 192 |
| 에이피알 | 사업보고서 (2025.12) | 20260323001257 | 58 | 635 | 774 | 18 | 268 |
| 에이피알 | 사업보고서 (2024.12) | 20250321001576 | 52 | 429 | 604 | 108 | 175 |
| 에이피알 | 사업보고서 (2023.12) | 20240321000964 | 52 | 473 | 664 | 181 | 163 |
| 에이피알 | 분기보고서 (2026.03) | 20260515001577 | 58 | 376 | 480 | 18 | 217 |
| 에이피알 | 반기보고서 (2026.06) | 20260814002503 | 58 | 465 | 574 | 19 | 217 |
| 에이피알 | 분기보고서 (2026.09) | 20261113001366 | 58 | 378 | 460 | 18 | 227 |
| CJ CGV | 사업보고서 (2025.12) | 20260318001114 | 58 | 757 | 934 | 15 | 235 |
| CJ CGV | [기재정정]사업보고서 (2024.12) | 20250321001474 | 53 | 905 | 1,100 | 53 | 252 |
| CJ CGV | 사업보고서 (2023.12) | 20240318000720 | 52 | 418 | 691 | 244 | 262 |
| CJ CGV | 분기보고서 (2026.03) | 20260515001387 | 58 | 310 | 414 | 15 | 190 |
| CJ CGV | 반기보고서 (2026.06) | 20260814003075 | 58 | 392 | 528 | 15 | 200 |
| CJ CGV | 분기보고서 (2026.09) | 20261116001326 | 58 | 315 | 418 | 15 | 208 |
| JYP Ent. | 사업보고서 (2025.12) | 20260318001519 | 58 | 549 | 678 | 15 | 271 |
| JYP Ent. | 사업보고서 (2024.12) | 20250317000598 | 52 | 360 | 522 | 105 | 202 |
| JYP Ent. | 사업보고서 (2023.12) | 20240318000479 | 52 | 374 | 489 | 103 | 196 |
| JYP Ent. | 분기보고서 (2026.03) | 20260515002272 | 58 | 398 | 476 | 14 | 202 |
| JYP Ent. | 반기보고서 (2026.06) | 20260814003204 | 58 | 497 | 613 | 14 | 219 |
| JYP Ent. | 분기보고서 (2026.09) | 20261113001566 | 58 | 414 | 493 | 14 | 232 |
| 하이브 | 사업보고서 (2025.12) | 20260320000802 | 58 | 897 | 1,077 | 18 | 265 |
| 하이브 | 사업보고서 (2024.12) | 20250321001187 | 52 | 888 | 1,023 | 14 | 264 |
| 하이브 | [기재정정]사업보고서 (2023.12) | 20240322001002 | 53 | 962 | 1,082 | 20 | 226 |
| 하이브 | 분기보고서 (2026.03) | 20260515001930 | 58 | 506 | 633 | 18 | 185 |
| 하이브 | 반기보고서 (2026.06) | 20260814004127 | 58 | 649 | 789 | 18 | 180 |
| 하이브 | 분기보고서 (2026.09) | 20261116001746 | 58 | 512 | 632 | 19 | 189 |
| 제주항공 | 사업보고서 (2025.12) | 20260318001439 | 58 | 623 | 770 | 15 | 205 |
| 제주항공 | 사업보고서 (2024.12) | 20250318001006 | 52 | 628 | 771 | 16 | 211 |
| 제주항공 | 사업보고서 (2023.12) | 20240320001373 | 52 | 457 | 696 | 122 | 147 |
| 제주항공 | 분기보고서 (2026.03) | 20260515002947 | 58 | 459 | 554 | 15 | 125 |
| 제주항공 | 반기보고서 (2026.06) | 20260814003505 | 58 | 517 | 627 | 15 | 127 |
| 제주항공 | 분기보고서 (2026.09) | 20261116001567 | 58 | 479 | 579 | 17 | 154 |
| DL이앤씨 | [기재정정]사업보고서 (2025.12) | 20260814003447 | 62 | 1,217 | 1,597 | 16 | 271 |
| DL이앤씨 | [기재정정]사업보고서 (2024.12) | 20250814001988 | 56 | 1,120 | 1,471 | 19 | 308 |
| DL이앤씨 | [기재정정]사업보고서 (2023.12) | 20240328001465 | 56 | 1,971 | 2,176 | 23 | 298 |
| DL이앤씨 | 분기보고서 (2026.03) | 20260515002440 | 61 | 825 | 1,060 | 15 | 165 |
| DL이앤씨 | 반기보고서 (2026.06) | 20260814003712 | 61 | 1,042 | 1,321 | 15 | 212 |
| DL이앤씨 | 분기보고서 (2026.09) | 20261113001106 | 61 | 944 | 1,191 | 15 | 223 |
| 현대백화점 | 사업보고서 (2025.12) | 20260318001314 | 58 | 1,041 | 1,253 | 92 | 322 |
| 현대백화점 | 사업보고서 (2024.12) | 20250318001045 | 52 | 1,057 | 1,255 | 93 | 301 |
| 현대백화점 | 사업보고서 (2023.12) | 20240318000213 | 52 | 1,019 | 1,199 | 71 | 281 |
| 현대백화점 | 분기보고서 (2026.03) | 20260515001870 | 58 | 711 | 826 | 59 | 287 |
| 현대백화점 | 반기보고서 (2026.06) | 20260814003395 | 58 | 799 | 978 | 63 | 283 |
| 현대백화점 | 분기보고서 (2026.09) | 20261116001557 | 58 | 706 | 839 | 45 | 250 |
| LIG디펜스앤에어로스페이스 | 사업보고서 (2025.12) | 20260323001211 | 58 | 791 | 971 | 15 | 225 |
| LIG디펜스앤에어로스페이스 | 사업보고서 (2024.12) | 20250321002001 | 52 | 758 | 948 | 16 | 204 |
| LIG디펜스앤에어로스페이스 | [기재정정]사업보고서 (2023.12) | 20240320001078 | 53 | 875 | 1,023 | 18 | 201 |
| LIG디펜스앤에어로스페이스 | 분기보고서 (2026.03) | 20260515001051 | 58 | 659 | 798 | 15 | 166 |
| LIG디펜스앤에어로스페이스 | [기재정정]반기보고서 (2026.06) | 20260825000158 | 59 | 689 | 845 | 17 | 161 |
| LIG디펜스앤에어로스페이스 | 분기보고서 (2026.09) | 20261116000096 | 58 | 690 | 860 | 15 | 164 |
| 클래시스 | 사업보고서 (2025.12) | 20260323001541 | 58 | 751 | 859 | 16 | 235 |
| 클래시스 | 사업보고서 (2024.12) | 20250321001623 | 52 | 480 | 637 | 22 | 184 |
| 클래시스 | 사업보고서 (2023.12) | 20240320000675 | 52 | 348 | 505 | 66 | 157 |
| 클래시스 | 분기보고서 (2026.03) | 20260515001293 | 58 | 474 | 541 | 15 | 177 |
| 클래시스 | 반기보고서 (2026.06) | 20260814004072 | 58 | 597 | 677 | 15 | 240 |
| 클래시스 | 분기보고서 (2026.09) | 20261116000298 | 58 | 469 | 543 | 15 | 231 |
| 리가켐바이오 | 사업보고서 (2025.12) | 20260323001538 | 58 | 676 | 822 | 16 | 246 |
| 리가켐바이오 | 사업보고서 (2024.12) | 20250321001484 | 52 | 434 | 657 | 96 | 218 |
| 리가켐바이오 | 사업보고서 (2023.12) | 20240321001910 | 52 | 396 | 607 | 139 | 229 |
| 리가켐바이오 | 분기보고서 (2026.03) | 20260515002175 | 58 | 456 | 534 | 16 | 200 |
| 리가켐바이오 | 반기보고서 (2026.06) | 20260814003700 | 58 | 541 | 641 | 15 | 211 |
| 리가켐바이오 | 분기보고서 (2026.09) | 20261113000479 | 58 | 510 | 594 | 15 | 233 |


## Task 2.9: 주요사항보고서 (event filings)

Run `67442706d07f`, 2026-11-24: `uv run python -m backend.ingest` over all 30 companies.

### Totals
- **306 event filings** (ADR 0019 estimated 600–900; task 2.8's count pointed to ~350), filed 2023-01-01 to 2026-11-24. With the regular reports: 486 filings, 0 failures, 175,639 chunks (3,815 from events), 41,509 financial lines (unchanged: events have none and the command doesn't ask for them). Row counts in `filings` and `chunks` match the log. A cached run of everything takes 47 s.
- **By company:** 셀트리온 33, 카카오 30, SK하이닉스 24, KB금융 and JB금융지주 22, 삼성전자 20, NAVER 15, … POSCO홀딩스 and LIG디펜스앤에어로스페이스 2. Three companies have none since 2023: LG에너지솔루션, 롯데정밀화학, 세아베스틸지주.
- **24 event types.** Buybacks dominate: 자기주식처분결정 103, 자기주식취득결정 54, 자기주식취득신탁계약체결결정 37, …해지결정 26. Then 회사합병결정 13, 유상증자결정 12, 상각형조건부자본증권발행결정 11, 자본으로인정되는채무증권발행결정 7, plus splits, capital reductions, bond issues and overseas listings.
- **Size:** 4–108 chunks per filing (median 9), at most 6 page breaks. The largest are mergers and splits: 카카오's 회사합병결정 108, 에코프로비엠's 전환사채권발행결정 81, 카카오's 회사분할결정 76.
- **First run:** 306 documents downloaded (60 `list.json` calls for the two types, 13 for earlier versions). Every filing passes the parse-coverage check (task 2.8a) unchanged.

### What the run turned up
1. **Every `[첨부정정]` final version had no document (13 of 13).** DART answers 014 for each, like 제주항공's FY2025 report in task 2.8. The fallback now also covers events. Events have no period to match, so it takes the newest earlier version with the same event type, filed within the year before, that DART marks `정` in `rm` (a later correction exists). All 13 resolved, mostly to the original filed 1–2 days earlier. 리가켐바이오's 유상증자결정 went back 2.5 months, to 2024-01-15. JYP Ent.'s went to a `[첨부추가]` version: its `[첨부정정]` predecessor had no document either. As in 2.8, the 014 answer isn't cached, so each rerun spends 2 calls on each of these 13.
2. **`[연장결정]` isn't a correction.** 클래시스 has 3 `[연장결정]주요사항보고서(자기주식취득신탁계약체결결정)`: a buyback trust extended, a decision of its own. `event_type` stays DART's name in parentheses, and the header removes only correction prefixes (`[기재정정]`, `[첨부정정]`, `[첨부추가]`). So these headers keep `[연장결정]`.
3. **Tiny chunks: 724 of 3,815 (19%) are under 40 chars.** Almost all are one-cell heading tables such as `【자기주식 취득금액 한도】` (83), `【자기주식 처분 결정 전 자기주식 보유현황】` (84) or `11. 기타 투자판단에 참고할 사항` (71). DART draws them as a bordered table of their own. The chunker's title rule (task 2.3) attaches short text lines to the next table, but not one-cell tables, so the heading and its table land in separate chunks. Searching for the heading finds an empty chunk. Fixing it means extending the title rule to one-cell tables.
4. **Oversized chunks: 358 event chunks (9.4%) over 3,000 chars, up to 23,976** (카카오's 2026 회사분할결정). All are tables, and 275 come from 회사분할결정: the 분할방법 row and similar hold pages of legal prose in one cell. The corpus total is now 1,808. Task 3.0 (first in step 3) splits these too.
5. **A later correction leaves the earlier version stored.** For a regular report, a new version replaces the stored row for the same period. An event has no period, so a rerun after DART posts `[기재정정]` for a stored event would keep both receipts. This doesn't matter once the corpus snapshot (task 3.3) is frozen. It matters for the live app's rolling updates (step 7).


## Checkpoint 2 spot-check (2026-11-25)

One random table chunk per company from its latest 사업보고서, plus a mid-cap, a bank, a quarterly and two event types, each compared with DART's viewer. The owner's verdict: good. Two problems turned up, both folded into task 3.0 (these are its "before" numbers):

1. **Split tables lose their second header row.** DART marks header rows with `<THEAD>`, often two (`당기말` over `지분율 | 취득원가 | 장부금액`). The parser ignores `<THEAD>` and the splitter repeats only the first markdown row, so continuation chunks can't say which column is which (카카오 FY2025 사업보고서, chunks 830 → 831). Of 148,214 table chunks, 9,906 are continuation pieces and 5,886 of those have a merged first header row: a rough count of the affected chunks.
2. **Units inside the table aren't captured.** When the unit is a merged row inside the table (`| (단위:천원) | (단위:천원) | … |`) or has a prefix (`(원화 단위: 백만원)`), the text keeps it but `unit` is empty. 65,894 table chunks have no unit; 8,008 of them hold 7+ digit amounts (not all for this reason).

## Task 3.0: oversized rows, header rows and units (2026-11-25)

Rule: ADR 0026 (amends 0017 and 0006). Re-ingested from the cache: 486 filings, 0 failures, 47 s. The 14 "downloads" in the log are the known `[첨부정정]` finals that ask DART again on every run; no new documents.

| | Before (step 2) | After |
|---|---|---|
| Chunks | 175,639 | 175,503 (148,078 tables) |
| Over 3,000 chars | 1,808 (358 events), largest 23,976 | **0**, largest 3,000 |
| Rows split inside a cell | none (a row was never cut) | 215 rows → 731 pieces, each with `row_no` |
| Continuation pieces of split tables | 9,906; ~5,886 missing a header row | 9,437, all repeating every `<THEAD>` row |
| Table chunks without a unit | 65,894; 8,008 with 7+ digit amounts | 61,453; 4,768 with 7+ digit amounts |
| Chunks under 40 chars | 10,564 | 10,564 (unchanged; one-cell heading tables still wait for the step 3 eval; fixed in task 3.6, below) |

What the work turned up:
1. **The oversized chunks weren't mostly long prose cells.** ~950 were a long first row repeated as the "header" of a table without `<THEAD>` (LIG디펜스앤에어로스페이스's 정관 row, 4,082 chars on every piece). ~550 were one genuinely long cell. Long merged cells were also written once per column they covered.
2. **Repeating every `<THEAD>` row (the approved rule) first made things worse: 2,706 over, largest 39,262.** These were the XBRL notes tables (재무제표 주석): 25–316 columns and 3–4 header rows, so the header alone nearly filled the limit. Splitting wide tables into column groups (each keeps its label columns and every header row, sliced) brought it to 0 for +274 chunks in an offline run over the cache. ADR 0006 had deferred this ("very wide tables"). The owner left the call to Claude.
3. **Still without a unit (4,768 table chunks with big numbers):** mostly tables whose unit is per row or per column (`발행주식수 (단위: 주)`, `총액 (원)`), or that have no unit text at all. Not a parser gap; the agent reads the unit from the row text (step 6).
4. Kakao FY2025's 관계기업 table (the checkpoint 2 example) now shows `당기말` above `지분율(주10) | 취득원가 | 장부금액` on every piece.

## Task 3.6: caption-only tables (2026-11-25)

Rule: ADR 0032 (amends 0017). Re-ingested from the cache: 486 filings, 0 failures, 124 s, the same 14 `[첨부정정]` re-asks.

| | Before (task 3.0) | After |
|---|---|---|
| Chunks | 175,503 (148,078 tables) | 151,753 (124,327 tables) |
| Under 150 chars | 50,831 | 27,401 |
| Under 40 chars | 10,564 | 2,730 |
| Event chunks / under 40 | 3,815 / 724 | 2,534 / 93 |
| Over 3,000 chars | 0 | 0 |

Keyword baseline: recall@10 0.15 → 0.16 (paired +0.014 [0.000, +0.034]); short chunks in the top 10: 26% → 17% (`evals/results/README.md`).

## Checkpoint 4: stored size against the hosted plan (2026-11-27)

Measured on the local stack after step 4 (486 filings, 151,413 chunks, one BGE-M3 `full` vector each as `halfvec(1024)`, `labels` vectors already deleted). ADR 0018 estimated ~0.9–1.3 GB with search indexes.

| Table | On disk (total) | Live rows | Indexes |
|---|---|---|---|
| `chunks` | 903 MB | 384 MB | 109 MB (keyword + metadata) |
| `chunk_embeddings` | 813 MB | 308 MB | 395 MB (HNSW 390 MB) |
| `financials` | 20 MB | | 6 MB |
| Whole database | 1.76 GB | | |

- The local figure carries leftovers from re-ingests (`chunks` on disk is ~400 MB above its live rows plus indexes). A fresh hosted load should come to about **1.3–1.4 GB**: live rows ~0.7 GB, indexes ~0.5 GB, plus page overhead. The top of ADR 0018's range.
- **Free tier (500 MB): doesn't fit**, by about 2.7×. **Supabase Pro (8 GB included): fits** at ~17%, leaving room for a second vector variant (~0.7 GB each with its index) or the `xbrl_facts` table (ADR 0037) if step 6a adopts it.
- For step 7: build the HNSW index after the bulk load, with enough `maintenance_work_mem` for a 390 MB index (a small Pro compute has 1 GB RAM, so the build may spill to disk and run slower, not fail); vacuum after re-ingests.
