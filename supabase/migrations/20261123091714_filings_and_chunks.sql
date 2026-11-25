-- Filings and their chunks (task 2.5, ADR 0016).
--
-- Access: server only. Only the backend (service_role key, or a direct
-- connection as postgres) reads and writes these tables. The browser talks to
-- FastAPI, never to Supabase, so the public roles get no grants and RLS has no
-- policies: nothing here is reachable through the public Data API.
--
-- Search columns (embeddings, keyword index) come in later migrations, once
-- the embedding model (step 4) and Korean keyword search (task 3.1) are chosen.

create table public.filings (
  rcept_no    text primary key,                  -- DART receipt number
  corp_code   text not null,
  company     text not null,
  report_name text not null,                     -- as DART names it, e.g. "사업보고서 (2025.12)"
  report_type text not null check (report_type in ('사업보고서', '반기보고서', '분기보고서')),
  fiscal_year integer not null,
  period      text not null check (period in ('Q1', 'H1', 'Q3', 'FY')),
  filing_date date not null,
  ingested_at timestamptz not null default now(),
  -- One report per company and period: a corrected report replaces the original.
  unique (corp_code, fiscal_year, period)
);

comment on table public.filings is 'One row per ingested DART report (ADR 0016).';

create table public.chunks (
  id           bigint generated always as identity primary key,
  -- Re-ingesting a filing deletes it, and its chunks go with it.
  rcept_no     text not null references public.filings (rcept_no) on delete cascade,
  chunk_index  integer not null check (chunk_index >= 0),
  -- Copied from the filing so search can filter without a join.
  corp_code    text not null,
  fiscal_year  integer not null,
  period       text not null check (period in ('Q1', 'H1', 'Q3', 'FY')),
  kind         text not null check (kind in ('text', 'table')),
  section_path text[] not null,
  page_start   integer not null check (page_start >= 1),
  page_end     integer not null,
  basis        text not null check (basis in ('연결', '별도', 'none')),
  unit         text,                              -- tables only, e.g. '백만원'
  header       text not null,                     -- [회사 · 보고서 · 섹션], searched with the content
  content      text not null,                     -- the raw passage, shown in citations
  check (page_end >= page_start),
  -- Also serves as the index for the foreign key (rcept_no leads).
  unique (rcept_no, chunk_index)
);

comment on table public.chunks is 'Search passages from a filing, with metadata for filters and citations (ADR 0016).';

-- The metadata filter that runs before every search: company, then year and period.
create index chunks_company_year_period_idx on public.chunks (corp_code, fiscal_year, period);

-- Access control: RLS on with no policies, and no grants for the public roles.
alter table public.filings enable row level security;
alter table public.chunks enable row level security;

revoke all on table public.filings, public.chunks from anon, authenticated;
grant select, insert, update, delete on table public.filings, public.chunks to service_role;
