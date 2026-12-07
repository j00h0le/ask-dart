"""The API (task L.12): `POST /ask` runs one question through v2 and streams its steps as server-sent
events. The contract with the UI is `backend/api/events.py`.

    uv run --group embed uvicorn backend.api.app:app

The agent is synchronous, so FastAPI runs each of its steps in a worker thread. When the client leaves,
FastAPI cancels the stream, and `running_turn` then closes the agent's, which stops it before its next
step and puts the thread back as it was. Known limits: the step in flight finishes first (a model call, or
at the end the label and a report's writing calls, which are one step); "one question at a time per
thread" is kept in this process, so the API runs as one process.

No rate limit or daily cost cap yet (L.13): not for a public address.

Sources (fastapi 0.165.2, starlette 1.10.0, checked against the installed source): `EventSourceResponse`
and `ServerSentEvent`, with its own keep-alive every 15 s,
https://fastapi.tiangolo.com/tutorial/server-sent-events/; `lifespan`,
https://fastapi.tiangolo.com/advanced/events/; a dependency with `yield`, whose exit runs after the
stream ends or the client leaves, https://fastapi.tiangolo.com/tutorial/dependencies/dependencies-with-yield/.
uvicorn 0.55 declares ASGI 2.3, so Starlette listens for the disconnect while it streams; from 2.4 on
it relies on the next send failing instead.
"""

from __future__ import annotations

import logging
import time
import traceback
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractContextManager, asynccontextmanager, closing, contextmanager
from dataclasses import dataclass, field
from threading import Lock
from typing import Annotated, Any

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.sse import EventSourceResponse, ServerSentEvent

from backend.api.events import Ask, Error, Event, Start, from_result, from_step
from backend.lean.agent import Mode, Result, new_model, stream_answer
from backend.lean.live import REPO, open_toolboxes
from backend.memory.checkpointer import open_checkpointer

log = logging.getLogger(__name__)


@dataclass
class Runtime:
    """What every question shares."""

    models: dict[Mode, Any]
    toolbox: Callable[[], Any]  # a new one each question
    memory: Any
    _busy: set[str] = field(default_factory=set)
    _lock: Lock = field(default_factory=Lock)

    @contextmanager
    def turn(self, thread: str) -> Iterator[None]:
        """Two turns at once on a thread would lose one of them."""
        with self._lock:
            if thread in self._busy:
                raise HTTPException(409, "This conversation's last question is still running.")
            self._busy.add(thread)
        try:
            yield
        finally:
            with self._lock:
                self._busy.discard(thread)


@contextmanager
def open_runtime() -> Iterator[Runtime]:
    load_dotenv(REPO / ".env")
    with open_checkpointer() as memory, open_toolboxes() as toolbox:
        models: dict[Mode, Any] = {"answer": new_model(), "report": new_model(mode="report")}
        yield Runtime(models, toolbox, memory)


def answer_events(ask: Ask, thread: str, runtime: Runtime) -> Iterator[Event]:
    start, first_step = time.monotonic(), None
    yield Start(thread_id=thread, pipeline=ask.pipeline, mode=ask.mode)
    try:
        steps = stream_answer(
            ask.question,
            model=runtime.models[ask.mode],
            toolbox=runtime.toolbox(),
            memory=runtime.memory,
            thread_id=thread,
            mode=ask.mode,
        )
        with closing(steps):
            for item in steps:
                if first_step is None:
                    first_step = round(time.monotonic() - start, 3)
                if isinstance(item, Result):
                    fields = {
                        "mode": ask.mode,
                        "outcome": item.outcome,
                        "stop": item.stop,
                        "steps": item.steps,
                        "usd": item.usd,
                        "first_step_seconds": first_step,
                        "seconds": round(time.monotonic() - start, 3),
                    }
                    log.info("api_answer", extra={"fields": fields})
                    yield from_result(item)
                else:
                    yield from_step(item)
    except Exception as e:
        # the type and the place only: an error's text can carry a password or key
        at = traceback.extract_tb(e.__traceback__)[-1]
        fields = {"mode": ask.mode, "error": type(e).__name__, "at": f"{at.filename}:{at.lineno}"}
        log.error("api_error", extra={"fields": fields})
        yield Error(code="internal")


def running_turn(ask: Ask, request: Request) -> Iterator[Iterator[Event]]:
    """The question's events, its thread held until they are closed."""
    runtime: Runtime = request.app.state.runtime
    thread = str(ask.thread_id or uuid.uuid4())
    with runtime.turn(thread), closing(answer_events(ask, thread, runtime)) as events:
        yield events


def create_app(runtime: Callable[[], AbstractContextManager[Runtime]] = open_runtime) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        with runtime() as app.state.runtime:
            yield

    app = FastAPI(title="Ask DART", lifespan=lifespan)

    @app.post("/ask", response_class=EventSourceResponse)
    def ask(events: Annotated[Iterator[Event], Depends(running_turn)]) -> Iterator[ServerSentEvent]:
        for event in events:
            yield ServerSentEvent(event=event.type, data=event)

    return app


app = create_app()
