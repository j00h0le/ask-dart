"""Embed chunks that have no vector yet: python -m backend.ingest.embed [stock_code ...]

Fills in what is missing for the active model and text variant (backend/search/embed.py ACTIVE;
`--variant labels` fills task 4.8's table variant instead), plus vectors whose chunk text has
changed since (text hash differs). Safe to stop at any point and run again: chunks are read in id
order a page at a time, and each page's vectors are written in one transaction, so a stop loses at
most the page in flight and the next run picks up after the last saved one. One run at a time (a
Postgres advisory lock).

A chunk whose text is the same in another variant of the same model gets that vector copied, not
embedded again (a text chunk's 'labels' text is its 'full' text). A batch that fails is retried
once, then embedded one chunk at a time, so one bad chunk can't fail the rest; its id is logged and
the run exits 1. A chunk deleted by an ingest while its page was being embedded is skipped, not
failed. Logs one JSON line per event to stderr: progress with an estimate of the time left, texts
cut at the model's input limit, failures, wall time and cost ($0: the model runs locally, ADR 0036).

Needs the local stack (SUPABASE_DB_URL) and the `embed` dependency group: `uv sync --group embed`.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Protocol

import psycopg

from backend.ingest import store
from backend.ingest.__main__ import JsonFormatter, _error_fields, _stock_code
from backend.search.embed import (
    ACTIVE,
    VARIANTS,
    BadVector,
    Embedder,
    EmbeddingSpec,
    check_vector,
    embed_text,
    halfvec_literal,
    text_sha256,
)

log = logging.getLogger("embed")
PAGE_SIZE = 256  # chunks read per page; a stop loses at most one page of work
LOCK_KEY = 4_300_001  # pg advisory lock: one embed job at a time


@dataclass(frozen=True)
class Pending:
    chunk_id: int
    text: str
    sha: bytes


@dataclass
class Stats:
    embedded: int = 0
    copied: int = 0
    vanished: int = 0
    failed: list[int] = field(default_factory=list)


class Store(Protocol):
    def count_missing(self) -> int:
        """Chunks in scope with no vector for the spec (stale ones are found while paging)."""
        ...

    def pending_page(self, after_id: int, limit: int) -> tuple[list[Pending], int | None]:
        """The next `limit` chunks after `after_id` (in id order) that need a vector, and the last id
        read; None when no chunks are left."""
        ...

    def copy_matching(self, pending: list[Pending]) -> set[int]:
        """Store, for each pending chunk, the same model's vector from another variant whose text
        hash is the pending text's (the same text gives the same vector); return the chunk ids done."""
        ...

    def save(self, rows: list[tuple[Pending, list[float]]]) -> int:
        """Write the vectors in one transaction; return how many chunks still existed."""
        ...


def _event(level: int, event: str, **fields) -> None:
    log.log(level, event, extra={"fields": fields})


def embed_batch(
    embedder: Embedder, items: Sequence[Pending], dims: int
) -> tuple[list[tuple[Pending, list[float]]], list[tuple[Pending, str]]]:
    """Embed `items`: the whole batch, once more if it raised, then one at a time. A vector that
    fails the checks fails its own chunk only. Returns (done, failed with the error)."""
    vectors = None
    for _ in range(2):
        try:
            vectors = embedder.embed([p.text for p in items])
            break
        except Exception as exc:  # retried below; logged per chunk if it keeps failing
            _event(logging.WARNING, "batch_failed", chunks=len(items), **_error_fields(exc))
    if vectors is None:
        done, failed = [], []
        for p in items:
            one_done, one_failed = _embed_one(embedder, p, dims)
            done += one_done
            failed += one_failed
        return done, failed

    done, failed = [], []
    for p, vector in zip(items, vectors, strict=True):
        try:
            done.append((p, check_vector(vector, dims)))
        except BadVector as exc:
            failed.append((p, f"BadVector: {exc}"))
    return done, failed


def _embed_one(embedder: Embedder, p: Pending, dims: int):
    try:
        return [(p, check_vector(embedder.embed([p.text])[0], dims))], []
    except Exception as exc:
        return [], [(p, f"{type(exc).__name__}: {exc}")]


