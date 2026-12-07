"""The API (task L.12): one question in, the agent's steps as server-sent events, then one `result` or
`error`. Fake model and tools; the disconnect test runs a real server on a local port."""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Any

import anthropic
import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from backend.api.app import Runtime, create_app
from backend.api.events import QUESTION_MAX_CHARS
from backend.api.guardrails import Guardrails
from backend.ingest.dart_client import Filing
from backend.memory.checkpointer import new_checkpointer
from tests.test_lean_agent import FILING_TEXT, FakeModel, FakeToolbox, call, text_reply, tools_reply
from tests.test_lean_report import FETCH, NOTES, Box, ReportModel, draft

SEARCH = tools_reply(call("search_filings", 1, query="매출"))
THREAD = str(uuid.uuid4())


def runtime(model, toolbox=FakeToolbox, memory=None, guardrails=None, filings=list):
    return Runtime(
        models={"answer": model, "report": model},
        toolbox=toolbox,
        memory=memory or new_checkpointer(),
        guardrails=guardrails or Guardrails(rate="1000/minute"),
        filings=filings,
    )


@contextmanager
def client(model, **kw):
    r = runtime(model, **kw)

    @contextmanager
    def opened():
        yield r

    with TestClient(create_app(opened)) as c:
        c.runtime = r
        yield c


def parse(text):
    """(event, data) pairs of a server-sent event stream, comments left out."""
    out = []
    for block in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if not line.startswith(":"))
        if fields:
            out.append((fields["event"], json.loads(fields["data"])))
    return out


def ask(c, question="삼성전자 매출은?", **body):
    response = c.post("/ask", json={"question": question, **body})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return parse(response.text)


# ---------------------------------------------------------------- the events


def test_a_question_streams_its_steps_then_the_checked_answer_with_its_sources():
    with client(FakeModel([SEARCH, text_reply("300조원입니다 [p1].")])) as c:
        events = ask(c, thread_id=THREAD)
    assert [e for e, _ in events] == ["start", "tool_call", "tool_result", "writing", "result"]
    assert all(data["type"] == e for e, data in events)
    start, tool, done, _, result = (data for _, data in events)
    assert start.pop("request_id")
    assert start == {"type": "start", "thread_id": THREAD, "pipeline": "v2", "mode": "answer"}
    assert tool == {
        "type": "tool_call",
        "id": "tu_search_filings_1",
        "name": "search_filings",
        "args": {"query": "매출"},
    }
    assert done == {"type": "tool_result", "id": "tu_search_filings_1", "name": "search_filings", "ok": True}
    assert (result["outcome"], result["answer"]) == ("answer", "300조원입니다 [p1].")
    (source,) = result["sources"]
    assert (source["id"], source["company"], source["text"]) == ("p1", "삼성전자", FILING_TEXT)
    assert source["url"] is None  # the fake's receipt number is not one
    assert result["report"] is None and result["steps"] == 2


def test_a_report_comes_back_structured_with_links_to_dart():
    model = ReportModel([tools_reply(FETCH), text_reply(NOTES)], [draft()])
    with client(model, toolbox=Box) as c:
        events = ask(c, "삼성전자 실적 보고서", mode="report")
    result = events[-1][1]
    assert result["type"] == "result" and result["report"]["title"] == "삼성전자 2025년 실적"
    assert result["report"]["table"]["rows"] and result["answer"].startswith("# ")
    assert result["sources"]


def test_a_question_without_a_thread_starts_one_and_a_later_one_joins_it():
    model = FakeModel(
        [text_reply("어느 LG인가요?", outcome="clarify", candidates=["LG화학"]), text_reply("B")]
    )
    with client(model) as c:
        first = ask(c, "LG 매출")
        thread = first[0][1]["thread_id"]
        assert uuid.UUID(thread).version == 4
        # an ask-back is the reply; the visitor's choice is the next question on the thread
        assert (first[-1][1]["outcome"], first[-1][1]["candidates"]) == ("clarify", ["LG화학"])
        ask(c, "화학 쪽", thread_id=thread)
    assert [m.content for m in model.calls[1][0][1:]] == ["LG 매출", "어느 LG인가요?", "화학 쪽"]


