# DART OpenAPI and report XML: what the first real run showed

Date: 2026-11-23 · Source: build step 1, Samsung Electronics (005930, corp_code 00126380), 사업보고서 (2025.12), rcept_no 20260310002820, filed 2026-03-10.

## API
- `list.json` ignores `pblntf_detail_ty=A001`: with `pblntf_ty=A` it returned all 12 periodic reports for 3 years (분기, 반기, 사업). Filter by report name ourselves (ADR 0005).
- `last_reprt_at=Y` is accepted; no 기재정정 appeared for Samsung in this window, so it's not proven yet.
- Official docs for `list.json`: https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019001 (checked 2026-11-23). `last_reprt_at` defaults to N (corrections included); `page_count` max 100; without `corp_code` the date range is capped at 3 months, with it no cap is stated. Corrected reports carry a name prefix such as `[기재정정]`.
- Cost per company, first run: 3 calls (corpCode.zip, list, document). Cached reruns: 1 call (list).
- **The key travels in the query string** (`crtfc_key`), and httpx names the full URL in its errors. The client turns HTTP and connection errors into `DartHttpError` without the URL, so a logged failure never shows the key (checkpoint 2).
- **`fnlttSinglAcntAll` names the receipt on every line** (`rcept_no`). A cache keyed by company and period can hold an earlier version's answer after a correction; the ingest compares receipts and fetches again on a mismatch (checkpoint 2, ADR 0023 notes).

