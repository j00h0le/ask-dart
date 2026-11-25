-- DART structured financials, one row per statement line of a filing (task 2.7, ADR 0023).
--
-- Source: fnlttSinglAcntAll (full financial statements), consolidated with separate as fallback.
-- DART's own amount field changes meaning by statement and period, so ingestion translates it
-- into three columns that each mean one thing:
--   three_month_amount  income statements (IS, CIS) in Q1/H1/Q3 reports: the quarter alone
--   ytd_amount          flows from the start of the fiscal year: IS, CIS, CF, SCE
--                       (in an annual report, the full year)
--   balance             balance sheet (BS) at the end of the period
-- Amounts are in won (currency KRW), as DART gives them.
--
-- Access: server only, the same rules as filings and chunks (ADR 0016).

create table public.financials (
  id                 bigint generated always as identity primary key,
  -- Re-ingesting a filing deletes it, and its financials go with it.
  rcept_no           text not null references public.filings (rcept_no) on delete cascade,
  line_no            integer not null check (line_no >= 0),  -- order in DART's response
  -- Copied from the filing so the numbers tool can filter without a join.
  corp_code          text not null,
  fiscal_year        integer not null,
  period             text not null check (period in ('Q1', 'H1', 'Q3', 'FY')),
  basis              text not null check (basis in ('연결', '별도')),
  statement          text not null check (statement in ('BS', 'IS', 'CIS', 'CF', 'SCE')),
  account_id         text,                                    -- XBRL id; null when DART has none
  account_name       text not null,                           -- e.g. '매출액'
  account_detail     text,                                    -- equity column, SCE only
  three_month_amount bigint,
  ytd_amount         bigint,
  balance            bigint,
  currency           text not null,
  -- Each column holds only what its name says.
  check (balance is null or statement = 'BS'),
  check (statement <> 'BS' or (three_month_amount is null and ytd_amount is null)),
  check (three_month_amount is null or (statement in ('IS', 'CIS') and period <> 'FY')),
  -- Also serves as the index for the foreign key (rcept_no leads).
  unique (rcept_no, line_no)
);

comment on table public.financials is
  'DART structured financial statement lines per filing; amount columns explained in ADR 0023.';

-- The numbers tool looks up one company and period, then picks accounts.
create index financials_company_year_period_idx on public.financials (corp_code, fiscal_year, period);

alter table public.financials enable row level security;

revoke all on table public.financials from anon, authenticated;
grant select, insert, update, delete on table public.financials to service_role;
