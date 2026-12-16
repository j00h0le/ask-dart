-- pgTAP tests for the api_usage table (ADR 0016, 0081).
-- Run: supabase test db   (local stack; the transaction rolls back at the end)
begin;
create extension if not exists pgtap with schema extensions;
select plan(5);

select has_table('public', 'api_usage', 'api_usage table exists');

-- Access: server only.
select ok((select relrowsecurity from pg_class where oid = 'public.api_usage'::regclass), 'RLS on');
select is(
  (select count(*)::int from pg_policies where schemaname = 'public' and tablename = 'api_usage'), 0,
  'no policies'
);
select ok(
  not has_table_privilege('anon', 'public.api_usage', 'select, insert, update, delete')
  and not has_table_privilege('authenticated', 'public.api_usage', 'select, insert, update, delete'),
  'public roles have no grants'
);

select throws_ok(
  $$insert into public.api_usage (at, client, usd) values (now(), 'x', 1)$$, '23514', null,
  'a row is a question or a cost, never both'
);

select * from finish();
rollback;
