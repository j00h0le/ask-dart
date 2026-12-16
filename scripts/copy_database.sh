#!/usr/bin/env bash
# Copies the local database into an empty hosted Postgres (Neon, ADR 0081): the corpus and our tables, no
# conversations or usage. The target comes from TARGET_DB_URL, a direct (not pooled) connection. It never
# overwrites: a target with tables in it is refused.
set -euo pipefail
cd "$(dirname "$0")/.."
: "${TARGET_DB_URL:?set TARGET_DB_URL to the empty database, direct connection}"
if [ -z "${SUPABASE_DB_URL:-}" ]; then set -a; . ./.env; set +a; fi
target() { psql "$TARGET_DB_URL" -v ON_ERROR_STOP=1 -qAt "$@"; }

dump="$(mktemp -t ask-dart-copy)"
trap 'rm -f "$dump"' EXIT
pg_dump "$SUPABASE_DB_URL" -Fc -n public --no-owner --no-privileges \
  --exclude-table-data=public.api_usage -f "$dump"

# `drop schema` without `cascade` fails on a schema with anything in it. Supabase puts `extensions` on the
# search path itself; elsewhere vector search finds no operator without it, and falls back to keywords.
target <<'SQL'
begin;
drop schema if exists public;
create schema extensions;
create extension vector with schema extensions;
do $$ begin
  execute format('alter database %I set search_path = "$user", public, extensions', current_database());
end $$;
commit;
SQL
pg_restore --no-owner --no-privileges -f - "$dump" | target >/dev/null
target -c 'analyze' -c "select count(*) || ' passages, ' || pg_size_pretty(pg_database_size(current_database())) from public.chunks"
