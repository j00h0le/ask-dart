"""The API (tasks L.12, L.16): `POST /ask` runs one question through v1 or v2 and streams its steps as
server-sent events (v1's side: `backend/api/v1.py`). `GET /filings` lists what the corpus covers (task U.5).
The contract with the UI is `backend/api/events.py`. `GET /health` is the image's health check
(`Dockerfile`, task L.14).

    uv run --group embed uvicorn backend.api.app:app

Both pipelines are synchronous, so FastAPI runs each step in a worker thread. When the client leaves,
FastAPI cancels the stream, and `running_turn` then closes the pipeline's, which stops it before its next
step and leaves the thread as it was. Known limits: the step in flight finishes first (a model call, or
at the end the label and a report's writing calls, which are one step); "one question at a time per
thread" is kept in this process, so the API runs as one process.

Guardrails (a rate per client, a daily cost cap) are in `guardrails.py`, the logs in `logs.py`.

The browser calls this API directly, so the UI's address must be allowed: `API_ALLOWED_ORIGINS`, separated by
commas, default the UI's dev server. It is read when the app is made, before `.env` is, so set it in the
environment itself.

Sources (fastapi 0.165.2, starlette 1.10.0, checked against the installed source): `EventSourceResponse`
and `ServerSentEvent`, with its own keep-alive every 15 s,
https://fastapi.tiangolo.com/tutorial/server-sent-events/; `lifespan`,
https://fastapi.tiangolo.com/advanced/events/; a dependency with `yield`, whose exit runs after the
stream ends or the client leaves, https://fastapi.tiangolo.com/tutorial/dependencies/dependencies-with-yield/;
`CORSMiddleware`, https://fastapi.tiangolo.com/tutorial/cors/.
uvicorn 0.55 declares ASGI 2.3, so Starlette listens for the disconnect while it streams; from 2.4 on
it relies on the next send failing instead.
"""

from __future__ import annotations

import logging
import os
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractContextManager, asynccontextmanager, closing, contextmanager
from dataclasses import dataclass, field
from threading import Lock
from typing import Annotated, Any

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.sse import EventSourceResponse, ServerSentEvent

from backend import tracing
from backend.agent.graph import Deps
from backend.agent.graph import Result as V1Result
from backend.api import logs, v1
from backend.api.events import (
    Ask,
    CoveredFiling,
    Error,
    Event,
    PipelineStage,
    Start,
    from_filings,
    from_result,
    from_step,
)
from backend.api.guardrails import Guardrails, PostgresUsage, refusal
from backend.ingest import store
from backend.ingest.dart_client import Filing
from backend.lean.agent import Mode, Result, new_model, stream_answer
from backend.lean.live import REPO, BackgroundEmbedder, open_toolboxes
from backend.memory.checkpointer import forget_old_threads, open_checkpointer

log = logging.getLogger(__name__)

UI_DEV_SERVER = "http://localhost:3000"


@dataclass
class Runtime:
    """What every question shares."""

    models: dict[Mode, Any]
    toolbox: Callable[[], Any]  # a new one each question
    v1: Deps
    memory: Any
    guardrails: Guardrails
    filings: Callable[[], list[Filing]]  # every stored filing
    ready: Callable[[], Any]  # returns once the search model is loaded
    _busy: set[str] = field(default_factory=set)
    _lock: Lock = field(default_factory=Lock)

    @contextmanager
    def turn(self, thread: str) -> Iterator[None]:
        """Two turns at once on a thread would lose one of them."""
        with self._lock:
            if thread in self._busy:
                raise refusal(409, "thread_busy", "This conversation's last question is still running.")
            self._busy.add(thread)
        try:
            yield
        finally:
            with self._lock:
                self._busy.discard(thread)


def check_tracing() -> None:
    """The command line goes on without traces it can't send; the API must not run unobserved by mistake."""
    if tracing.enabled() and tracing.client() is None:
        raise RuntimeError("LANGFUSE_TRACING_ENABLED is true, but Langfuse can't start: check its keys")


