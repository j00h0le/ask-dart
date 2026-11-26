-- Chunk vectors for vector search (task 4.3, ADR 0028, 0036).
--
-- Every vector records which model made it (ADR 0028), through a small registry: one row per
-- model at a pinned revision. A smallint id keeps rows and the index predicate short, and a typo
-- in the backend's setting can't silently start a "new model" (the embed job checks its setting
-- against this row before it runs).
--
-- chunk_embeddings holds one vector per (chunk, model, text variant). The variant is the text that
-- was embedded: 'full' is header + newline + content; 'labels' is reserved for task 4.8's table
-- variant. text_sha256 is the hash of that exact text, so a vector whose chunk text changed is
-- found and re-embedded, and a re-ingest that recreates chunks with new ids can re-attach the
-- vectors whose text didn't change (backend/ingest/store.py), instead of losing hours of work.
--
-- The vector column has no fixed size: pgvector's documented way to keep vectors of different
-- sizes in one column. Each model gets a partial HNSW index that casts to its own size, so a model
-- change is done side by side (ADR 0028). This amends ADR 0036's "halfvec(1024) column": the size
-- now lives on the index and in embedding_models.dims. Queries must repeat the index's cast and
-- its predicate as literals (model_id = 1 and variant = 'full') to use it. HNSW takes halfvec up
-- to 4,000 dimensions. Build settings are pgvector's defaults (m = 16, ef_construction = 64).
-- Cosine distance; vectors are stored normalised.
--
-- Access is server only (ADR 0016): RLS on, no policies, no grants for anon/authenticated.
-- Docs (pgvector 0.8.2): https://github.com/pgvector/pgvector/blob/v0.8.2/README.md
--   (#half-precision-vectors, #hnsw, "Can I store vectors with different dimensions in the same column?")

create extension if not exists vector with schema extensions;

create table public.embedding_models (
  id         smallint generated always as identity primary key,
  name       text not null,                                   -- Hugging Face id, e.g. 'BAAI/bge-m3'
  revision   text not null,                                   -- pinned commit of the weights
  dims       integer not null check (dims between 1 and 4000), -- HNSW's limit for halfvec
  created_at timestamptz not null default now(),
  unique (name, revision)
);

comment on table public.embedding_models is
  'Embedding models at a pinned revision; every stored vector names one (ADR 0028).';

insert into public.embedding_models (id, name, revision, dims)
overriding system value
values (1, 'BAAI/bge-m3', '5617a9f61b028005a4858fdac845db406aefb181', 1024);

create table public.chunk_embeddings (
  chunk_id    bigint not null references public.chunks (id) on delete cascade,
  model_id    smallint not null references public.embedding_models (id),
  variant     text not null check (variant in ('full', 'labels')),
  text_sha256 bytea not null check (octet_length(text_sha256) = 32),
  embedding   extensions.halfvec not null,
  embedded_at timestamptz not null default now(),
  -- Leads with chunk_id, so it also serves the cascade from chunks.
  primary key (chunk_id, model_id, variant)
);

comment on table public.chunk_embeddings is
  'One vector per chunk, model and embedded text variant (ADR 0028, 0036).';
comment on column public.chunk_embeddings.variant is
  'Which text was embedded: full = header + newline + content; labels = task 4.8''s table variant.';
comment on column public.chunk_embeddings.text_sha256 is
  'SHA-256 of the exact text embedded: a mismatch with the chunk''s current text means stale.';
comment on column public.chunk_embeddings.embedded_at is
  'When the vector was made (kept when a re-ingest re-attaches it).';

-- The model's foreign key: lets deleting an old model's vectors (ADR 0028) find them by index.
create index chunk_embeddings_model_variant_idx on public.chunk_embeddings (model_id, variant);

-- One HNSW index per active (model, variant).
create index chunk_embeddings_m1_full_hnsw
  on public.chunk_embeddings
  using hnsw ((embedding::extensions.halfvec(1024)) extensions.halfvec_cosine_ops)
  where model_id = 1 and variant = 'full';

alter table public.embedding_models enable row level security;
alter table public.chunk_embeddings enable row level security;

revoke all on table public.embedding_models, public.chunk_embeddings from anon, authenticated;
grant select, insert, update, delete on table public.embedding_models, public.chunk_embeddings to service_role;
