-- Which table and row a chunk comes from (task 3.0, ADR 0017).
--
-- A table over the size limit is split into several chunks, and a row too big on its own is
-- split inside its long cells. These two columns let "search small, read big" (SPEC §15) hand
-- the agent the whole row or table later: all chunks of a filing with the same table_no are one
-- table, and those that also share a row_no are one row, in chunk_index order.
--
-- No index: these are read within one filing, and (rcept_no, chunk_index) already leads with
-- rcept_no (a filing has at most a few thousand chunks).
--
-- Both are nullable, so the rows already stored stay valid until the corpus is re-ingested; the
-- checks only keep them off text chunks. Access is unchanged (ADR 0016): new columns inherit the
-- table grants, and RLS stays on with no policies.

alter table public.chunks
  add column table_no integer check (table_no >= 0),
  add column row_no integer check (row_no >= 0),
  add constraint chunks_table_no_tables_only_check check (table_no is null or kind = 'table'),
  add constraint chunks_row_no_needs_table_check check (row_no is null or table_no is not null);

comment on column public.chunks.table_no is
  'Tables only: the table''s order in the filing, from 0; shared by every piece of a split table.';
comment on column public.chunks.row_no is
  'Pieces of a split row only: the row''s position below the table header, from 0.';
