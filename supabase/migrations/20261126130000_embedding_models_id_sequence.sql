-- The id counter of embedding_models never moved past the seeded row: model 1 (BGE-M3) was
-- inserted with `overriding system value`, which leaves the identity sequence untouched, so the
-- next model registered without an id would also get 1 and fail on the primary key (checkpoint 4a
-- review). A side-by-side model change (ADR 0028) starts with exactly that insert.
-- Docs: https://www.postgresql.org/docs/17/functions-sequence.html (setval)
select setval(
  pg_get_serial_sequence('public.embedding_models', 'id'),
  (select max(id) from public.embedding_models)
);
