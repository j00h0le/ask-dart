-- pgTAP tests for keyword search on chunks (task 3.2, ADR 0027).
-- Run: supabase test db   (local stack; the transaction rolls back at the end)
begin;
create extension if not exists pgtap with schema extensions;
delete from public.filings;
select plan(13);

-- Structure
select has_column('public', 'chunks', 'tokens', 'chunks store their Kiwi morphemes');
select has_column('public', 'chunks', 'token_count', 'chunks store their length in words');
select has_index('public', 'chunks', 'chunks_tsv_idx', 'GIN index for keyword candidates exists');
select col_not_null('public', 'chunks', 'tokens', 'every chunk has tokens');

-- Access: the statistics are server only, like the tables (ADR 0016).
select ok(
  not has_table_privilege('anon', 'public.keyword_terms', 'select')
  and not has_table_privilege('authenticated', 'public.keyword_corpus', 'select'),
  'public roles cannot read the keyword statistics'
);
select ok(
  not has_function_privilege('anon', 'public.refresh_keyword_stats()', 'execute')
  and not has_function_privilege('authenticated', 'public.refresh_keyword_stats()', 'execute'),
  'public roles cannot refresh the keyword statistics'
);

-- Sample data, as the backend writes it.
set local role service_role;
insert into public.filings (rcept_no, corp_code, company, report_name, report_type, fiscal_year, period, filing_date)
values ('20260310002820', '00126380', '삼성전자', '사업보고서 (2025.12)', '사업보고서', 2025, 'FY', '2026-03-10');
insert into public.chunks (rcept_no, chunk_index, corp_code, fiscal_year, period, kind, section_path,
                           page_start, page_end, basis, header, content, tokens, token_count)
values
  ('20260310002820', 0, '00126380', 2025, 'FY', 'text', array['II. 사업의 내용'], 1, 1, 'none', 'h', 'c',
   '삼성전자 매출액 매출액 증가', 4),
  ('20260310002820', 1, '00126380', 2025, 'FY', 'text', array['II. 사업의 내용'], 1, 1, 'none', 'h', 'c',
   '삼성전자 hbm 판매', 3);

select is(
  (select tsv from public.chunks where chunk_index = 0),
  to_tsvector('simple', '삼성전자 매출액 매출액 증가'),
  'tsv is built from tokens'
);
select ok(
  (select tsv @@ to_tsquery('simple', 'hbm') from public.chunks where chunk_index = 1),
  'a chunk is found by one of its words'
);
select throws_ok(
  $$insert into public.chunks (rcept_no, chunk_index, corp_code, fiscal_year, period, kind, section_path,
                               page_start, page_end, basis, header, content, tokens, token_count)
    values ('20260310002820', 2, '00126380', 2025, 'FY', 'text', '{}', 1, 1, 'none', 'h', 'c', 'x', -1)$$,
  '23514', null, 'token_count is never negative'
);

-- Statistics after a refresh (as the ingest command runs it).
reset role;
select public.refresh_keyword_stats();
select is((select n from public.keyword_corpus), 2::bigint, 'corpus counts every chunk');
select is((select avgdl from public.keyword_corpus), 3.5::float8, 'corpus average length in words');
select is((select df from public.keyword_terms where term = '삼성전자'), 2, 'a word in both chunks has df 2');
select is((select df from public.keyword_terms where term = '매출액'), 1, 'repeats in one chunk count once');

select * from finish();
rollback;
