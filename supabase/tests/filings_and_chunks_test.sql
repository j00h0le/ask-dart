-- pgTAP tests for the filings and chunks tables (task 2.5, ADR 0016).
-- Run: supabase test db   (local stack; the transaction rolls back at the end)
begin;
create extension if not exists pgtap with schema extensions;
-- Start from empty tables, whatever the local stack holds (rolled back with the rest).
delete from public.filings;
-- The keyword-search columns (task 3.2) are required on real rows and tested in
-- keyword_search_test.sql; here they default to empty so these inserts stay about their own columns.
alter table public.chunks alter column tokens set default '', alter column token_count set default 0;
select plan(31);

-- Structure
select has_table('public', 'filings', 'filings table exists');
select has_table('public', 'chunks', 'chunks table exists');
select has_index('public', 'chunks', 'chunks_company_year_period_idx', 'company/year/period filter index exists');

-- Access: server only. RLS on, and the public roles can't reach the tables at all.
select ok((select relrowsecurity from pg_class where oid = 'public.filings'::regclass), 'RLS on for filings');
select ok((select relrowsecurity from pg_class where oid = 'public.chunks'::regclass), 'RLS on for chunks');
select ok(
  not has_table_privilege('anon', 'public.chunks', 'select')
  and not has_table_privilege('anon', 'public.filings', 'select')
  and not has_table_privilege('anon', 'public.chunks', 'insert'),
  'anon has no grants'
);
select ok(
  not has_table_privilege('authenticated', 'public.chunks', 'select')
  and not has_table_privilege('authenticated', 'public.filings', 'delete'),
  'authenticated has no grants'
);

-- Sample data, inserted as the backend would (service_role).
set local role service_role;
insert into public.filings (rcept_no, corp_code, company, report_name, report_type, fiscal_year, period, filing_date)
values ('20260310002820', '00126380', '삼성전자', '사업보고서 (2025.12)', '사업보고서', 2025, 'FY', '2026-03-10');
insert into public.chunks (rcept_no, chunk_index, corp_code, fiscal_year, period, kind, section_path,
                           page_start, page_end, basis, unit, header, content)
values
  ('20260310002820', 0, '00126380', 2025, 'FY', 'table', array['II. 사업의 내용', '4. 매출 및 수주상황'],
   31, 31, 'none', '억원', '[삼성전자 · FY2025 사업보고서 · II. 사업의 내용 › 4. 매출 및 수주상황]',
   '(단위 : 억원)' || chr(10) || chr(10) || '| 합계 | 3,336,059 |'),
  ('20260310002820', 1, '00126380', 2025, 'FY', 'text', array['III. 재무에 관한 사항', '2. 연결재무제표'],
   40, 41, '연결', null, '[삼성전자 · FY2025 사업보고서 · III. 재무에 관한 사항 › 2. 연결재무제표]', '본문');
select is((select count(*)::int from public.chunks), 2, 'service_role can write and read chunks');
select is(
  (select unit from public.chunks where section_path[2] = '4. 매출 및 수주상황'),
  '억원',
  'section path and unit are stored'
);
reset role;

-- The public roles are refused, even with data present.
set local role anon;
select throws_ok('select * from public.chunks', '42501', null, 'anon cannot read chunks');
select throws_ok('select * from public.filings', '42501', null, 'anon cannot read filings');
reset role;
set local role authenticated;
select throws_ok('select * from public.chunks', '42501', null, 'authenticated cannot read chunks');
reset role;

-- Constraints keep bad metadata out.
select throws_ok(
  $$insert into public.filings values ('x1', '00126380', '삼성전자', 'x', '사업보고서', 2025, 'Q2', '2026-03-10')$$,
  '23514', null, 'period must be Q1, H1, Q3 or FY'
);
select throws_ok(
  $$insert into public.filings values ('x2', '00126380', '삼성전자', 'x', '감사보고서', 2025, 'FY', '2026-03-10')$$,
  '23514', null, 'report type must be a regular report or 주요사항보고서'
);
select throws_ok(
  $$insert into public.filings values ('x3', '00126380', '삼성전자', 'x', '사업보고서', 2025, 'FY', '2026-03-11')$$,
  '23505', null, 'one report per company and period'
);
select throws_ok(
  $$insert into public.chunks (rcept_no, chunk_index, corp_code, fiscal_year, period, kind, section_path,
                               page_start, page_end, basis, header, content)
    values ('20260310002820', 0, '00126380', 2025, 'FY', 'text', '{}', 1, 1, 'none', 'h', 'c')$$,
  '23505', null, 'chunk index is unique within a filing'
);
select throws_ok(
  $$insert into public.chunks (rcept_no, chunk_index, corp_code, fiscal_year, period, kind, section_path,
                               page_start, page_end, basis, header, content)
    values ('20260310002820', 9, '00126380', 2025, 'FY', 'text', '{}', 5, 4, 'none', 'h', 'c')$$,
  '23514', null, 'page_end cannot come before page_start'
);
select throws_ok(
  $$insert into public.chunks (rcept_no, chunk_index, corp_code, fiscal_year, period, kind, section_path,
                               page_start, page_end, basis, header, content)
    values ('20260310002820', 9, '00126380', 2025, 'FY', 'text', '{}', 1, 1, 'consolidated', 'h', 'c')$$,
  '23514', null, 'basis must be 연결, 별도 or none'
);
select throws_ok(
  $$insert into public.chunks (rcept_no, chunk_index, corp_code, fiscal_year, period, kind, section_path,
                               page_start, page_end, basis, header, content)
    values ('no-such-filing', 0, '00126380', 2025, 'FY', 'text', '{}', 1, 1, 'none', 'h', 'c')$$,
  '23503', null, 'a chunk needs its filing'
);

