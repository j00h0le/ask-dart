-- 주요사항보고서 (major-event reports) in filings and chunks (task 2.9, ADR 0019).
--
-- An event filing has a filing date and an event type (e.g. '자기주식취득결정'), not a
-- fiscal period. So fiscal_year and period become regular-report-only, and event_type
-- event-only; a check keeps each row one kind or the other.
--
-- The one-report-per-period rule (unique corp_code, fiscal_year, period) stays as it is:
-- event rows have a null period, and Postgres treats nulls as distinct in a unique
-- constraint, so any number of events per company fit while regular reports keep the rule.
--
-- Access is unchanged: server only, RLS on, no policies, no grants for anon/authenticated
-- (ADR 0016). New columns inherit the table grants.

alter table public.filings
  drop constraint filings_report_type_check,
  add constraint filings_report_type_check
    check (report_type in ('사업보고서', '반기보고서', '분기보고서', '주요사항보고서')),
  alter column fiscal_year drop not null,
  alter column period drop not null,
  add column event_type text,  -- events only, correction prefixes removed: '자기주식취득결정'
  add constraint filings_period_or_event_check check (
    case when report_type = '주요사항보고서'
      then event_type is not null and fiscal_year is null and period is null
      else event_type is null and fiscal_year is not null and period is not null
    end
  );

comment on column public.filings.event_type is
  '주요사항보고서 only: the event in the report name, e.g. 자기주식취득결정 (ADR 0019).';

-- Chunks copy the filing's metadata so search can filter without a join.
alter table public.chunks
  alter column fiscal_year drop not null,
  alter column period drop not null,
  add column event_type text,
  add constraint chunks_period_or_event_check check (
    (event_type is null) = (fiscal_year is not null and period is not null)
  );