def run(store_: Store, embedder: Embedder, spec: EmbeddingSpec, page_size: int = PAGE_SIZE) -> Stats:
    stats = Stats()
    missing = store_.count_missing()
    start = time.monotonic()
    _event(
        logging.INFO,
        "embed_started",
        model=spec.name,
        revision=spec.revision,
        variant=spec.variant,
        missing=missing,
    )
    after = 0
    while True:
        pending, last = store_.pending_page(after, page_size)
        if last is None:
            break
        after = last
        if not pending:
            continue
        copied = store_.copy_matching(pending)
        stats.copied += len(copied)
        pending = [p for p in pending if p.chunk_id not in copied]
        if not pending:
            continue
        done, failed = embed_batch(embedder, pending, spec.dims)
        saved = store_.save(done) if done else 0
        stats.embedded += saved
        stats.vanished += len(done) - saved
        for p, error in failed:
            stats.failed.append(p.chunk_id)
            _event(logging.ERROR, "chunk_failed", chunk_id=p.chunk_id, error=error[:500])
        elapsed = time.monotonic() - start
        rate = stats.embedded / elapsed if elapsed else 0.0
        left = max(missing - stats.embedded, 0)
        _event(
            logging.INFO,
            "embed_progress",
            last_chunk_id=last,
            embedded=stats.embedded,
            missing=missing,
            chunks_per_s=round(rate, 1),
            eta_min=round(left / rate / 60, 1) if rate else None,
        )
    _event(
        logging.INFO if not stats.failed else logging.ERROR,
        "embed_finished",
        embedded=stats.embedded,
        copied=stats.copied,
        vanished=stats.vanished,
        failed=len(stats.failed),
        truncated=getattr(embedder, "truncated", 0),
        seconds=round(time.monotonic() - start, 1),
        cost_usd=0,
    )
    return stats


@dataclass
class PgStore:
    """Chunks and vectors in Postgres, limited to `corp_codes` (all chunks when empty)."""

    conn: psycopg.Connection
    spec: EmbeddingSpec
    corp_codes: Sequence[str] = ()

    def _scope(self) -> tuple[str, tuple]:
        if self.corp_codes:
            return " and c.corp_code = any(%s)", (list(self.corp_codes),)
        return "", ()

    def count_missing(self) -> int:
        where, params = self._scope()
        return self.conn.execute(
            "select count(*) from public.chunks c where not exists (select 1 from public.chunk_embeddings ce"
            " where ce.chunk_id = c.id and ce.model_id = %s and ce.variant = %s)" + where,
            (self.spec.model_id, self.spec.variant, *params),
        ).fetchone()[0]

    def pending_page(self, after_id: int, limit: int) -> tuple[list[Pending], int | None]:
        where, params = self._scope()
        rows = self.conn.execute(
            "select c.id, c.header, c.content, ce.text_sha256 from public.chunks c"
            " left join public.chunk_embeddings ce"
            " on ce.chunk_id = c.id and ce.model_id = %s and ce.variant = %s"
            " where c.id > %s" + where + " order by c.id limit %s",
            (self.spec.model_id, self.spec.variant, after_id, *params, limit),
        ).fetchall()
        if not rows:
            return [], None
        pending = []
        for chunk_id, header, content, stored in rows:
            text = embed_text(header, content, self.spec.variant)
            sha = text_sha256(text)
            if stored is None or bytes(stored) != sha:
                pending.append(Pending(chunk_id, text, sha))
        return pending, rows[-1][0]

    def copy_matching(self, pending: list[Pending]) -> set[int]:
        with self.conn.transaction():
            rows = self.conn.execute(
                "insert into public.chunk_embeddings (chunk_id, model_id, variant, text_sha256, embedding)"
                " select distinct on (o.chunk_id) o.chunk_id, o.model_id, %s, o.text_sha256, o.embedding"
                " from unnest(%s::bigint[], %s::bytea[]) as v(chunk_id, sha)"
                " join public.chunk_embeddings o on o.chunk_id = v.chunk_id and o.model_id = %s"
                " and o.variant <> %s and o.text_sha256 = v.sha"
                " order by o.chunk_id, o.variant"
                " on conflict (chunk_id, model_id, variant) do update"
                " set text_sha256 = excluded.text_sha256, embedding = excluded.embedding,"
                " embedded_at = now()"
                " returning chunk_id",
                (
                    self.spec.variant,
                    [p.chunk_id for p in pending],
                    [p.sha for p in pending],
                    self.spec.model_id,
                    self.spec.variant,
                ),
            ).fetchall()
        return {r[0] for r in rows}

    def save(self, rows: list[tuple[Pending, list[float]]]) -> int:
        """Upsert by (chunk, model, variant). Joining on chunks drops a chunk deleted meanwhile,
        instead of failing the page on the foreign key."""
        with self.conn.transaction():
            cur = self.conn.execute(
                "insert into public.chunk_embeddings (chunk_id, model_id, variant, text_sha256, embedding)"
                " select c.id, %s, %s, v.sha, v.vec::extensions.halfvec"
                " from unnest(%s::bigint[], %s::bytea[], %s::text[]) as v(chunk_id, sha, vec)"
                " join public.chunks c on c.id = v.chunk_id"
                " on conflict (chunk_id, model_id, variant) do update"
                " set text_sha256 = excluded.text_sha256, embedding = excluded.embedding,"
                " embedded_at = now()",
                (
                    self.spec.model_id,
                    self.spec.variant,
                    [p.chunk_id for p, _ in rows],
                    [p.sha for p, _ in rows],
                    [halfvec_literal(v) for _, v in rows],
                ),
            )
            return cur.rowcount