def test_a_tool_call_the_limit_stopped_is_not_announced(monkeypatch):
    from backend.lean import agent

    monkeypatch.setattr(agent, "Caps", lambda: agent.REPORT_CAPS.__class__(max_steps=1))
    with client(FakeModel([SEARCH])) as c:
        assert "tool_call" not in [e for e, _ in ask(c)]


# ---------------------------------------------------------------- errors


def test_a_model_failure_is_an_error_event_without_internals():
    err = anthropic.APIConnectionError(
        message="secret-host", request=httpx.Request("POST", "https://api.anthropic.com")
    )
    with client(FakeModel([err])) as c:
        events = ask(c)
    assert events[-1][0] == "error" and events[-1][1]["code"] == "no_answer"
    assert "secret-host" not in repr(events)


def test_an_unexpected_failure_is_an_error_event_and_a_log_line_without_internals(caplog):
    with client(FakeModel([SEARCH, RuntimeError("password=hunter2")])) as c:
        events = ask(c, thread_id=THREAD)
        assert [e for e, _ in events] == ["start", "tool_call", "tool_result", "error"]
        assert events[-1][1]["code"] == "internal"
        # the thread is free again and holds nothing of the failed turn
        c.runtime.models["answer"].replies.append(text_reply("A"))
        assert ask(c, "q2", thread_id=THREAD)[-1][0] == "result"
        assert [m.content for m in c.runtime.models["answer"].calls[-1][0][1:]] == ["q2"]
    (record,) = [r for r in caplog.records if r.getMessage() == "api_error"]
    assert record.fields["error"] == "RuntimeError"
    assert "hunter2" not in repr(events) + caplog.text


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"question": ""},
        {"question": "   "},
        {"question": "가" * (QUESTION_MAX_CHARS + 1)},
        {"question": "q", "thread_id": "guessable"},
        {"question": "q", "pipeline": "v1"},  # until v1's work resumes
        {"question": "q", "mode": "essay"},
        {"question": "q", "max_usd": 100},
    ],
)
def test_a_bad_request_is_refused_before_any_model_call(body):
    model = FakeModel([])
    with client(model) as c:
        assert c.post("/ask", json=body).status_code == 422
    assert model.calls == []


# ---------------------------------------------------------------- the covered filings


def filing(rcept_no, company, name, date):
    return Filing(rcept_no, name, date, 2025, "00000000", company, "사업보고서", "FY")


def test_the_covered_filings_are_listed_by_company_newest_first_with_their_dart_links():
    stored = [
        filing("20250311000001", "카카오", "사업보고서 (2024.12)", "2025-03-11"),
        filing("20250311000002", "삼성전자", "사업보고서 (2024.12)", "2025-03-11"),
        filing("20260310000003", "삼성전자", "사업보고서 (2025.12)", "2026-03-10"),
    ]
    with client(FakeModel([]), filings=lambda: stored) as c:
        response = c.get("/filings")
    assert response.status_code == 200
    listed = response.json()
    assert listed[0] == {
        "company": "삼성전자",
        "report": "사업보고서 (2025.12)",
        "date": "2026-03-10",
        "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260310000003",
    }
    assert [(f["company"], f["date"]) for f in listed[1:]] == [
        ("삼성전자", "2025-03-11"),
        ("카카오", "2025-03-11"),
    ]


def preflight(c, origin):
    return c.options(
        "/ask",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )


def test_the_ui_may_call_the_api_from_its_own_origin_and_no_other_site_may(monkeypatch):
    monkeypatch.setenv("API_ALLOWED_ORIGINS", "https://ui.test, http://localhost:3000")
    with client(scripted()) as c:
        assert preflight(c, "https://ui.test").headers["access-control-allow-origin"] == "https://ui.test"
        refused = preflight(c, "https://evil.test")
        assert refused.status_code == 400
        assert "access-control-allow-origin" not in refused.headers


def test_the_ui_can_read_a_refusal_and_how_long_to_wait():
    with client(scripted(), guardrails=Guardrails(rate="1/minute")) as c:
        ui = {"Origin": "http://localhost:3000"}  # allowed with no setting: the UI's own dev server
        c.post("/ask", json={"question": "삼성전자 매출은?"}, headers=ui)
        refused = c.post("/ask", json={"question": "삼성전자 매출은?"}, headers=ui)
    assert refused.status_code == 429
    assert refused.headers["access-control-allow-origin"] == ui["Origin"]
    assert "Retry-After" in refused.headers["access-control-expose-headers"]


