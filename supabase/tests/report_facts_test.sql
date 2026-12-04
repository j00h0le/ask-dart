-- pgTAP tests for the report_facts table (task 6b.10d, ADR 0016, 0068, 0072).
-- Run: supabase test db   (local stack; the transaction rolls back at the end)
begin;
create extension if not exists pgtap with schema extensions;
delete from public.filings;
select plan(22);

-- Structure
select has_table('public', 'report_facts', 'report_facts table exists');
select has_index('public', 'report_facts', 'report_facts_lookup_idx', 'company/item/period lookup index exists');

-- Access: server only.
select ok((select relrowsecurity from pg_class where oid = 'public.report_facts'::regclass), 'RLS on');
select is(
  (select count(*)::int from pg_policies where schemaname = 'public' and tablename = 'report_facts'), 0,
  'no policies'
);
select ok(
  not has_table_privilege('anon', 'public.report_facts', 'select')
  and not has_table_privilege('authenticated', 'public.report_facts', 'select')
  and not has_table_privilege('authenticated', 'public.report_facts', 'insert')
  and not has_table_privilege('authenticated', 'public.report_facts', 'update')
  and not has_table_privilege('authenticated', 'public.report_facts', 'delete'),
  'public roles have no grants'
);

set local role service_role;
insert into public.filings (rcept_no, corp_code, company, report_name, report_type, fiscal_year, period, filing_date)
values ('20260310000001', '00126380', '삼성전자', '사업보고서 (2025.12)', '사업보고서', 2025, 'FY', '2026-03-10');
insert into public.filings (rcept_no, corp_code, company, report_name, report_type, event_type, filing_date)
values ('20260105000001', '00126380', '삼성전자', '주요사항보고서(자기주식취득결정)', '주요사항보고서',
        '자기주식취득결정', '2026-01-05');
insert into public.report_facts (rcept_no, corp_code, fiscal_year, period, item, row_no, row_label, key,
                                 value_num, unit, printed, base_date)
values ('20260310000001', '00126380', 2025, 'FY', 'hyslrSttus', 0, '삼성생명 (최대주주) · 보통주', '기말 지분율',
        25.10, '%', '25.10', '2025-12-31');
insert into public.report_facts (rcept_no, corp_code, fiscal_year, period, item, row_no, derived, row_label, key,
                                 value_num, unit, base_date)
values ('20260310000001', '00126380', 2025, 'FY', 'empSttus', 0, true, '회사 전체', '합계', 1000, '명',
        '2025-12-31');
insert into public.report_facts (rcept_no, corp_code, item, row_no, row_label, key, value_text, printed,
                                 filing_date)
values ('20260105000001', '00126380', 'tsstkAqDecsn', 0, '자기주식 취득 결정', '취득목적', '주주가치 제고',
        '주주가치 제고', '2026-01-05');
select is((select count(*)::int from public.report_facts), 3, 'service_role can write and read report facts');
select is(
  (select value_num::text from public.report_facts where key = '기말 지분율'), '25.10',
  'a number keeps the digits DART printed'
);
reset role;

set local role anon;
select throws_ok('select * from public.report_facts', '42501', null, 'anon cannot read');
select throws_ok(
  $$insert into public.report_facts (rcept_no, corp_code, item, row_no, row_label, key, value_text, printed,
      filing_date) values ('20260105000001', '00126380', 'piicDecsn', 9, 'x', 'k', 'v', 'v', '2026-01-05')$$,
  '42501', null, 'anon cannot write'
);
reset role;
set local role authenticated;
select throws_ok('select * from public.report_facts', '42501', null, 'authenticated cannot read');
reset role;

