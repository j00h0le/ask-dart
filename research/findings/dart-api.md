# DART OpenAPI and report XML: what the first real run showed

Date: 2026-11-23 · Source: build step 1, Samsung Electronics (005930, corp_code 00126380), 사업보고서 (2025.12), rcept_no 20260310002820, filed 2026-03-10.

## API
- `list.json` ignores `pblntf_detail_ty=A001`: with `pblntf_ty=A` it returned all 12 periodic reports for 3 years (분기, 반기, 사업). Filter by report name ourselves (ADR 0005).
- `last_reprt_at=Y` is accepted; no 기재정정 appeared for Samsung in this window, so it's not proven yet.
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