-- Event filings (task 2.9, ADR 0019): an event type and a filing date, no fiscal period.
set local role service_role;
insert into public.filings (rcept_no, corp_code, company, report_name, report_type, filing_date, event_type)
values
  ('20260821000616', '00126380', '삼성전자', '주요사항보고서(자기주식취득결정)', '주요사항보고서', '2026-08-21', '자기주식취득결정'),
  ('20260822000001', '00126380', '삼성전자', '주요사항보고서(자기주식취득결정)', '주요사항보고서', '2026-08-22', '자기주식취득결정');
select is(
  (select count(*)::int from public.filings where report_type = '주요사항보고서'),
  2,
  'several events per company fit beside the one-report-per-period rule'
);
insert into public.chunks (rcept_no, chunk_index, corp_code, kind, section_path, page_start, page_end,
                           basis, header, content, event_type)
values ('20260821000616', 0, '00126380', 'text', array['1. 취득예정주식'], 1, 1, 'none',
        '[삼성전자 · 2026-08-21 주요사항보고서(자기주식취득결정) · 1. 취득예정주식]', '보통주 1,000주', '자기주식취득결정');
select is(
  (select event_type from public.chunks where rcept_no = '20260821000616'),
  '자기주식취득결정',
  'event chunks store their event type'
);
reset role;
set local role anon;
select throws_ok(
  $$select * from public.filings where report_type = '주요사항보고서'$$, '42501', null, 'anon cannot read event filings'
);
reset role;
select throws_ok(
  $$insert into public.filings (rcept_no, corp_code, company, report_name, report_type, filing_date)
    values ('x4', '00126380', '삼성전자', 'x', '주요사항보고서', '2026-08-21')$$,
  '23514', null, 'an event filing needs its event type'
);
select throws_ok(
  $$insert into public.filings (rcept_no, corp_code, company, report_name, report_type, fiscal_year, period, filing_date, event_type)
    values ('x5', '00126380', '삼성전자', 'x', '주요사항보고서', 2026, 'FY', '2026-08-21', '감자결정')$$,
  '23514', null, 'an event filing has no fiscal period'
);
select throws_ok(
  $$insert into public.filings (rcept_no, corp_code, company, report_name, report_type, fiscal_year, period, filing_date, event_type)
    values ('x6', '00126380', '삼성전자', 'x', '사업보고서', 2024, 'FY', '2025-03-10', '감자결정')$$,
  '23514', null, 'a regular report has no event type'
);
select throws_ok(
  $$insert into public.chunks (rcept_no, chunk_index, corp_code, kind, section_path, page_start, page_end, basis, header, content)
    values ('20260821000616', 1, '00126380', 'text', '{}', 1, 1, 'none', 'h', 'c')$$,
  '23514', null, 'a chunk has either a fiscal period or an event type'
);

-- Table and row of a split table (task 3.0): stored on tables, refused on text.
select has_column('public', 'chunks', 'table_no', 'chunks record their table');
select has_column('public', 'chunks', 'row_no', 'chunks record the row they split');
select throws_ok(
  $$insert into public.chunks (rcept_no, chunk_index, corp_code, fiscal_year, period, kind, section_path,
                               page_start, page_end, basis, header, content, table_no)
    values ('20260310002820', 9, '00126380', 2025, 'FY', 'text', '{}', 1, 1, 'none', 'h', 'c', 0)$$,
  '23514', null, 'a text chunk has no table number'
);
select throws_ok(
  $$insert into public.chunks (rcept_no, chunk_index, corp_code, fiscal_year, period, kind, section_path,
                               page_start, page_end, basis, header, content, row_no)
    values ('20260310002820', 9, '00126380', 2025, 'FY', 'table', '{}', 1, 1, 'none', 'h', 'c', 0)$$,
  '23514', null, 'a row number needs a table number'
);

-- Re-ingesting a filing deletes it, and its chunks go with it.
delete from public.filings where rcept_no = '20260310002820';
select is(
  (select count(*)::int from public.chunks where rcept_no = '20260310002820'), 0, 'deleting a filing deletes its chunks'
);

select * from finish();
rollback;
