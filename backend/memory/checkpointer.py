"""The conversation store (task 6a.10, ADR 0045): LangGraph's checkpointer, in memory in 6a.

    from backend.memory.checkpointer import new_checkpointer
    deps = Deps(..., memory=new_checkpointer())   # one per process; threads are keyed by `thread_id`

What a checkpoint holds is only the conversation: the question, the earlier turns and a pending
ask-back (`backend/agent/graph.py`, its `State`). A turn's working objects (passages, evidence, the
answer) live in channels LangGraph never checkpoints, so nothing heavy or unserialisable is saved and
6b's Postgres saver stores a few short strings per thread.

The serializer is LangGraph's own, with an explicit allowlist: a checkpoint may name only the types
listed here, and any other type is blocked when a checkpoint is read back, instead of LangGraph's
default of warning and loading it. That keeps a stored checkpoint from building arbitrary objects
when 6b reads it from a database.

Sources (langgraph 1.2.24, langgraph-checkpoint 4.3.2, checked against the installed packages):
`InMemorySaver(serde=...)` and `JsonPlusSerializer(allowed_msgpack_modules=...)`,
https://docs.langchain.com/oss/python/langgraph/persistence and
https://reference.langchain.com/python/langgraph/checkpoints/
"""

from __future__ import annotations

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

# (module, class) pairs a checkpoint may contain besides plain values
ALLOWED_TYPES: tuple[tuple[str, str], ...] = (("backend.agent.understand", "Turn"),)


def serializer() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=ALLOWED_TYPES)


def new_checkpointer() -> InMemorySaver:
    """An in-memory store for one process's threads (6b swaps in the Postgres saver, ADR 0045)."""
    return InMemorySaver(serde=serializer())
