"""The conversation store (tasks 6a.10, L.11 and L.15, ADR 0045, 0078): LangGraph's checkpointer.

    with open_checkpointer() as memory:            # Postgres: threads outlive the process
        answer(question, ..., memory=memory, thread_id="t")                      # v2
        answer_question(question, deps=Deps(..., memory=memory), thread_id="t")  # v1: another thread
    new_checkpointer()                             # in memory: one turn's working copy, tests

Both pipelines share the store. v1 keeps its threads under `v1:<id>` (`backend/agent/graph.py`), v2 under
the id itself, so one id names a different conversation in each.

What a checkpoint holds is the conversation: for v1 the question, the earlier turns and a pending
ask-back (`backend/agent/graph.py`, its `State`); for v2 the (question, answer) pairs and the last turn's
counters (`backend/lean/agent.py`). Working objects and filing text live in channels LangGraph never
checkpoints.

`open_checkpointer` is LangGraph's own `PostgresSaver`. Its `setup()` makes and upgrades its tables, in
the schema `SCHEMA`, which Supabase's API doesn't expose and its API roles can't use (ADR 0016). The saver
names its tables without a schema, so each connection's `search_path` places them; that is session state,
so the database URL must be a direct or session-mode connection, not a transaction-mode pooler.

The serializer is LangGraph's own, with an explicit allowlist: a checkpoint may name only the types
listed here (and LangGraph's built-in safe ones, its messages included), and any other type is blocked
when a checkpoint is read back, instead of LangGraph's default of warning and loading it. That keeps a
stored checkpoint from building arbitrary objects.

Sources (langgraph 1.2.24, langgraph-checkpoint 4.3.2, langgraph-checkpoint-postgres 3.2.1, checked
against the installed packages): https://docs.langchain.com/oss/python/langgraph/persistence,
https://pypi.org/project/langgraph-checkpoint-postgres/ (`setup()`; `autocommit` and `dict_row` on
connections we make; the allowlist), https://www.psycopg.org/psycopg3/docs/advanced/pool.html (`configure`)
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg import Connection, sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from backend.ingest.store import get_db_url

# (module, class) pairs a checkpoint may contain besides plain values
ALLOWED_TYPES: tuple[tuple[str, str], ...] = (("backend.agent.understand", "Turn"),)
SCHEMA = "langgraph"
POOL_MAX = 4  # a turn reads its thread once and saves it once
KEEP_DAYS = 30  # after a conversation's last question (owner, 2026-12-16; ADR 0081)


def serializer() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=ALLOWED_TYPES)


def new_checkpointer() -> InMemorySaver:
    """An in-memory store for one process's threads."""
    return InMemorySaver(serde=serializer())


def copy_latest(source: BaseCheckpointSaver, target: BaseCheckpointSaver, config: RunnableConfig) -> None:
    """Copy a thread's latest checkpoint, a pending `interrupt` included; nothing if it has none."""
    found = source.get_tuple(config)
    if found is None:
        return
    # the pending writes first: the checkpoint is what makes them visible, so a pause is never half saved
    for task_id, channel, value in found.pending_writes or ():
        target.put_writes(found.config, [(channel, value)], task_id)
    parent = found.parent_config or {
        "configurable": {k: v for k, v in found.config["configurable"].items() if k != "checkpoint_id"}
    }
    target.put(parent, found.checkpoint, found.metadata, found.checkpoint["channel_versions"])


@contextmanager
def open_checkpointer(db_url: str | None = None, *, schema: str = SCHEMA) -> Iterator[PostgresSaver]:
    """The Postgres store, its tables made or upgraded first; open one per process."""

    def configure(conn: Connection) -> None:
        conn.execute(sql.SQL("set search_path to {}").format(sql.Identifier(schema)))

    with ConnectionPool(
        db_url or get_db_url(),
        min_size=1,
        max_size=POOL_MAX,
        # the settings `PostgresSaver.from_conn_string` uses
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        configure=configure,
        check=ConnectionPool.check_connection,  # as `store.open_pool`
        name="ask-dart-memory",
        timeout=10.0,
        open=False,
    ) as pool:
        with pool.connection() as conn:
            conn.execute(sql.SQL("create schema if not exists {}").format(sql.Identifier(schema)))
        saver = PostgresSaver(pool, serde=serializer())
        saver.setup()
        yield saver


def forget_old_threads(memory: PostgresSaver) -> int:
    """Delete the conversations with no question in the last `KEEP_DAYS`; how many there were. The API runs
    it as it starts, which on Vercel is the first visit after a quiet spell: until then they stay."""
    with memory.conn.connection() as conn:
        old = conn.execute(
            "select thread_id from checkpoints group by thread_id"
            " having max((checkpoint->>'ts')::timestamptz) < now() - make_interval(days => %s)",
            (KEEP_DAYS,),
        ).fetchall()
    for row in old:
        memory.delete_thread(row["thread_id"])
    return len(old)
