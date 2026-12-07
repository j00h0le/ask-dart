"""The API's logs (task L.13): JSON lines on stderr, each with the id of the request it belongs to.

    api_request    every request but a passed health check: method, path, status, seconds
    api_answer     a finished question: mode, outcome, stop, steps, usd, first_step_seconds, seconds
    api_left       the client left before the end
    api_error      an unexpected failure: its type and place
    lean_*         the agent's own lines (tool calls, limits reached, model errors)

What they answer: is it up and how fast (`api_request`, `first_step_seconds`), what does it cost and who
is refused (`usd`, status 429), and why did this visitor's question fail (`request_id`, which the visitor's
`start` event and the `X-Request-ID` header carry).

Never in a line: a question, an answer, an address, a header, or an error's text, which can carry a
password or key; a logged exception becomes its type and place.
"""

from __future__ import annotations

import logging
import sys
import time
import traceback
import uuid
from contextvars import ContextVar
from typing import Any, TextIO

from starlette.datastructures import MutableHeaders

from backend.ingest.__main__ import JsonFormatter

log = logging.getLogger(__name__)

# set in the request's task; FastAPI's worker threads copy it
request_id: ContextVar[str | None] = ContextVar("request_id", default=None)


def error_fields(error: BaseException) -> dict[str, str]:
    frames = traceback.extract_tb(error.__traceback__)
    at = f"{frames[-1].filename}:{frames[-1].lineno}" if frames else ""
    return {"error": type(error).__name__, "at": at}


def _add_fields(record: logging.LogRecord) -> bool:
    fields = dict(getattr(record, "fields", {}))
    if record.exc_info and record.exc_info[1]:
        fields |= error_fields(record.exc_info[1])
    if current := request_id.get():
        fields["request_id"] = current
    record.fields = fields
    return True


def json_handler(stream: TextIO | None = None) -> logging.Handler:
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(JsonFormatter(run_id=uuid.uuid4().hex[:12], entry_point="api"))
    handler.addFilter(_add_fields)
    return handler


def configure() -> None:
    """Everything through the JSON handler, uvicorn's lines too; its access log, which has visitors'
    addresses, is replaced by `api_request`."""
    logging.basicConfig(level=logging.WARNING, handlers=[json_handler()], force=True)
    logging.getLogger("backend").setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers.clear()
        logging.getLogger(name).propagate = True
    logging.getLogger("uvicorn.access").disabled = True


class RequestLog:
    """Gives each request its id and logs it when it ends. Plain ASGI, so a stream passes through as is
    (https://www.starlette.io/middleware/#pure-asgi-middleware)."""

    def __init__(self, app: Any):
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        start, status, this = time.monotonic(), 500, uuid.uuid4().hex
        token = request_id.set(this)

        async def send_with_id(message: Any) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = this
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            fields = {
                "method": scope["method"],
                "path": scope["path"][:200],
                "status": status,
                "seconds": round(time.monotonic() - start, 3),
            }
            if (scope["path"], status) != ("/health", 200):
                log.info("api_request", extra={"fields": fields})
            request_id.reset(token)