@contextmanager
def open_runtime() -> Iterator[Runtime]:
    load_dotenv(REPO / ".env")
    logs.configure()
    check_tracing()
    embedder = BackgroundEmbedder()  # the server must listen before it is loaded (ADR 0082)
    with open_checkpointer() as memory, open_toolboxes(embedder=embedder) as toolbox:
        log.info("old_threads_deleted", extra={"fields": {"threads": forget_old_threads(memory)}})
        guardrails = Guardrails.from_env(PostgresUsage(toolbox().db))
        models: dict[Mode, Any] = {"answer": new_model(), "report": new_model(mode="report")}

        def filings() -> list[Filing]:
            with toolbox().db.connection() as conn:
                return store.stored_filings(conn)

        deps = v1.new_deps(toolbox(), memory)
        yield Runtime(models, toolbox, deps, memory, guardrails, filings, embedder.wait)
        tracing.flush()


def pipeline_steps(ask: Ask, thread: str, runtime: Runtime) -> Iterator[Any]:
    if ask.pipeline == "v1":
        return v1.stream_answer(
            ask.question, deps=runtime.v1, thread_id=thread, on_spend=runtime.guardrails.charge
        )
    return stream_answer(
        ask.question,
        model=runtime.models[ask.mode],
        toolbox=runtime.toolbox(),
        memory=runtime.memory,
        thread_id=thread,
        mode=ask.mode,
        callbacks=[runtime.guardrails],
    )


def answer_events(ask: Ask, thread: str, runtime: Runtime) -> Iterator[Event]:
    start, first_step = time.monotonic(), None
    asked = {"pipeline": ask.pipeline, "mode": ask.mode}
    yield Start(
        thread_id=thread, pipeline=ask.pipeline, mode=ask.mode, request_id=logs.request_id.get() or ""
    )
    try:
        runtime.ready()  # before the pipeline starts, so the wait is outside its time limit
        with closing(pipeline_steps(ask, thread, runtime)) as steps:
            for item in steps:
                if first_step is None:
                    first_step = round(time.monotonic() - start, 3)
                if isinstance(item, Result | V1Result):
                    if isinstance(item, V1Result):
                        event, ended = v1.from_result(item), v1.log_fields(item)
                    else:
                        event = from_result(item)
                        ended = {k: getattr(item, k) for k in ("outcome", "stop", "steps", "usd")}
                    times = {
                        "first_step_seconds": first_step,
                        "seconds": round(time.monotonic() - start, 3),
                    }
                    log.info("api_answer", extra={"fields": asked | ended | times})
                    yield event
                elif isinstance(item, PipelineStage):
                    yield item
                else:
                    yield from_step(item)
    except Exception as e:
        log.error("api_error", extra={"fields": asked | logs.error_fields(e)})
        yield Error(code="internal")
    except GeneratorExit:
        log.info("api_left", extra={"fields": asked})
        raise


def running_turn(ask: Ask, request: Request) -> Iterator[Iterator[Event]]:
    """The question's events, its thread held until they are closed."""
    runtime: Runtime = request.app.state.runtime
    runtime.guardrails.admit(request.client.host if request.client else "")
    thread = str(ask.thread_id or uuid.uuid4())
    with runtime.turn(f"{ask.pipeline}:{thread}"), closing(answer_events(ask, thread, runtime)) as events:
        yield events


def create_app(runtime: Callable[[], AbstractContextManager[Runtime]] = open_runtime) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        with runtime() as app.state.runtime:
            yield

    app = FastAPI(title="Ask DART", lifespan=lifespan)
    app.add_middleware(logs.RequestLog)
    origins = os.environ.get("API_ALLOWED_ORIGINS") or UI_DEV_SERVER
    app.add_middleware(  # last, so it wraps the rest: the UI can read refusals too
        CORSMiddleware,
        allow_origins=[o.strip() for o in origins.split(",")],
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
        expose_headers=["Retry-After"],
    )

    @app.post("/ask", response_class=EventSourceResponse)
    def ask(events: Annotated[Iterator[Event], Depends(running_turn)]) -> Iterator[ServerSentEvent]:
        for event in events:
            yield ServerSentEvent(event=event.type, data=event)

    @app.get("/filings")
    def filings(request: Request) -> list[CoveredFiling]:
        return from_filings(request.app.state.runtime.filings())

    @app.get("/health")
    async def health() -> dict[str, str]:
        """Up: the server takes requests only once `open_runtime` has reached the database. It
        doesn't ask it again, so an outage later doesn't restart the API. The search model may still be
        loading: a question waits for it (ADR 0082)."""
        return {"status": "ok"}

    return app


app = create_app()
