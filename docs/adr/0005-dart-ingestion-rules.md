# ADR 0005: How we read DART filings

Date: 2026-11-23 · Status: accepted (build step 1) · Rule 4 amended by ADR 0013 and ADR 0019

## Context
The first real run (Samsung Electronics) exposed DART behaviours the spec didn't cover. Details in `research/findings/dart-api.md`.

## Decision
1. **Look companies up by stock code, never by name:** unlisted companies can share a listed company's name.
2. **Keep fiscal year and filing date apart:** fiscal year from the report name, e.g. "(2025.12)"; filing date from DART's receipt date.
3. **Final versions only:** `last_reprt_at=Y`, so a corrected report (기재정정) replaces the original.
4. **Filter annual reports by name in our code:** keep reports whose name contains "사업보고서". DART ignores `pblntf_detail_ty=A001` and returns quarterly and half-year reports too.
5. **Main document = `<rcept_no>.xml`** in the ZIP; attachments (audit reports) are skipped for now. Fallback: the largest XML file.
6. **Escape stray `&` before parsing:** lxml's recover mode drops a bare `&`, which turns "R&D" into "RD".
7. **Cache every download** in `data/raw/` and never re-download (20,000 calls/day limit).

## Consequences
- The first run fetched a 분기보고서 until rule 4 was added; re-check any other API filter we rely on in the same way.
- Attachments may matter for questions about the audit opinion; revisit in step 2 if the test set needs them.
