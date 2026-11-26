-- pgTAP tests for embedding_models and chunk_embeddings (task 4.3, ADR 0016, 0028, 0036).
-- Run: supabase test db   (local stack; the transaction rolls back at the end)
begin;
create extension if not exists pgtap with schema extensions;
select plan(17);

-- Structure
select has_table('public', 'embedding_models', 'embedding_models table exists');
select has_table('public', 'chunk_embeddings', 'chunk_embeddings table exists');
select has_index(
  'public', 'chunk_embeddings', 'chunk_embeddings_m1_full_hnsw', 'HNSW index for BGE-M3 full text exists'
);
select is(
  (select name || '@' || revision || ':' || dims from public.embedding_models where id = 1),
  'BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181:1024',
  'model 1 is BGE-M3 at the pinned revision (ADR 0036)'
);
insert into public.embedding_models (name, revision, dims) values ('test/next-model', 'r1', 8);
-- Sequences don't roll back, so a rerun gets 3, 4, ...: the property is "not model 1's id".
select ok(
  (select id from public.embedding_models where name = 'test/next-model') > 1,
  'a model registered without an id gets a new id, not 1 (ADR 0028 side-by-side change)'
);

-- Access: server only.
select ok(
  (select bool_and(relrowsecurity) from pg_class
   where oid in ('public.embedding_models'::regclass, 'public.chunk_embeddings'::regclass)),
  'RLS on for both tables'
);
select ok(
  not has_table_privilege('anon', 'public.chunk_embeddings', 'select')
  and not has_table_privilege('authenticated', 'public.chunk_embeddings', 'select')
  and not has_table_privilege('anon', 'public.embedding_models', 'select')
  and not has_table_privilege('authenticated', 'public.embedding_models', 'insert'),
  'public roles have no grants'
);

-- Sample data, as the backend writes it (a test company, so real chunks are never touched).
set local role service_role;
insert into public.filings (rcept_no, corp_code, company, report_name, report_type, fiscal_year, period, filing_date)
values ('20260814999991', 'TEST0000', '테스트전자', '반기보고서 (2026.06)', '반기보고서', 2026, 'H1', '2026-08-14');
insert into public.chunks (rcept_no, chunk_index, corp_code, fiscal_year, period, kind, section_path, page_start,
                           page_end, basis, header, content, tokens, token_count)
values ('20260814999991', 0, 'TEST0000', 2026, 'H1', 'text', '{II. 사업의 내용}', 1, 1, 'none', '[테스트]', '본문',
        '본문', 1);
insert into public.chunk_embeddings (chunk_id, model_id, variant, text_sha256, embedding)
select id, 1, 'full', sha256('x'::bytea), array_fill(0.5, array[1024])::extensions.halfvec
from public.chunks where rcept_no = '20260814999991';
select is(
  (select extensions.vector_dims(embedding) from public.chunk_embeddings ce
   join public.chunks c on c.id = ce.chunk_id where c.rcept_no = '20260814999991'),
  1024,
  'service_role can write and read a vector'
);
reset role;

-- The public roles are refused, even with data present.
set local role anon;
select throws_ok('select * from public.chunk_embeddings', '42501', null, 'anon cannot read chunk_embeddings');
select throws_ok('select * from public.embedding_models', '42501', null, 'anon cannot read embedding_models');
reset role;
set local role authenticated;
select throws_ok(
  'select * from public.chunk_embeddings', '42501', null, 'authenticated cannot read chunk_embeddings'
);
reset role;

-- One vector per chunk, model and variant.
select throws_ok(
  $$insert into public.chunk_embeddings (chunk_id, model_id, variant, text_sha256, embedding)
    select chunk_id, model_id, variant, text_sha256, embedding from public.chunk_embeddings$$,
  '23505', null, 'a second vector for the same chunk, model and variant is refused'
);
select throws_ok(
  $$insert into public.chunk_embeddings (chunk_id, model_id, variant, text_sha256, embedding)
    select chunk_id, 1, 'shuffled', text_sha256, embedding from public.chunk_embeddings$$,
  '23514', null, 'an unknown text variant is refused'
);
select throws_ok(
  $$insert into public.chunk_embeddings (chunk_id, model_id, variant, text_sha256, embedding)
    select chunk_id, 99, 'labels', text_sha256, embedding from public.chunk_embeddings$$,
  '23503', null, 'a vector must name a registered model'
);
select throws_ok(
  $$insert into public.chunk_embeddings (chunk_id, model_id, variant, text_sha256, embedding)
    select chunk_id, 1, 'labels', 'short'::bytea, embedding from public.chunk_embeddings$$,
  '23514', null, 'the text hash is a 32-byte SHA-256'
);

-- A search on the active model and variant can use the HNSW index.
-- (the query repeats the index's cast and its predicate as literals, as backend/search will).
create function pg_temp.plan_text(query text) returns text language plpgsql as $$
declare
  line record;
  plan text := '';
begin
  for line in execute 'explain ' || query loop
    plan := plan || line."QUERY PLAN" || ' ';
  end loop;
  return plan;
end $$;
set local enable_seqscan = off;
select matches(
  pg_temp.plan_text($q$
    select chunk_id from public.chunk_embeddings
    where model_id = 1 and variant = 'full'
    order by embedding::extensions.halfvec(1024) operator(extensions.<=>)
             array_fill(0.5, array[1024])::extensions.halfvec(1024)
    limit 5$q$),
  'chunk_embeddings_m1_full_hnsw',
  'a cosine search on model 1, full text uses the HNSW index'
);
reset enable_seqscan;

-- Re-ingesting (deleting) a filing removes its vectors with its chunks.
delete from public.filings where rcept_no = '20260814999991';
select is(
  (select count(*)::integer from public.chunk_embeddings ce
   left join public.chunks c on c.id = ce.chunk_id where c.id is null),
  0,
  'vectors go with their chunks'
);

select * from finish();
rollback;
