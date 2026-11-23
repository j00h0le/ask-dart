# DART OpenAPI and report XML: what the first real run showed

Date: 2026-11-23 · Source: build step 1, Samsung Electronics (005930, corp_code 00126380), 사업보고서 (2025.12), rcept_no 20260310002820, filed 2026-03-10.

## API
- `list.json` ignores `pblntf_detail_ty=A001`: with `pblntf_ty=A` it returned all 12 periodic reports for 3 years (분기, 반기, 사업). Filter by report name ourselves (ADR 0005).
- `last_reprt_at=Y` is accepted; no 기재정정 appeared for Samsung in this window, so it's not proven yet.
- Official docs for `list.json`: https://opendart.fss.or.kr/guide/detail.do?apiGrpCd=DS001&apiId=2019001 (checked 2026-11-23). `last_reprt_at` defaults to N (corrections included); `page_count` max 100; without `corp_code` the date range is capped at 3 months, with it no cap is stated. Corrected reports carry a name prefix such as `[기재정정]`.
- Cost per company, first run: 3 calls (corpCode.zip, list, document). Cached reruns: 1 call (list).

## ZIP and XML
- The ZIP held 3 XML files: `<rcept_no>.xml` (main report) and `_00760`, `_00761` (audit reports).
- Root tags: `DOCUMENT`, `DOCUMENT-NAME`, `COMPANY-NAME`, `BODY`; sections are `SECTION-1`/`SECTION-2` with a `TITLE` child; tables use `TABLE/TBODY/TR` with cells in `TD`, `TH`, `TE`, `TU`.
- Merged cells: `ROWSPAN`/`COLSPAN` attributes, up to `COLSPAN="40"` and `ROWSPAN="91"` (ADR 0006).
- A bare `&` (e.g. "R&D") is invalid XML and must be escaped before recover-mode parsing (ADR 0005).
- 189 `<PGBRK>` page breaks; likely not the printed page numbers (ADR 0007).

## Content
- Main report: 59 sections, ~1,960 tables, ~1.5 MB of markdown. The two financial-statement notes sections (연결재무제표 주석 + 재무제표 주석) alone are ~340k characters and ~1,400 tables.
- Units sit in a separate one-cell table just before the data table, e.g. "(단위 : 억원)". Step 2 must attach the unit to the next table.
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
