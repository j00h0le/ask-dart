-- Korean keyword search on chunks (task 3.2, ADR 0027).
--
-- Each chunk's header + content is cut into Kiwi morphemes at ingest (Python; Postgres has no
-- Korean parser). They're stored space-separated in `tokens` (readable when checking why a chunk
-- matched), and Postgres turns them into a `tsvector` with the plain 'simple' configuration, so
-- the GIN index can find chunks containing a question's words. Questions go through the same
-- Kiwi cut and the same to_tsvector('simple', ...), so both sides match.
--
-- Ranking is BM25, computed in SQL at query time (backend/search/keyword.py). It needs:
--   - token_count: the chunk's length in words (BM25's length normalisation);
--   - keyword_terms: how many chunks contain each word (document frequency, for IDF);
--   - keyword_corpus: the number of chunks and their average length.
-- The two statistics are materialized views, refreshed after every ingest
-- (public.refresh_keyword_stats). A refresh recounts the whole corpus (seconds), which keeps
-- them exact after filings are replaced or pruned.
--
-- tokens and token_count are not null: existing rows have none, so apply this to an empty
-- chunks table (`supabase db reset`, then re-ingest from the cache). No hosted database exists yet.
--
-- Access is unchanged (ADR 0016): server only. New columns inherit the table's grants. Materialized
-- views can't have RLS, so they get no grants for anon/authenticated (not reachable through the
-- Data API), and select for service_role.
-- Docs: https://www.postgresql.org/docs/17/textsearch-features.html#TEXTSEARCH-STATISTICS (ts_stat)
--       https://www.postgresql.org/docs/17/sql-refreshmaterializedview.html (concurrently)

alter table public.chunks
  add column tokens text not null,
  add column token_count integer not null check (token_count >= 0),
  add column tsv tsvector generated always as (to_tsvector('simple', tokens)) stored;

comment on column public.chunks.tokens is
  'Kiwi morphemes of header + content, space-separated (ADR 0027).';
comment on column public.chunks.token_count is
  'Number of morphemes in tokens: the chunk length BM25 normalises by.';
comment on column public.chunks.tsv is
  'tokens as a tsvector (simple config): GIN-indexed to find candidate chunks.';

create index chunks_tsv_idx on public.chunks using gin (tsv);

create materialized view public.keyword_terms as
  select word as term, ndoc as df
  from ts_stat('select tsv from public.chunks');

-- Looked up by term at query time; also lets the refresh run concurrently.
create unique index keyword_terms_term_idx on public.keyword_terms (term);

create materialized view public.keyword_corpus as
  select count(*)::bigint as n, coalesce(avg(token_count), 0)::float8 as avgdl
  from public.chunks;

comment on materialized view public.keyword_terms is
  'Document frequency per keyword-search term (BM25 IDF); refreshed after each ingest.';
comment on materialized view public.keyword_corpus is
  'Chunk count and average token_count (BM25); refreshed after each ingest.';

-- Readers keep using the old numbers while keyword_terms is recounted.
create function public.refresh_keyword_stats() returns void
  language sql
  security invoker
  set search_path = ''
as $$
  refresh materialized view concurrently public.keyword_terms;
  refresh materialized view public.keyword_corpus;
$$;

revoke all on public.keyword_terms, public.keyword_corpus from anon, authenticated;
grant select on public.keyword_terms, public.keyword_corpus to service_role;
revoke execute on function public.refresh_keyword_stats() from public, anon, authenticated;
