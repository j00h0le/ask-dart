-- pgTAP tests for the financials table (task 2.7, ADR 0016, 0023).
-- Run: supabase test db   (local stack; the transaction rolls back at the end)
begin;
create extension if not exists pgtap with schema extensions;
-- Start from empty tables, whatever the local stack holds (rolled back with the rest).
delete from public.filings;
select plan(13);

-- Structure
select has_table('public', 'financials', 'financials table exists');
select has_index(
  'public', 'financials', 'financials_company_year_period_idx', 'company/year/period lookup index exists'
);

-- Access: server only.
select ok((select relrowsecurity from pg_class where oid = 'public.financials'::regclass), 'RLS on for financials');
select ok(
  not has_table_privilege('anon', 'public.financials', 'select')
  and not has_table_privilege('authenticated', 'public.financials', 'select')
  and not has_table_privilege('authenticated', 'public.financials', 'insert'),
  'public roles have no grants'
);

-- Sample data, as the backend writes it.
set local role service_role;
insert into public.filings (rcept_no, corp_code, company, report_name, report_type, fiscal_year, period, filing_date)
values ('20260814003699', '00126380', '삼성전자', '반기보고서 (2026.06)', '반기보고서', 2026, 'H1', '2026-08-14');
insert into public.financials (rcept_no, line_no, corp_code, fiscal_year, period, basis, statement, account_id,
                               account_name, three_month_amount, ytd_amount, balance, currency)
values
  ('20260814003699', 0, '00126380', 2026, 'H1', '연결', 'BS', 'ifrs-full_Assets', '자산총계',
   null, null, 759480516000000, 'KRW'),
  ('20260814003699', 1, '00126380', 2026, 'H1', '연결', 'IS', 'ifrs-full_Revenue', '매출액',
   171499470000000, 305372914000000, null, 'KRW');
select is(
  (select ytd_amount from public.financials where account_name = '매출액'),
  305372914000000::bigint,
  'service_role can write and read financials'
);
reset role;

-- The public roles are refused, even with data present.
set local role anon;
select throws_ok('select * from public.financials', '42501', null, 'anon cannot read financials');
reset role;
set local role authenticated;
select throws_ok('select * from public.financials', '42501', null, 'authenticated cannot read financials');
reset role;

-- Each amount column holds only what its name says.
select throws_ok(
  $$insert into public.financials (rcept_no, line_no, corp_code, fiscal_year, period, basis, statement,
                                   account_name, balance, currency)
    values ('20260814003699', 2, '00126380', 2026, 'H1', '연결', 'IS', '매출액', 1, 'KRW')$$,
  '23514', null, 'balance is for the balance sheet only'
);
select throws_ok(
  $$insert into public.financials (rcept_no, line_no, corp_code, fiscal_year, period, basis, statement,
                                   account_name, ytd_amount, currency)
    values ('20260814003699', 3, '00126380', 2026, 'H1', '연결', 'BS', '자산총계', 1, 'KRW')$$,
  '23514', null, 'balance sheet lines have no flow amounts'
);
select throws_ok(
  $$insert into public.financials (rcept_no, line_no, corp_code, fiscal_year, period, basis, statement,
                                   account_name, three_month_amount, currency)
    values ('20260814003699', 4, '00126380', 2026, 'H1', '연결', 'CF', '영업활동현금흐름', 1, 'KRW')$$,
  '23514', null, 'three-month amounts are for income statements only'
);
select throws_ok(
  $$insert into public.financials (rcept_no, line_no, corp_code, fiscal_year, period, basis, statement,
                                   account_name, currency)
    values ('20260814003699', 1, '00126380', 2026, 'H1', '연결', 'IS', '매출액', 'KRW')$$,
  '23505', null, 'line number is unique within a filing'
);
select throws_ok(
  $$insert into public.financials (rcept_no, line_no, corp_code, fiscal_year, period, basis, statement,
                                   account_name, currency)
    values ('20260814003699', 5, '00126380', 2026, 'H1', 'none', 'IS', '매출액', 'KRW')$$,
  '23514', null, 'basis is 연결 or 별도'
);

-- Deleting the filing (a re-ingest) removes its financials.
delete from public.filings where rcept_no = '20260814003699';
select is((select count(*)::int from public.financials), 0, 'financials go with their filing');

select * from finish();
rollback;