class RegistryMismatch(RuntimeError):
    """The active setting doesn't match the `embedding_models` row it names."""


def check_registry(conn: psycopg.Connection, spec: EmbeddingSpec) -> None:
    """Refuse to run if the setting doesn't match the model row it names (a silent mix-up of
    models is what ADR 0028 and 0036 exist to prevent)."""
    row = conn.execute(
        "select name, revision, dims from public.embedding_models where id = %s", (spec.model_id,)
    ).fetchone()
    if row != (spec.name, spec.revision, spec.dims):
        raise RegistryMismatch(f"embedding_models row {spec.model_id} is {row}, but the setting is {spec}")


def lock(conn: psycopg.Connection) -> bool:
    return conn.execute("select pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()[0]


def embed_companies(
    conn: psycopg.Connection,
    corp_codes: Sequence[str],
    device: str | None = None,
    spec: EmbeddingSpec = ACTIVE,
) -> bool:
    """Embed what is missing or stale for `corp_codes` (every chunk when empty), then count again.
    True when every chunk in scope has a vector and none failed. Used by this command and by the
    ingest command after it loads filings. Raises ModuleNotFoundError without the `embed` group."""
    from backend.search.embed import load_embedder

    check_registry(conn, spec)
    if not lock(conn):
        _event(logging.ERROR, "embed_already_running")
        return False
    scope = PgStore(conn, spec, corp_codes)
    stats = run(scope, load_embedder(spec, device), spec)
    left = scope.count_missing()
    _event(
        logging.ERROR if left else logging.INFO, "vectors_checked", companies=len(corp_codes), missing=left
    )
    return not stats.failed and not left


def corp_codes_for(stock_codes: Sequence[str]) -> list[str]:
    from backend.ingest.dart_client import DartClient  # cached corpCode list; no download once cached

    client = DartClient()
    return [client.find_company_by_stock_code(code).corp_code for code in stock_codes]


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m backend.ingest.embed", description=__doc__.split("\n")[0]
    )
    parser.add_argument("stock_codes", nargs="*", type=_stock_code, help="default: every stored chunk")
    parser.add_argument("--device", help="torch device, e.g. mps or cpu (default: the library's choice)")
    parser.add_argument(
        "--variant",
        choices=VARIANTS,
        default=ACTIVE.variant,
        help="text variant to embed with the active model (default: the active one; task 4.8)",
    )
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter(run_id=uuid.uuid4().hex[:12], entry_point="cli"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)

    corp_codes = corp_codes_for(args.stock_codes)
    with store.connect() as conn:
        try:
            spec = replace(ACTIVE, variant=args.variant)
            return 0 if embed_companies(conn, corp_codes, args.device, spec) else 1
        except RegistryMismatch as exc:
            _event(logging.ERROR, "registry_mismatch", error=str(exc))
            return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
