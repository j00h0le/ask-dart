# ADR 0049: A statement figure is cited by the statement table cell that prints it, matched on exact label, value and current-period column

Date: 2026-11-30 · Status: accepted (owner, 2026-11-30, checkpoint 6a-B) · Task 6a.5 · Settles ADR 0035's number citations and ADR 0037 item 9 for statement figures

## Context
- DART's structured financials (`financials`, ADR 0023) carry no location in the filing. ADR 0035 asked for a map from a `get_financials` figure to the statement table chunk that shows it, falling back to the statement section and the filing, marked as DART data and counted apart for A1. ADR 0037 item 9 left the method open: value at the table's unit, period check, then labels, tested only on note tables.
- Statement tables are markdown with one column per period (current first), quarterly income statements have a `3개월 / 누적` sub-row, long tables are split into chunks that repeat the caption and header, and the same number can print in several rows (자산총계 = 자본과부채총계), statements (당기순이익 in the income and cash-flow statements) and columns.
- A wrong citation is worse than a fallback: the reader trusts a link that shows a different number.

## Decision
`backend/agent/figure_map.py`, pure code over the filing's stored chunks:
1. **Tables:** same filing and basis, statement section only (`N. 연결재무제표` / `N. 재무제표`, never the notes); the title, read without spaces, must name the figure's statement. Titles naming none (which keeps out 이익잉여금처분계산서 / 결손금처리계산서) are never read. 자본변동표 figures are not mapped (columns are equity components) and take the fallback.
2. **Label gates the match:** the row label must equal the account name once normalised (spaces, note references, ordinals and parentheses dropped; 분기/반기/연결 net income and 순손익 read as 당기순이익). No near matches: accounts a syllable apart are opposites (유동/비유동, 유입/유출, 유형/무형, 장기/단기).
3. **Value** at the table's own unit (the chunk's, else its caption's), half-up or truncated, sign ignored; per-share figures always in 원.
4. **Period:** only current-period columns (those sharing the first column's period label); in a quarterly income statement, the 3개월 or 누적 column the figure's kind names.
5. **One winner:** a CIS line prefers the 포괄손익계산서 and an IS line the separate 손익계산서; twin rows (one label printed twice) are told apart by the value; two or more cells left → fallback.
6. **Every figure has its own source id (ADR 0042):** its cell, `rcept_no#chunk_index:rNcM`, or for a fallback its `financials` line, `rcept_no#finN:kind`; the chunk's own id (`rcept_no#chunk_index`, as a search hit's; never the database id, ADR 0037 item 5) is kept beside it for the link. The citation carries row label, column label, the number as printed and its unit; a fallback carries why (equity statement, no match, no clear winner), the statement section (`III. 재무에 관한 사항 > 2. 연결재무제표` or `4. 재무제표` when no chunk names it) and the filing, `source = dart_structured_data`. `map_figures` takes figures of several filings and reads each filing's chunks once; a figure is never matched against another filing's chunks.
7. **XBRL notes facts** (task 6a.15) reuse rules 2–6 on note tables, with ADR 0037 item 4's caption period check in place of columns; that task measures it.

Measured before it stands (`uv run python -m evals.figure_map`; results in [evals/results/README.md](../../evals/results/README.md#figure-map-task-65-adr-0049)): hit rate on the development set's expected figures that come from `financials`, the same over every statement figure in the corpus, and four wrong-amount controls (nudged amount, another account's amount, 3개월 ↔ 누적 swapped, previous year's amount), where any map is a wrong citation.

## Alternatives
- **Labels only break ties; a lone large value maps whatever its label (ADR 0037's note-table rule).** Rejected: the reviewer's control, each figure given another account's amount, mapped most of the time to the other account's row.
- **Near-label matching (bigram overlap ≥ 0.8).** Rejected after the controls: it made 유동 and 비유동 rows one account. Exact normalised labels cost nothing measurable in hit rate.
- **Cite the chunk only, no cell.** Rejected: a quarterly income statement's 3개월 and 누적 figures, and twin rows, would get the same citation for different numbers.
- **Also read 요약재무정보.** Not now: it is a summary of the same statements in a coarser unit; the statement is the primary source.
- **Map 자본변동표 figures.** Not now: rows are events and columns equity components, so the period check doesn't apply; `get_financials` serves income, balance and cash-flow lines. Revisit if 6a.6 needs equity lines.

## Consequences
- `get_financials` (6a.6) attaches each figure's citation from `map_figures`; the citation renderer (6a.8) shows section path, row, column and the DART viewer link; A1 counts the fallbacks apart.
- Found for 6a.6, outside this map: `financials` holds one basis per filing, so a 별도 figure of a company that files 연결 has no row (num-008); prior-year quarterly figures exist only as comparison columns (rq-001, fu-004), which the period rule rejects by design; DART rounds some amounts to the thousand while the filing prints the won.
- Limits: the dev set exercises few balance-sheet and no cash-flow figures, so the corpus controls carry most of the evidence; `parse_table` reads only a chunk's first table; a figure printed as 0 can still land on the right label's zero cell in a twin row.

## Doubt review
A fresh-context reviewer tried to disprove the first version (2026-11-30). Acted on, all seven:
- Citations couldn't name a column or a unique row (3개월 and 누적 cited alike; 1,397 repeated labels) → the cell is in the citation.
- No correctness check in the measurement, and the nudge control can't see wrong-row confusions → the rotate, swap and prior controls were added, with distinct-figure counts and the excluded figures broken down.
- Labels only broke ties → labels gate every match; the rotate control then also exposed near-label opposites → exact labels only.
- "First agreeing match" sent CIS lines to the separate 손익계산서 → statement preference and the no-clear-winner fallback.
- The title filter failed open (untitled pieces, spaced titles, the prior year's 이익잉여금처분계산서 in quarterly reports) → fail closed, titles read without spaces, those statements excluded.
- The sample was smaller than reported (English duplicates, repeats; an SCE row chosen as backing for rq-005) → distinct counts, backing prefers non-SCE rows.
- Low: a missing ADR, a weak integration bar counting SCE, an unnumbered fallback path, private imports → this ADR, a > 0.95 bar without SCE, numbered default paths, public helpers.

Checkpoint 6a-B's code review (2026-11-30) then found the source id was the chunk's, shared by figures in one chunk, and that nothing stopped figures being mapped against another filing → per-figure ids and `map_figures` (decision 6); plus a unit test for annual income statements, a dead title exclusion removed and the ordinal pattern narrowed.

The second run's own controls found the twin-row artifact in the swap and prior controls (amounts keyed by account name merged twins); twins are now left out of those controls. Cross-model review: not run, offered to the owner at checkpoint 6a-B.
