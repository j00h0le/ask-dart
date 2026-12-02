# ADR 0021: Every citation links to the original filing on DART

Date: 2026-11-23 · Status: accepted (owner) · Amends ADR 0007 · Amended by ADR 0025 (page only where reliable), then ADR 0052 (no page)

## Context
ADR 0007 cites the section path plus a page counted from `<PGBRK>` tags ("page in DART XML"). That's consistent inside our system, but a reader can't check "p.31" against anything they can open: DART's viewer and PDF don't show those numbers.

Checked 2026-11-23: `https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260310002820` opens Samsung's FY2025 사업보고서 in DART's viewer (page title "삼성전자/사업보고서/2026.03.10"). The URL needs only the receipt number we already store on every filing and chunk.

## Decision
- Every citation carries a link to the filing on DART: `https://dart.fss.or.kr/dsaf001/main.do?rcpNo=<rcept_no>`, next to the section path and page.
- The link opens the whole filing, not the cited section. Linking to a section inside DART's viewer isn't verified, so it isn't promised.
- The section path and "page in DART XML" stay (ADR 0007); our own source viewer still shows the exact passage.
- Built from `rcept_no` in code (step 6 generation output, step 7 UI); no schema change.

## Alternatives
- **Section path + page only** (ADR 0007): no outside check possible.
- **Link to DART's PDF:** not offered by the API, and its page numbers still wouldn't match ours.

## Consequences
- Anyone can verify a citation against the official filing, which matters for a system whose promise is "cite everything".
- If DART changes the viewer URL, only the one function that builds it changes.