## ZIP and XML
- The ZIP held 3 XML files: `<rcept_no>.xml` (main report) and `_00760`, `_00761` (audit reports).
- Root tags: `DOCUMENT`, `DOCUMENT-NAME`, `COMPANY-NAME`, `BODY`; sections are `SECTION-1`/`SECTION-2` with a `TITLE` child; tables use `TABLE/TBODY/TR` with cells in `TD`, `TH`, `TE`, `TU`.
- Merged cells: `ROWSPAN`/`COLSPAN` attributes, up to `COLSPAN="40"` and `ROWSPAN="91"` (ADR 0006).
- A bare `&` (e.g. "R&D") is invalid XML and must be escaped before recover-mode parsing (ADR 0005).
- 189 `<PGBRK>` page breaks; likely not the printed page numbers (ADR 0007); confirmed in task 6a.11, `page-numbers.md`. Other companies' filings have far fewer (SK하이닉스 FY2025: 18), so pages are coarse outside Samsung (task 2.6).
- Text can hold angle-bracket labels like `<기후변화>`, `<정정 전>`, `<표1>`. A Korean word is a valid tag name, so lxml reads them as unclosed elements that swallow the rest of the report. ASCII labels do the same (`<JB금융지주`, `<Ataturk>`, task 2.8), so the parser escapes any `<` that doesn't start one of DART's own tag names, collected from all 180 corpus filings. The ingest command also fails a filing whose raw sections or body tables don't reach the parser (task 2.8a).
- `ENG="..."` attributes (a cell's English name) sometimes have stray quotes (`ENG=""Snow Corporation"`); enough of them make lxml give up and drop the rest of the file. The parser removes the attribute (task 2.6). Details for all 60 filings: `corpus-stats.md`.

## Content
- Main report: 59 sections, ~1,960 tables, ~1.5 MB of markdown. The two financial-statement notes sections (연결재무제표 주석 + 재무제표 주석) alone are ~340k characters and ~1,400 tables.
- Units sit in a separate small table just before the data table, e.g. "(단위 : 억원)". The parser attaches it to the next table (task 2.2, ADR 0017); shapes below.
- A quarterly report has the same section skeleton, but many sections only say "기재하지 않습니다" (not included in quarterly reports): an easy way to spot the wrong report type.
- Sanity value for tests: total revenue 3,336,059억원 for 제57기 (FY2025), from "II. 사업의 내용 › 4. 매출 및 수주상황".

## Corrected reports (task 2.1, all 10 corpus companies, 2023-01-01 to 2026-11-23)
- With `last_reprt_at=Y` each period appeared once: the final version, named e.g. `[기재정정]사업보고서 (2024.12)`, with the **correction's** filing date.
- Corrections are often filed much later, so filing-date order is not period order:
  - 현대자동차 re-filed FY2021 and FY2022 corrections on 2024-03-14, a day after its FY2023 report.
  - KB금융 corrected FY2025 on 2026-06-19, after its 2026 Q1 report (2026-05-15), and re-filed 2021–2023 Q3 reports on 2024-12-30.
  - 카카오 corrected FY2020–FY2023 and most 2023–2024 quarterlies.
- Hence corpus selection goes by the period in the report name (ADR 0013, clarified). Recorded responses for 005930, 005380, 105560 and 035720 are test fixtures in `tests/fixtures/list_json/`.
- All 10 companies: 16–18 regular reports in the window, one page each; all December year-ends.

## Parsing and chunking (tasks 2.2–2.4, Samsung FY2025 사업보고서 and 2026 3분기보고서)
- Unit captions are always **borderless (`BORDER="0"`) tables of 1–5 rows** containing "단위": a lone "(단위 : 억원)", a "(기준일 : … ) (단위 : 주, %)" line, a statement title block ("연결 재무상태표 / 제 57 기 … 현재 / (단위 : 백만원)"), or a label like "[비감사용역 체결 현황] (단위 : 백만원)". Inside the notes a caption can also be a plain `<P>(단위 : 백만원)</P>`.
- Bordered tables can mention units in a cell ("보유주식수(단위: 주)"); those are data, not captions.
- The notes to the financial statements sit inside **borderless layout tables** whose single cell holds paragraphs and real tables (7 in the annual report, 4 in the quarterly). Drawn as one grid they became one 119k-character "table"; the parser now walks into them.
- Table titles ("[자기주식 보유현황]", "7. 매출채권 및 미수금", intros ending in "다음과 같습니다.") are separate paragraphs right before the table: 80% of the text right before a table is ≤ 80 characters.
- Result: 919 tables (489 with a unit) in the annual report; 1,216 chunks, 47 distinct section paths, all `<PGBRK>`s fall between blocks (no block spans a page break). The quarterly report: 562 tables (307 with a unit), 741 chunks.
- Sections are only two levels deep (`SECTION-1`/`SECTION-2`); the notes' "가.", "1." subheadings are paragraphs, not sections, so one notes section yields hundreds of chunks with the same path.

## 주요사항보고서 (event filings, checked 2026-11-23 for ADR 0019)
- DART's `list.json` guide: `pblntf_ty` B = 주요사항보고; detail types `B001` 주요사항보고서, `B002`/`B003` pre-자본시장법 forms. The rest: C 발행공시, D 지분공시, E 기타공시, F 외부감사관련, G 펀드공시, H 자산유동화, I 거래소공시, J 공정위공시.
- Live `list.json` (`pblntf_ty=B`, `last_reprt_at=Y`, 2023-01-01 to 2026-11-23): 삼성전자 20, 카카오 30, KB금융 22 filings. One filing per event, named `주요사항보고서(<event>)`; corrections carry `[기재정정]` or `[첨부정정]`. Most common: 자기주식처분결정 / 자기주식취득결정 (KB금융 also 자기주식취득신탁계약체결·해지결정 and 상각형조건부자본증권발행결정); also 회사합병결정, 회사분할결정, 감자결정, 전환·교환사채권발행결정, 해외증권시장 상장·상장폐지.
- One downloaded filing (삼성전자 주요사항보고서(자기주식취득결정), rcept_no 20260821000616, filed 2026-08-21): one XML file in the ZIP (no attachments), ~35 KB, dart4 format, `DOCUMENT-NAME` "주요사항보고서(자기주식 취득 결정)"; our parser reads it unchanged: sections "주요사항보고서 / 거래소 신고의무 사항" and "자기주식 취득 결정", 7 tables, 28 blocks, one page. The event's terms sit in a form-style table (numbered rows like "1. 취득예정주식(주)"), with notes as paragraphs after it.
- Calls for this check: 5 (3 lists, 1 list repeated, 1 download, cached in `data/raw/`).

## DART viewer link (checked 2026-11-23, ADR 0021)
- `https://dart.fss.or.kr/dsaf001/main.do?rcpNo=<rcept_no>` opens a filing in DART's viewer; for 20260310002820 the page title is "삼성전자/사업보고서/2026.03.10".

## What else the OpenAPI offers (checked 2026-11-24, after task 2.8)
Source: DART's developer guide, https://opendart.fss.or.kr/guide/main.do?apiGrpCd=DS001 (and `DS002`, `DS003`, `DS005`). The guide lists names only; each endpoint's request and response format is on its own detail page, which hasn't been read yet.

- **The original document is the only full text.** DS001 공시서류원본파일 (`document.xml`) is the only endpoint that returns a filing's whole text. DART's website also has an HTML viewer and PDFs, but they aren't in the API. Parsing the XML can't be avoided.
- **Six groups:** DS001 공시정보 (search, company profile, original document, stock-code list), DS002 정기보고서 주요정보, DS003 정기보고서 재무정보, DS004 지분공시 종합정보, DS005 주요사항보고서 주요정보, DS006 증권신고서 주요정보.
- **DS002 정기보고서 주요정보: 30 structured endpoints** taken from regular reports, for example 주식의 총수, 자기주식 취득 및 처분, 배당, 증자(감자), 최대주주 and its changes, 소액주주, 임원, 직원, 감사용역, 타법인 출자, and individual pay. The individual-pay endpoints come in two versions, for reports filed up to 2026-04 and from 2026-05. Not used yet.
- **DS003 정기보고서 재무정보: 7 endpoints.** 단일회사 전체 재무제표 feeds the `financials` table (task 2.7). The group also has key accounts and key ratios (single and multi-company), the XBRL taxonomy, and **재무제표 원본파일(XBRL)** (detail page `apiId=2019019`). It serves all 180 of our regular filings; 159 include the notes (checked 2026-11-26, `xbrl-coverage.md`).
- **DS005 주요사항보고서 주요정보: 36 structured endpoints**, one per event type, for example 유상증자·무상증자·감자 결정, 회사합병·분할 결정, 주식교환·이전 결정, 자기주식 취득 결정, 전환사채권 발행결정, 소송 등의 제기, 부도발생, 회생절차 개시신청. They give each event's terms as fields, which the XML (task 2.9) only has in form-style tables.
- **Detail pages read (2026-12-03, task 6b.10, ADR 0068):** https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS002&apiId=<id> and the DS005 equivalent.
  - **DS002** (`GET https://opendart.fss.or.kr/api/<name>.json`) takes `crtfc_key`, `corp_code`, `bsns_year` (data from 2015) and `reprt_code` (11013 Q1, 11012 H1, 11014 Q3, 11011 FY). Responses carry `rcept_no` and `stlm_dt` (결산기준일).
    - 직원 현황 `empSttus` (2019011): per 사업부문 and 성별, regular and contract counts, `sm` total, `avrg_cnwk_sdytrn`, `fyer_salary_totamt`, `jan_salary_am`.
    - 최대주주 현황 `hyslrSttus` (2019007): name, relation, stock kind, opening and closing shares and stake.
    - 배당에 관한 사항 `alotMatter` (2019005): `se`, `stock_knd`, `thstrm`/`frmtrm`/`lwfr`. The page's example for `se` describes another item.
    - 주식의 총수 현황 `stockTotqySttus` (2020002): issued, treasury (`tesstk_co`) and outstanding (`distb_stock_co`) shares, among others.
    - 자기주식 취득 및 처분 현황 `tesstkAcqsDspsSttus` (2019006): method, opening, acquired, disposed, retired, closing.
    - 회계감사인의 명칭 및 감사의견 `accnutAdtorNmNdAdtOpinion` (2020009): auditor, opinion, `emphs_matter`, `core_adt_matter` (from 2019-12-09).
    - 증자(감자) 현황 `irdsSttus` (2019004): the response lists only decrease fields.
  - **DS005** takes `corp_code` and `bgn_de`/`end_de` (first receipt date, from 2015). Responses carry `rcept_no` and no base date.
    - 자기주식 취득 결정 `tsstkAqDecsn` (2020038): planned shares and amount, period, purpose, method, holdings before.
    - 자기주식취득 신탁계약 체결 결정 `tsstkAqTrctrCnsDecsn` (2020040): contract amount, period, purpose, counterparty, board date.
    - 유상증자 결정 `piicDecsn` (2020023): new shares, par value, shares before, funds by purpose, method.
  - **Limits stated:** error 020 above about 20,000 requests (no per-day quota is stated on the pages); error 021 above 100 companies per call.
- **Detail pages read (2026-12-04, task 6b.10d):** the three DS005 pages ADR 0068 left: 자기주식 처분 결정 `tsstkDpDecsn` (2020039: planned shares, prices and amounts, period, purpose, method split, holdings before, decision date, daily limits), 자기주식취득 신탁계약 해지 결정 `tsstkAqTrctrCcDecsn` (2020041: contract amount before and after, period, purpose, institution, return method) and 회사합병 결정 `cmpMgDecsn` (2020050: method, form, purpose, ratio and its basis, external valuation, new shares, the counterparty's latest financials, the new company, the schedule, bypass listing, appraisal rights; no `stlm_dt`). Every page: `status` 000 normal, 013 no data, 020 over the limit, 100 bad field value, 800 maintenance. Field lists as coded: `backend/ingest/report_facts.py`.
- **Report facts fetched (2026-12-04, task 6b.10d, ADR 0072):** 1,404 calls for the 486 stored filings, cached in `data/raw/report_facts/`; every row's `rcept_no` was a stored filing. 6,587 DART rows read into 27,290 facts: 감사의견 3,446, 배당 3,729, 직원 2,933 (138 company headcounts), 최대주주 10,094, 주식의 총수 2,214, 자기주식 현황 1,420; events: 자기주식 취득 773, 처분 1,377, 신탁 체결 475, 해지 279, 유상증자 80, 합병 470.
  - **Quirks:** Q1 and Q3 reports mostly answer 직원 현황 with one blank row (현대위아's do have rows). Some employee tables print 성별합계 rows beside the parts (삼성전자, NC 2023, 셀트리온 H1 2026); NC 2024 repeats (연구개발, 남), so no total; 에코프로비엠 prints "-" for no women in a division. 평균 근속연수 is "13.6" at some companies and "14년 11개월" at others (kept as text). 주식의 총수 has notes in number columns ("주식병합 등"). A half-year 배당 row's first figure is the year to date. Labels repeat (two 감사의견 rows for the same 기; one person twice among shareholders).
  - **Skipped:** fields the mapping doesn't name stay only in the cache; company headcount is refused for NC 2024 FY. Of 306 stored event filings, 242 have facts; 59 are event types outside the six read (상각형조건부자본증권, 회사분할, 감자, CB/EB 발행 and others), and 3 are corrections of events DART's range doesn't return (NAVER's two 2026-03-23 [기재정정] 자기주식처분결정, 클래시스's 2023-09-04 신탁계약 연장), most likely of decisions first filed before the window.
- **Possible use (not decided):** agent tools beside `get_financials` (step 6) for the most-asked DS002 and DS005 items, so exact figures don't depend on parsing tables. An ablation can then compare a structured lookup with search over the text. Adopting any of this needs an ADR and the owner's OK.
