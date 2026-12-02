# ADR 0007: Cite the section path plus a page marker

Date: 2026-11-23 · Status: accepted (owner, build step 1) · Amended by ADR 0021 (link to the filing on DART) and ADR 0025 (page only where page breaks are per page), then ADR 0052 (no page)

## Context
The spec says every answer cites its source page. DART's XML has no printed page numbers, only `<PGBRK>` page-break tags from the authoring tool (189 in Samsung's FY2025 report), which may not match DART's viewer or PDF.

## Decision
Cite the section path and a page number counted from `<PGBRK>` tags, e.g. `II. 사업의 내용 › 4. 매출 및 수주상황, p.47`. Every chunk stores both as metadata.

## Alternatives
- Section path only: always accurate, but drops pages from the spec.
- Real PDF pages: exact, but needs a PDF per filing (not offered by the API) and fragile text matching.

## Consequences
- The README and UI label it "page in DART XML" so nobody expects it to match the official PDF.
- The source viewer shows the exact passage, so citations stay verifiable.
