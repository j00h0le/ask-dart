# ADR 0019: Add 주요사항보고서 (major-event reports) to the corpus

Date: 2026-11-23 · Status: accepted (owner) · Amends ADR 0005 (rule 4) and ADR 0013 (out-of-scope list)

## Context
ADR 0013 kept the corpus to regular reports (type A) and left the other disclosure types (B–J) out of scope. A project review found that this makes almost every question answerable from one report, so the agent's planning and multi-step research have little to prove. Much of DART's value is in event disclosures: buybacks, mergers, splits, capital raises. Questions that join an event to the regular reports ("why did Kakao reduce capital, and how did its equity change?") genuinely need several documents.

Checked on 2026-11-23:
- DART's `list.json` guide: `pblntf_ty=B` is 주요사항보고; its detail type `B001` is 주요사항보고서. `B002` and `B003` are forms from before the 자본시장법 (2009) and don't apply to this window.
- A live `list.json` call (`pblntf_ty=B`, `last_reprt_at=Y`, 2023-01-01 to 2026-11-23): Samsung 20 filings, Kakao 30, KB금융 22. Each filing is one event, named `주요사항보고서(<event>)`, e.g. `주요사항보고서(자기주식취득결정)`, sometimes with a `[기재정정]` or `[첨부정정]` prefix. Buyback and disposal decisions are the most common; mergers, splits, capital reductions and bond issues also appear.
- One downloaded event filing (Samsung, rcept_no 20260821000616): one XML file in the ZIP, ~35 KB, the same dart4 format, and our parser reads it unchanged (two sections, 7 tables, 28 blocks).

## Decision
- **Corpus:** every final 주요사항보고서 (`pblntf_ty=B`, filtered by the name "주요사항보고서" in our code, as ADR 0005 rule 4 does for regular reports) filed from 1 January of the oldest fiscal year in the corpus (today 2023-01-01) to the corpus "as of" date. All event kinds, for all 30 companies (ADR 0018). Estimated 600–900 filings, each short.
- **Rolling rule:** the window start moves with the annual reports: when FY2023 drops out, events filed in 2023 drop out.
- **Metadata:** an event has a **filing date and an event type** (the name in parentheses, correction prefixes removed), not a fiscal period. Regular reports keep `fiscal_year` and `period`; events have neither. Statement basis is "none".
- **Header** for event chunks: `[삼성전자 · 2026-08-21 주요사항보고서(자기주식취득결정) · <section path>]`.
- **Schema:** `filings` and `chunks` need a migration: the new report type, an event-type column, period columns only for regular reports, and the one-report-per-period rule limited to regular reports. The exact migration is shown to the owner and approved in task 2.9 (ADR 0016's rules stay: server-only, tested with pgTAP).
- **Agent (step 6):** `list_filings` returns events with their dates and types; query understanding handles date ranges and event questions ("최근 자사주 매입 결정"); the test set gets an event / cross-document type (ADR 0020).

## Alternatives
- **Regular reports only** (ADR 0013): least work, but leaves the agent little to prove.
- **DART's structured event API** ("주요사항보고서 주요정보", per event kind): clean fields, but one endpoint per event kind and no passage to cite. Can be added later as a tool if the eval shows the numbers in event filings are hard to read from text.
- **Also shareholding filings (type D):** covers ownership changes, but very many small filings per company (insiders report every trade). Not now.
- **A subset of event kinds:** less to ingest, but filings are short and the filter would need maintaining. All kinds are taken.

## Consequences
- About 1,000 more DART calls once (list pages + downloads), cached in `data/raw/`.
- `Filing`, `parse_filing`, corpus selection, the chunker header and the schema all change in task 2.9, after task 2.8 adds the 20 companies.
- The UI's covered-filings list (SPEC §11) shows events by date next to the periods.
- The audit-report attachments stay out of scope (ADR 0005).

## Notes from task 2.9 (2026-11-24)
- **Real count:** 306 final 주요사항보고서 for the 30 companies (2023-01-01 to 2026-11-24), not 600–900. Three companies have none.
- **Event type** = DART's name in parentheses (24 kinds). Only correction prefixes are removed (`[기재정정]`, `[첨부정정]`, `[첨부추가]`). `[연장결정]` (a buyback trust extended) is a decision of its own, so it stays in the report name and the header.
- **Schema** (migration `20261124053228_event_filings.sql`, approved by the owner): `event_type` on `filings` and `chunks`; `fiscal_year`/`period` nullable, with a check that each row has a period or an event type, never both. The unique period rule is unchanged: Postgres treats nulls as distinct, so events never collide with it. `filing_date` stays on `filings` only, and event search joins to it.
- **No document:** every `[첨부정정]` final version answers 014. The fallback takes the newest earlier version with the same event type, filed within the year before, that DART marks `정` (a later correction exists). The mark keeps out another event of the same type that was never corrected.

## Notes from checkpoint 2 (2026-11-25)
- **Rolling rule implemented** for events too: they are part of each company's corpus list, so events filed before the window start are deleted at the next clean ingest (ADR 0013's notes).