-- Shape rules
select throws_ok(
  $$insert into public.report_facts (rcept_no, corp_code, fiscal_year, period, item, row_no, row_label, key,
      value_num, unit, printed, base_date)
    values ('20260310000001', '00126380', 2025, 'FY', 'majorstock', 1, 'x', 'k', 1, '주', '1', '2025-12-31')$$,
  '23514', null, 'only the listed items'
);
select throws_ok(
  $$insert into public.report_facts (rcept_no, corp_code, fiscal_year, period, item, row_no, row_label, key,
      value_num, printed, base_date)
    values ('20260310000001', '00126380', 2025, 'FY', 'hyslrSttus', 1, 'x', 'k', 1, '1', '2025-12-31')$$,
  '23514', null, 'a number carries its unit'
);
select throws_ok(
  $$insert into public.report_facts (rcept_no, corp_code, fiscal_year, period, item, row_no, row_label, key,
      value_num, unit, printed, base_date)
    values ('20260310000001', '00126380', 2025, 'FY', 'hyslrSttus', 1, 'x', 'k', 1, '달러', '1', '2025-12-31')$$,
  '23514', null, 'only the listed units'
);
select throws_ok(
  $$insert into public.report_facts (rcept_no, corp_code, fiscal_year, period, item, row_no, row_label, key,
      value_num, value_text, unit, printed, base_date)
    values ('20260310000001', '00126380', 2025, 'FY', 'hyslrSttus', 1, 'x', 'k', 1, 'a', '주', '1', '2025-12-31')$$,
  '23514', null, 'a value is a number or text, not both'
);
select throws_ok(
  $$insert into public.report_facts (rcept_no, corp_code, item, row_no, row_label, key, value_num, unit,
      printed, filing_date)
    values ('20260310000001', '00126380', 'hyslrSttus', 1, 'x', 'k', 1, '주', '1', '2026-03-10')$$,
  '23514', null, 'a DS002 item carries a period and a base date'
);
select throws_ok(
  $$insert into public.report_facts (rcept_no, corp_code, fiscal_year, period, item, row_no, row_label, key,
      value_num, unit, printed, base_date)
    values ('20260105000001', '00126380', 2025, 'FY', 'tsstkAqDecsn', 1, 'x', 'k', 1, '주', '1', '2025-12-31')$$,
  '23514', null, 'a DS005 item carries a filing date and no period'
);
select throws_ok(
  $$insert into public.report_facts (rcept_no, corp_code, fiscal_year, period, item, row_no, row_label, key,
      value_num, unit, base_date)
    values ('20260310000001', '00126380', 2025, 'FY', 'hyslrSttus', 1, 'x', 'k', 1, '주', '2025-12-31')$$,
  '23514', null, 'a fact read from DART keeps what DART printed'
);
select throws_ok(
  $$insert into public.report_facts (rcept_no, corp_code, fiscal_year, period, item, row_no, derived, row_label,
      key, value_num, unit, printed, base_date)
    values ('20260310000001', '00126380', 2025, 'FY', 'empSttus', 1, true, 'x', 'k', 1, '명', '1', '2025-12-31')$$,
  '23514', null, 'a derived fact has nothing printed'
);
select throws_ok(
  $$insert into public.report_facts (rcept_no, corp_code, fiscal_year, period, item, row_no, derived, row_label,
      key, value_num, unit, base_date)
    values ('20260310000001', '00126380', 2025, 'FY', 'hyslrSttus', 1, true, 'x', 'k', 1, '주', '2025-12-31')$$,
  '23514', null, 'only the headcount is derived'
);
select throws_ok(
  $$insert into public.report_facts (rcept_no, corp_code, fiscal_year, period, item, row_no, row_label, key,
      value_num, unit, printed, base_date)
    values ('20260310000001', '00126380', 2025, 'FY', 'hyslrSttus', 0, 'x', '기말 지분율', 1, '%', '1',
            '2025-12-31')$$,
  '23505', null, 'one fact per filing, item, row and key'
);
select throws_ok(
  $$insert into public.report_facts (rcept_no, corp_code, fiscal_year, period, item, row_no, row_label, key,
      value_num, unit, printed, base_date)
    values ('20990101000001', '00126380', 2025, 'FY', 'hyslrSttus', 0, 'x', 'k', 1, '%', '1', '2025-12-31')$$,
  '23503', null, 'only stored filings'
);

-- Deleting a filing deletes its facts.
delete from public.filings where rcept_no = '20260310000001';
select is((select count(*)::int from public.report_facts), 1, 'a filing''s facts go with it');

select * from finish();
rollback;
