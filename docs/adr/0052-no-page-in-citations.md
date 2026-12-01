# ADR 0052: Citations carry no page: no filing's page breaks match the pages a reader can open

Date: 2026-12-01 · Status: accepted (owner, 2026-12-01) · Task 6a.11 · Amends ADR 0007 and ADR 0025

## Context
- ADR 0025 kept a page in citations ("page in DART XML", counted from `<PGBRK>` page breaks) only for filings whose breaks are one per printed page, flagged per filing by a threshold on characters per page break, to be set by checking filings on both sides of it.
- The check (`research/findings/page-numbers.md`) found two things. DART's HTML viewer shows no page numbers at all: a break is 24 px of blank space. In the PDF behind the viewer's download button, our page N is never printed page N, and the gap grows through the document, even in the filing with the densest breaks in the corpus. The breaks are ones the filer inserted, not pagination.
- So the "about 30 filings with real pages" ADR 0025 assumed don't exist. A flag would be off for every stored filing.

## Decision
- **A citation is the section path plus the link to the filing in DART's viewer** (ADR 0007, 0021), with a cell's row and column or a calculation's inputs where they apply (ADR 0042, 0049). **Never a page.**
- **No per-filing page flag and no migration.** ADR 0025's threshold task closes with the measurement.
- Chunks keep `page_start`/`page_end`: they order passages within a filing, and our own source viewer (step 7) can use them to place a passage. They are not shown to the reader as a page.

## Alternatives
- **Printed pages from DART's PDFs:** download each filing's PDF and map chunks to its pages. Exact, but it reaches beyond DART's API (ADR 0021), needs a PDF parser and a download per new filing, and text runs repeat between the report and its attached audit report, so matching is not clean. Revisit only if readers ask for pages.
- **Keep the flag with a strict threshold:** builds a migration for a field that is off everywhere.
- **Pages everywhere, labelled "page in DART XML"** (ADR 0007): a number nothing a reader opens can confirm.

## Consequences
- Success criterion 1 (SPEC §2), the generate step and the UI's source chips cite section path + DART link only.
- Task 6a.11 needs no migration or pgTAP test; `backend/agent/citations.py` already renders no page, and a test now guards that.
- The section path carries more weight: where a section is long, the passage text in our source viewer is how a reader finds the spot.
