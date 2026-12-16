-- The API's usage: one row per question a visitor asked and per AI call paid for (ADR 0081). Every copy
-- of the API counts here, so the rate per visitor and the day's cost cap hold across copies and restarts.
-- `client` is a keyed hash, never an address. The API deletes rows once no limit reads them (a day).
--
-- Access is server only (ADR 0016): RLS on, no policies, no grants for anon/authenticated.

create table public.api_usage (
  id      bigint generated always as identity primary key,
  at      timestamptz not null,
  client  text,
  usd     double precision,
  check (num_nonnulls(client, usd) = 1)                    -- a question, or a cost
);

comment on table public.api_usage is
  'Questions per visitor (hashed) and AI cost, kept a day, for the API''s limits (ADR 0081).';

create index api_usage_client_at_idx on public.api_usage (client, at desc) where client is not null;
create index api_usage_at_idx on public.api_usage (at);

alter table public.api_usage enable row level security;

revoke all on table public.api_usage from anon, authenticated;
grant select, insert, update, delete on table public.api_usage to service_role;
