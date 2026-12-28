"""The search model loads in the background, so the API takes requests before it is ready (ADR 0082)."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from backend.api import app
from backend.lean import live
from backend.lean.live import BackgroundEmbedder
from backend.memory.checkpointer import new_checkpointer
from tests.test_graph import deps


class Model:
    def embed(self, texts):
        return [[float(len(t))] for t in texts]


def test_the_model_loads_in_the_background_and_a_search_waits_for_it():
    gate = threading.Event()

    def load():
        assert gate.wait(10)
        return Model()

    embedder = BackgroundEmbedder(load)  # returns with the model still loading
    with ThreadPoolExecutor(1) as pool:
        search = pool.submit(embedder.embed, ["abc"])
        assert not search.done()
        gate.set()
        assert search.result(10) == [[3.0]]


def test_a_model_that_fails_to_load_fails_the_wait_with_its_error():
    def load():
        raise OSError("no weights")

    with pytest.raises(OSError, match="no weights"):
        BackgroundEmbedder(load).wait()


def test_the_api_opens_while_the_model_is_still_loading(monkeypatch):
    """What Vercel stopped: a start that waited for the model (ADR 0082)."""
    gate = threading.Event()

    def default_embedder():
        assert gate.wait(10)
        return Model()

    monkeypatch.setattr(live.vector, "default_embedder", default_embedder)
    monkeypatch.setattr(live.store, "open_pool", lambda: nullcontext(object()))
    monkeypatch.setattr(live.VoyageReranker, "from_env", lambda: SimpleNamespace(id="fake"))
    monkeypatch.setattr(app, "load_dotenv", lambda path: None)
    monkeypatch.setattr(app.logs, "configure", lambda: None)
    monkeypatch.setattr(app, "check_tracing", lambda: None)
    monkeypatch.setattr(app, "open_checkpointer", lambda: nullcontext(new_checkpointer()))
    monkeypatch.setattr(app, "forget_old_threads", lambda memory: 0)
    monkeypatch.setattr(app, "PostgresUsage", lambda db: None)
    monkeypatch.setattr(app, "new_model", lambda **kw: object())
    monkeypatch.setattr(app.v1, "new_deps", lambda toolbox, memory: deps(None))

    with ThreadPoolExecutor(1) as pool, app.open_runtime() as runtime:  # hangs if the start waits
        question = pool.submit(runtime.ready)
        assert not question.done()
        gate.set()
        assert question.result(10).embed(["ab"]) == [[2.0]]
