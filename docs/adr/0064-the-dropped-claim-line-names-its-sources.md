# ADR 0064: The dropped-claim line names the companies and periods it was about

Date: 2026-12-03 · Status: accepted (owner, 2026-12-03) · Task 6b.3a · Amends ADR 0051 (the line verify adds when it drops a claim)

## Context
- When verify drops a claim, the answer says only "일부 내용은 공시로 확인되지 않아 답변에서 제외했습니다". The reader can't tell which part that was. In cmp-009 every claim was dropped, and nothing said the answer had tried the three companies' 2024 revenue.
- The dropped claim must not be shown.
- The doubt reviews (2026-12-03) ruled out two ways of naming it:
  - **A topic written by the verify model:** it can restate the unsupported claim without a number, and it would publish model text.
  - **The claim's cited sources:** the most common unsupported claim cites the wrong source, so the line would name the wrong company or filing.

## Decision
1. **Code reads what the dropped claim was about from its text.** It takes:
   - the corpus company names the claim mentions, matched through the resolver's alias list (`backend/agent/aliases.json`);
   - the periods it names, read by the number check's period reader.

   Only those code-chosen tokens are shown, written in house form ("2024년", "2026년 3분기"). The claim's own wording never is.
2. **The line:**
   - Korean: "{companies} {periods} 관련 일부 내용은 확인되지 않아 제외했습니다";
   - English: "Some content on {companies} {periods} could not be confirmed and was left out".

   Companies are joined with "·", at most 3, then "외" (English: "and others"). With no claim left (a refusal), "일부" and "Some" are dropped.
3. **One line per distinct company and period set,** at most 3. Any further drops, and claims whose text names no corpus company, get the generic line instead.
4. **Only verify's claim drops get a named line.** Generate's drops keep the generic line.
5. **The not-covered line still shows.** `_not_covered` matches its own line exactly, not a line that starts with a company name. A company whose claims were all dropped still gets "{name}: 공시에서 확인된 답을 찾지 못했습니다".
6. **The outcome rules don't change:** any dropped claim still makes the answer partial (ADR 0056).

## Alternatives considered
- **A topic from the verify model,** or **the cited sources.** Rejected for the reasons in Context.
- **Show the dropped claim's text.** Rejected: it would publish what verify found unsupported.

## Consequences
- The line says which company and period the gap concerns, not what was claimed. The full claim stays in the drop log (6b.3).
- Missing lines feed the gap-statement and judge scores, so the paired run against 6b.3 reports the line's effect on them separately.
- Tests in `tests/test_verify.py` cover:
  - a dropped claim naming two companies and a year;
  - a wrong citation, where the line names the company in the text, not the cited one;
  - equal sets merging into one line;
  - more than 3 sets;
  - a claim naming no company;
  - a refusal;
  - the not-covered line staying.
