# ADR 0025: Show a page in citations only where the filing's page breaks are per page

Date: 2026-11-24 · Status: accepted (owner); superseded by ADR 0052 (no page anywhere) · Amends ADR 0007 and ADR 0021

## Context
ADR 0007 cites the section path plus a page counted from `<PGBRK>` page breaks. Ingesting the corpus showed the breaks mean different things in different filings (tasks 2.6, 2.8). Some have one per printed page: Samsung, JB금융지주, 한미반도체, 에이피알, 한섬 FY2023 and a few others. Most have a handful: SK하이닉스 FY2025 has 18, KB금융's quarterlies 6. Measured over the 180 regular filings, the characters per page break run smoothly from about 1,700 to 126,000. The clearly per-page filings sit under about 6,000 (about 30 filings), with no clean break above that. In most filings "p.7" points at nothing a reader can find, so a citation field that is wrong most of the time would undercut a system whose promise is "cite everything".

## Decision
- **Citations always carry the section path and the link to the filing on DART** (ADR 0021).
- **A page is shown only for filings whose page breaks are per page.** A per-filing flag is worked out at ingest from characters per page break. The threshold is set in the step 6 citation task by checking sample filings on both sides of it against DART's viewer. The measurement above suggests about 6,000 characters. Storing the flag needs a migration, which the owner approves in that task.
- Chunks keep `page_start`/`page_end` for every filing: the source viewer and the order of passages still use them.
- Where a page is shown, it stays labelled "page in DART XML" (ADR 0007).

## Alternatives
- **Page everywhere** (ADR 0007): consistent, but wrong for most filings.
- **No pages at all:** simplest, but drops a useful pointer in the ~30 filings where pages are real.
- **Real PDF pages:** exact, but DART's API doesn't offer the PDF (ADR 0021).

## Consequences
- Success criterion 1 (SPEC §2) and the generation step cite "section path + DART link, plus page where reliable".
- Step 6 adds the per-filing flag (migration, owner's OK) and its threshold check. The UI (step 7) hides the page when the flag is off.
- The eval's citation check (every cited passage exists in the stored chunks) is unaffected.