def test_each_answer_is_logged_with_its_time_to_the_first_step_but_not_its_text(caplog):
    caplog.set_level(logging.INFO, logger="backend.api.app")
    with client(FakeModel([SEARCH, text_reply("300조원입니다 [p1].")])) as c:
        ask(c, "삼성전자 매출은?")
    (record,) = [r for r in caplog.records if r.getMessage() == "api_answer"]
    assert 0 <= record.fields["first_step_seconds"] <= record.fields["seconds"]
    assert (record.fields["outcome"], record.fields["mode"]) == ("answer", "answer")
    assert "삼성전자" not in repr(record.fields)


# ---------------------------------------------------------------- a real server: disconnects, busy threads


class Gate:
    """Where the agent waits until the test lets it go on."""

    def __init__(self):
        self.started, self.release = threading.Event(), threading.Event()

    def wait(self):
        self.started.set()
        assert self.release.wait(10)


class GatedModel(FakeModel):
    gate: Any = None  # its second call waits here

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        if self.gate and len(self.calls) == 1:
            self.gate.wait()
        return super()._generate(messages, stop, run_manager, **kwargs)


class GatedToolbox(FakeToolbox):
    def __init__(self, gate):
        super().__init__()
        self.gate = gate

    def search_filings(self, *args, **kwargs):
        self.gate.wait()
        return super().search_filings(*args, **kwargs)


@contextmanager
def server(model, **kw):
    r = runtime(model, **kw)

    @contextmanager
    def opened():
        yield r

    s = uvicorn.Server(uvicorn.Config(create_app(opened), port=0, log_level="warning"))
    thread = threading.Thread(target=s.run)
    thread.start()
    try:
        wait_for(lambda: s.started)
        yield f"http://127.0.0.1:{s.servers[0].sockets[0].getsockname()[1]}"
    finally:
        s.should_exit = True
        thread.join(10)


def wait_for(condition, seconds=10.0):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


def scripted(gate=None):
    again = tools_reply(call("search_filings", 2, query="영업이익"))
    model = GatedModel([SEARCH, again, text_reply("A"), text_reply("B")])
    model.gate = gate
    return model


@pytest.mark.parametrize("leaves_during", ["a tool call", "a model call"])
def test_a_client_that_leaves_stops_the_agent_before_its_next_model_call(leaves_during):
    gate, memory = Gate(), new_checkpointer()
    in_tool = leaves_during == "a tool call"
    model = scripted(None if in_tool else gate)
    toolbox = (lambda: GatedToolbox(gate)) if in_tool else FakeToolbox
    made = 1 if in_tool else 2  # model calls made by then, the one in flight included
    with server(model, toolbox=toolbox, memory=memory) as url:
        body = {"question": "q1", "thread_id": THREAD}
        with httpx.stream("POST", f"{url}/ask", json=body) as response:
            assert response.status_code == 200
            assert gate.started.wait(10)
        time.sleep(0.3)  # the server reads the closed connection
        gate.release.set()
        wait_for(lambda: len(model.calls) == made)
        time.sleep(0.3)  # time enough for another call, if one were coming
        assert len(model.calls) == made
        # the thread is free again, and the next question sees nothing of the stopped one
        model.replies[:] = [text_reply("A")]
        events = parse(httpx.post(f"{url}/ask", json={**body, "question": "q2"}).text)
    assert events[-1][0] == "result"
    assert [m.content for m in model.calls[-1][0][1:]] == ["q2"]
    assert FILING_TEXT not in repr(list(memory.list({"configurable": {"thread_id": THREAD}})))


def test_a_second_question_on_a_busy_thread_is_refused_until_the_first_ends():
    gate = Gate()
    with server(scripted(gate)) as url:
        body = {"question": "q1", "thread_id": THREAD}
        with httpx.stream("POST", f"{url}/ask", json=body) as response:
            assert gate.started.wait(10)
            busy = httpx.post(f"{url}/ask", json=body)
            assert (busy.status_code, busy.json()["detail"]["code"]) == (409, "thread_busy")
            gate.release.set()
            assert parse(response.read().decode())[-1][0] == "result"
        assert httpx.post(f"{url}/ask", json=body).status_code == 200
