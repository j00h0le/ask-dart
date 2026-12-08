"""The API's contract with the UI (tasks L.12, L.16): what `POST /ask` takes, and the events it streams back.

A stream is one `start`, then the pipeline's steps as they happen, then exactly one `result` or `error`.
v2's:

    start                              the thread id (keep it: a follow-up sends it back)
    (tool_call · search · tool_result)*
                                       a tool the agent called, and that it finished (same `id`; several calls
                                       may be open at once; `ok` false: it failed, and the agent goes on)
                                       `search`: a filing search, whole, each time it moves on; the newest
                                       with the same `number` replaces the earlier ones
    writing                            the agent has what it needs; its answer is checked, or its report
                                       written. More tool calls, or another `writing`, may still follow
    result | error                     the end

v1's, which always come in the same order:

    start
    stage*                             `understand`, `search`, `write`, `check`: it begins, so the one before
                                       is done. A refusal or an ask-back may end after `understand`
    search*                            after the `search` stage: one per company and period, each sent once,
                                       when it is done
    result | error

Each is a server-sent event whose name is also the data's `type`. A comment line (`: ...`) is a
keep-alive. A stream that ends without `result` or `error` was cut off: ask again. `POST`, so the browser
reads it with `fetch`, not `EventSource`, and nothing reconnects by itself.

The answer's text is not streamed as the model writes it: the number check runs on the finished text, and
a figure it cuts must never have been on screen.

`result` is the same for both. From v1, `report` and `stop` are always null, `steps` counts its stages, and
`cut` the claims its checks removed. A thread belongs to one pipeline: the same id sent to the other is
another conversation. Reports are v2's: asking v1 for one is a 422.

An ask-back is a `result` with outcome `clarify`, its `candidates` the companies to offer; the visitor's
choice is the next question on the same thread.

Refused before a stream starts, as `{"detail": {"code", "message"}}`:

    409 thread_busy    the thread's last question is still running (one that was just cancelled, too,
                       until its step in flight ends)
    429 rate_limit     too many questions from this visitor; `Retry-After` says how many seconds to wait
    429 daily_limit    the day's budget is used up; `Retry-After` runs to midnight in Korea

and 422 for a bad request, in FastAPI's own form (`detail` is a list of what is wrong).

`GET /filings` answers with every stored filing as a JSON list of `CoveredFiling`, by company, newest first.
It is whole, not paged: the corpus is 30 companies.

Adding a field or an event is safe: the UI ignores what it doesn't know.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from backend.agent.citations import RCEPT_NO, dart_url
from backend.ingest.dart_client import Filing
from backend.lean.agent import Mode, Outcome, Result, Step, Stop
from backend.lean.check import cited_ids
from backend.lean.report import Report
from backend.lean.trace import RankedPassage, SearchTrace, Stage

QUESTION_MAX_CHARS = 2000
Pipeline = Literal["v1", "v2"]
StageName = Literal["understand", "search", "write", "check"]


class Ask(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=QUESTION_MAX_CHARS)
    ]
    # whoever has a thread's id can read on from it, so it is a UUID, never a name someone could guess
    thread_id: UUID | None = None  # None: a new conversation
    pipeline: Pipeline = "v2"
    mode: Mode = "answer"

    @model_validator(mode="after")
    def _reports_are_v2s(self) -> Ask:
        if self.pipeline == "v1" and self.mode == "report":
            raise ValueError("v1 writes no reports: use pipeline v2")
        return self


class Start(BaseModel):
    type: Literal["start"] = "start"
    thread_id: str
    pipeline: Pipeline
    mode: Mode
    request_id: str  # names this question in the server's logs


class ToolCall(BaseModel):
    type: Literal["tool_call"] = "tool_call"
    id: str
    name: str
    args: dict[str, Any]


class ToolResult(BaseModel):
    type: Literal["tool_result"] = "tool_result"
    id: str
    name: str
    ok: bool


class Search(BaseModel):
    """A filing search's retrieval trace (`backend/lean/trace.py`); none of the filings' text."""

    type: Literal["search"] = "search"
    number: int
    query: str
    filters: dict[str, str]
    widened: bool
    stages: list[Stage]
    passages: list[RankedPassage]
    queries: list[str]  # v1's: merged with `query` before reranking; empty from v2


class Writing(BaseModel):
    type: Literal["writing"] = "writing"


class PipelineStage(BaseModel):
    """One of v1's fixed stages begins."""

    type: Literal["stage"] = "stage"
    name: StageName


class CitedSource(BaseModel):
    """A source the answer cites as `[id]`."""

    id: str
    kind: Literal["passage", "figure", "fact", "calc"]
    company: str
    report: str
    section: str
    period: str | None
    basis: str | None
    value: str | None
    text: str  # what the model read: filing text, to show as text, never as HTML
    url: str | None  # the filing in DART's viewer; None for a calculation


class Final(BaseModel):
    type: Literal["result"] = "result"
    outcome: Outcome
    answer: str  # markdown, citing its sources as [id]; a report's too
    sources: list[CitedSource]  # in the order cited
    candidates: list[str]
    report: Report | None
    stop: Stop | None  # the limit that ended the research early
    cut: int  # sentences the number check removed
    steps: int
    seconds: float
    usd: float


class Error(BaseModel):
    type: Literal["error"] = "error"
    code: Literal["no_answer", "internal"]  # no_answer: the model failed or gave no finished reply
    message: str = "Something went wrong. Please ask again."


Event = Start | ToolCall | Search | ToolResult | Writing | PipelineStage | Final | Error


def from_step(step: Step | SearchTrace) -> Event:
    if isinstance(step, SearchTrace):
        return Search(**vars(step))
    if step.kind == "call":
        return ToolCall(id=step.id, name=step.name, args=step.args)
    if step.kind == "result":
        return ToolResult(id=step.id, name=step.name, ok=step.ok)
    return Writing()


def from_result(result: Result) -> Event:
    if result.outcome == "error":
        return Error(code="no_answer")
    cited = (result.registry.get(i) for i in cited_ids(result.answer, result.registry))
    return Final(
        outcome=result.outcome,
        answer=result.answer,
        sources=[
            CitedSource(
                id=s.id,
                kind=s.kind,
                company=s.company,
                report=s.report,
                section=s.section,
                period=s.period,
                basis=s.basis,
                value=s.value,
                text=s.text,
                url=dart_url(s.rcept_no) if RCEPT_NO.fullmatch(s.rcept_no) else None,
            )
            for s in cited
            if s
        ],
        candidates=list(result.candidates),
        report=result.report,
        stop=result.stop,
        cut=result.cut,
        steps=result.steps,
        seconds=result.seconds,
        usd=result.usd,
    )


class CoveredFiling(BaseModel):
    """A filing the answers can draw on; none of its text."""

    company: str
    report: str  # as DART names it
    date: str  # YYYY-MM-DD, when it was filed
    url: str  # in DART's viewer


def from_filings(filings: Iterable[Filing]) -> list[CoveredFiling]:
    newest_first = sorted(filings, key=lambda f: (f.filing_date, f.rcept_no), reverse=True)
    return [
        CoveredFiling(company=f.corp_name, report=f.report_name, date=f.filing_date, url=dart_url(f.rcept_no))
        for f in sorted(newest_first, key=lambda f: f.corp_name)
    ]
