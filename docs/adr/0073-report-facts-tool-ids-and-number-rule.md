# ADR 0073: `get_report_facts`: ids from the natural key, events by decision date, and 명, 주, % held in code

Date: 2026-12-04 · Status: accepted (owner, 2026-12-04) · Task 6b.10e · Tier 1 (number checks) · Builds on ADR 0063 (decision 9), 0065, 0068, 0072

## Context
- ADR 0068 chose a `get_report_facts` tool over the `report_facts` table (ADR 0072), cited as DART data, with 명, 주 and % amounts in a claim citing a fact checked in code. Building it raised questions those ADRs left open: the shape of a fact's id, the order and cap of a long answer, which event is "the latest", what period a value is for, and how claim text is read.
- The stored keys are Korean field names; the citation resolver strips spaces and splits on `, ; 、 / ·` before matching an id.

## Decision
1. **Ids:** `rcept_no#<item code><row number>:<DART field>`, the derived headcount `rcept_no#empt:sm`. The field is DART's ASCII name for the stored key (`field_name`); all 27,290 stored facts get distinct ids of at most 52 characters.
2. **Scope (ADR 0065):** a regular-report item takes one of the scope's search periods (null only when the scope lists none: the latest stored report); an event item takes `events` for the scope's event range (null only when the scope lists neither: every event filing). The eval's snapshot narrows both reads.
3. **Order under the 6,000-character cap:** event filings newest decision first (on a tie the later receipt), each filing's decision-date row first; a regular report's derived and total rows (계, 합계, 성별합계, 총계) first. Only whole lines are shown, and only facts shown reach generate and the loop's ledger.
4. **The latest event:** by decision date (its 결정일 or 이사회결의일 fact, else its filing date), so a late correction of an old decision is not "the latest"; every filing on the latest date is marked, and each line names its filing (a correction says so).
5. **Values as figures:** a fact with a unit enters the ledger (`명` a new dimension, people; 원 per share when the row or key says 주당 or 주식가격); `년` and text stay out. A value's period is the one it is for: a dividend's 전기 and 전전기 one and two years back, an opening (기초) value the previous year's end, an event none.
6. **The number rule (ADR 0068):** when a report fact is behind a claim (cited, or an input of a cited calculation; text facts too), a 명, 주 or % amount must match a cited value in code under ADR 0051's tolerance and period and sign checks, never flagged to the model. Counts of people are read only in such claims: Korean number words (12만 3,456명, 1억 5천만 주; a number joins the next only through 천, 백, 십, 억 or 만) and English counts ("9,000 treasury shares", "1.2 million employees"; a year before the noun is not one). Money keeps ADR 0051's rule. Two changes reach every claim:
   - 억원 is shown with two decimals under 10억, so copying a displayed amount stays within the 0.5 % cap.
   - A period end ("6월 30일", "6월 말", "2025-06-30"; months 3, 6, 9, 12 on their last day) names that report period. A unit slip is checked within one kind only (money with per-share money, shares, people).
   - A year right before a report's name ("2025년 사업보고서", "2025 annual report") names the report, not a period: a report gives the year before as its opening value. A part with it ("3분기보고서") still names that quarter.
7. **Citation and eval:** `dart_data` with `dataset="report_facts"`, labelled "DART 데이터: item · row · key"; the answer eval counts these apart from statement data (`citations.report_facts`).

## Alternatives
- **Korean keys in the id:** spaces and commas break the resolver's repair, and the ids get long.
- **Oldest event first (the first build):** the cap then cut the latest decision, and the latest mark landed on a filing the model never saw.
- **Latest by filing date:** marks a correction of a 2024 decision, filed in 2025, as the latest.
- **All amounts flagged to the model, as for money:** ADR 0068 holds these in code; a model reading "1,300명" against "1,234명" is the wrong-pass case.

## Consequences
- A claim mixing a passage-only count or percentage with a fact is dropped, even a statement-figure % a passage gives (ADR 0068's rule as written); the generate prompt tells the model to state those in their own claim. Accepted with the rule as written; narrowing it to claims citing no other % source stays open for the owner.
- Known limits: an event fact has no period, so a wrong year beside it isn't caught; a number may match another cited row of the same kind (the 3-id cap bounds it); unitless counts and approximations past 0.5 % ("12만여 명" for 123,456) aren't read or are dropped; a plain 원 amount in such a claim may match a per-share fact.
- **Doubt review** (three fresh-context cycles; cross-model review offered, skipped by the owner). Cycle 1 (3 blockers, 11 should-fix): taken, the cap cutting the latest event, 억원 shown at one decimal failing the check, text facts not triggering the rule, Korean number words, opening values' period, month-end dates, per-share wording, same-day ties, the loop's calculate, evidence counts, prompt guidance; kept as the limits above. Cycle 2 (1 blocker, 8 should-fix): taken, 천만 and 백만 counts, cross-kind unit slips dropping money, months ending no period, the shareholders' total cut, the description's order, late corrections marked latest, event per-share prices, 1명당 and a year before "employees", opening values' base date. Cycle 3 (2 blockers, 5 should-fix, 6 minor): taken, a number before a count summed into it, English share and headcount forms, the year guard blocking 4-digit counts, a cut filing losing its decision date, filing-versus-decision wording, the trim note, ties, total-row spellings, weeks read as shares, ISO and impossible dates, regex backtracking; S2 (the % rule above) left to the owner. Three cycles reached: no fourth.
