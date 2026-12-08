-- DART report facts (DS002 정기보고서 주요정보, DS005 주요사항보고서 주요정보), task 6b.10d, ADR 0068, 0072.
--
-- One row per fact: a field code read from one row of DART's answer for a stored filing, or the
-- company headcount code derives (ADR 0072). A fact's natural key (rcept_no, item, derived, row_no, key)
-- is the same on every reload of the same DART answer, so citations can name it; `id` is not stable.
-- `value_num` keeps the digits DART printed (numeric, scale kept: 25.10 stays 25.10) and `printed` the
-- string itself; DART's whole answers stay cached under data/raw/report_facts/.
--
-- Access: server only, the same rules as filings, chunks and financials (ADR 0016).

create table public.report_facts (
  id           bigint generated always as identity primary key,
  -- Only stored filings: re-ingesting or pruning a filing deletes its facts with it.
  rcept_no     text not null references public.filings (rcept_no) on delete cascade,
  -- Copied from the filing so the tool can filter without a join, as financials does.
  corp_code    text not null,
  fiscal_year  integer,                                   -- DS002 only
  period       text check (period in ('Q1', 'H1', 'Q3', 'FY')),
  item         text not null check (item in (
                 'empSttus', 'hyslrSttus', 'alotMatter', 'stockTotqySttus', 'tesstkAcqsDspsSttus',
                 'accnutAdtorNmNdAdtOpinion',
                 'tsstkAqDecsn', 'tsstkAqTrctrCnsDecsn', 'piicDecsn', 'tsstkDpDecsn', 'tsstkAqTrctrCcDecsn',
                 'cmpMgDecsn')),
  row_no       integer not null check (row_no >= 0),      -- the row's place among the filing's own rows
  derived      boolean not null default false,            -- computed by code (the company headcount)
  row_label    text not null check (row_label <> ''),     -- what the row is about, written by code
  key          text not null check (key <> ''),           -- DART's Korean field name
  value_num    numeric,
  value_text   text,
  unit         text check (unit in ('명', '주', '원', '천원', '백만원', '억원', '%', '년')),
  printed      text,                                      -- as DART printed it; null when derived
  base_date    date,                                      -- DS002: DART's stlm_dt
  filing_date  date,                                      -- DS005: the event filing's date
  check (num_nonnulls(value_num, value_text) = 1),
  check ((unit is not null) = (value_num is not null)),   -- a number always has its unit
  check (derived = (printed is null)),
  check (num_nonnulls(base_date, filing_date) = 1),
  -- A DS002 item belongs to a regular report (period and base date), a DS005 item to an event filing.
  check ((fiscal_year is null) = (period is null)),
  check ((period is not null) = (base_date is not null)),
  check ((period is not null) = (item in (
           'empSttus', 'hyslrSttus', 'alotMatter', 'stockTotqySttus', 'tesstkAcqsDspsSttus',
           'accnutAdtorNmNdAdtOpinion'))),
  check (not derived or item = 'empSttus'),
  -- The natural key; rcept_no leads, so it also serves the foreign key.
  unique (rcept_no, item, derived, row_no, key)
);

comment on table public.report_facts is
  'DART DS002/DS005 report facts per stored filing, one row per fact (ADR 0068, 0072).';

-- The tool looks up one company and item, then a period (DS002) or dates (DS005).
create index report_facts_lookup_idx on public.report_facts (corp_code, item, fiscal_year, period);

alter table public.report_facts enable row level security;

revoke all on table public.report_facts from anon, authenticated;
grant select, insert, update, delete on table public.report_facts to service_role;
