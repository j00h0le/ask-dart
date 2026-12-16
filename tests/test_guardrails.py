"""The API's guardrails (task L.13): a rate limit per client, a daily cost cap, one JSON log line per
request, and no error text in logs or Langfuse traces. Fake model and tools."""

from __future__ import annotations

import io
import json
import logging
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import HTTPException
from langchain_core.messages import AIMessage
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from backend import tracing
from backend.api import app as api
from backend.api.guardrails import EVERYONE, Guardrails, PostgresUsage, client_key
from backend.api.logs import json_handler
from backend.ingest import store
from backend.lean.agent import cost_usd
from tests.test_api import SEARCH, THREAD, Gate, GatedToolbox, ask, client, parse, scripted, server, wait_for
from tests.test_graph import deps as v1_deps
from tests.test_lean_agent import FakeModel, FakeToolbox, text_reply, usage
from tests.test_memory import Scripted
from tests.test_understand import form

SECRET = "password=hunter2"
ONE_CALL = cost_usd(AIMessage("", usage_metadata=usage()))


def code(response):
    return response.json()["detail"]["code"]


# ---------------------------------------------------------------- the rate limit


def test_a_client_past_its_rate_is_refused_with_when_to_retry():
    model = FakeModel([text_reply("A"), text_reply("B")])
    with client(model, guardrails=Guardrails(rate="2/minute")) as c:
        ask(c), ask(c)
        refused = c.post("/ask", json={"question": "q"})
    assert (refused.status_code, code(refused)) == (429, "rate_limit")
    assert 0 < int(refused.headers["retry-after"]) <= 60
    assert len(model.calls) == 2


def test_each_client_has_its_own_rate_and_a_bad_request_uses_none_of_it():
    g = Guardrails(rate="1/minute")
    g.admit("1.1.1.1")
    g.admit("2.2.2.2")
    with client(FakeModel([text_reply("A")]), guardrails=Guardrails(rate="1/minute")) as c:
        assert c.post("/ask", json={"question": ""}).status_code == 422
        assert ask(c)[-1][0] == "result"


def test_many_addresses_at_once_share_one_rate_so_a_burst_cant_outrun_the_daily_cap():
    """The cap sees a question's cost only as its calls end: a burst would all get in before the first."""
    g = Guardrails()
    for n in range(EVERYONE.amount):
        g.admit(f"10.0.0.{n}")
    with pytest.raises(HTTPException) as refused:
        g.admit("10.0.1.1")
    assert refused.value.detail["code"] == "rate_limit"


def test_an_ipv6_client_is_its_network_since_it_can_change_address_within_it():
    assert client_key("2001:db8:1:2::1") == client_key("2001:db8:1:2:ffff::9")
    assert client_key("2001:db8:1:2::1") != client_key("2001:db8:1:3::1")
    assert client_key("10.0.0.1") != client_key("10.0.0.2")
    assert client_key("testclient") == "testclient"


def test_an_ipv4_client_written_as_ipv6_is_its_ipv4_address():
    assert client_key("::ffff:10.0.0.1") == client_key("10.0.0.1")
    assert client_key("::ffff:10.0.0.1") != client_key("::ffff:10.0.0.2")


# ---------------------------------------------------------------- the daily cost cap


def test_the_day_is_refused_once_its_spend_reaches_the_cap_and_opens_again_at_midnight_in_korea():
    now = [datetime(2026, 12, 7, 14, 59, tzinfo=UTC)]  # 23:59 in Korea
    g = Guardrails(daily_usd=0.001, now=lambda: now[0])
    with client(FakeModel([text_reply("A"), text_reply("B")]), guardrails=g) as c:
        ask(c)
        refused = c.post("/ask", json={"question": "q"})
        assert (refused.status_code, code(refused)) == (429, "daily_limit")
        assert int(refused.headers["retry-after"]) == 60
        now[0] += timedelta(minutes=1)
        assert ask(c)[-1][0] == "result"


def test_a_client_that_leaves_still_pays_for_the_calls_it_caused():
    gate, g = Gate(), Guardrails()
    model = scripted()
    with server(model, toolbox=lambda: GatedToolbox(gate), guardrails=g) as url:
        with httpx.stream("POST", f"{url}/ask", json={"question": "q", "thread_id": THREAD}):
            assert gate.started.wait(10)
        gate.release.set()
        wait_for(lambda: g.spent_usd > 0)
    assert g.spent_usd == pytest.approx(ONE_CALL)


def test_a_turn_that_fails_is_charged_too():
    g = Guardrails()
    with client(FakeModel([SEARCH, RuntimeError("boom")]), guardrails=g) as c:
        assert ask(c)[-1][0] == "error"
    assert g.spent_usd == pytest.approx(ONE_CALL)


def test_the_limits_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("API_RATE_LIMIT", "1/hour")
    monkeypatch.setenv("API_DAILY_USD", "7.5")
    g = Guardrails.from_env()
    assert g.daily_usd == 7.5
    g.admit("a")
    with pytest.raises(HTTPException):
        g.admit("a")
    for name, bad in (("API_DAILY_USD", "0"), ("API_DAILY_USD", "nan"), ("API_RATE_LIMIT", "lots")):
        monkeypatch.setenv("API_DAILY_USD", "1")
        monkeypatch.setenv("API_RATE_LIMIT", "1/hour")
        monkeypatch.setenv(name, bad)
        with pytest.raises(ValueError):
            Guardrails.from_env()


def test_the_api_can_only_take_a_question_list_the_filings_and_say_it_is_up():
    with client(FakeModel([])) as c:
        paths = c.get("/openapi.json").json()["paths"]
    assert {p: list(ops) for p, ops in paths.items()} == {
        "/ask": ["post"],
        "/filings": ["get"],
        "/health": ["get"],
    }


def test_the_health_check_is_never_rate_limited_and_stays_out_of_the_logs(lines):
    with client(FakeModel([]), guardrails=Guardrails(rate="1/day")) as c:
        replies = [c.get("/health") for _ in range(3)]
        c.post("/health")
    assert [(r.status_code, r.json()) for r in replies] == [(200, {"status": "ok"})] * 3
    # a probe every few seconds would bury the real requests; one that fails is still logged
    assert [line["status"] for line in lines() if line["event"] == "api_request"] == [405]


# ---------------------------------------------------------------- shared by every copy of the API


class RecordingPool:
    """Stands in for the database: what is sent to it, and the answer to a sum."""

    def __init__(self, conninfo="postgresql://u:secret@db/one", answer=None):
        self.conninfo, self.answer, self.sent = conninfo, answer, []

    @contextmanager
    def connection(self):
        yield self

    def execute(self, query, params):
        self.sent.append((query, params))
        return self

    def fetchone(self):
        return self.answer if "sum(" in self.sent[-1][0] else None


def test_an_address_never_reaches_the_database_and_its_hash_needs_the_databases_secret():
    def sent(pool):
        Guardrails("5/day", usage=PostgresUsage(pool)).admit("10.0.0.1")
        return pool.sent

    def hashes(sent):
        return {v for _, params in sent for v in params if isinstance(v, str)}

    one, again, other = (sent(RecordingPool(f"postgresql://u:{s}@db/one")) for s in ("a", "a", "b"))
    assert "10.0.0.1" not in repr(one)
    assert len(hashes(one)) == 1 and hashes(one) == hashes(again) != hashes(other)


def test_a_database_total_past_the_cap_refuses_and_records_no_question():
    pool = RecordingPool(answer=(5.0,))
    g = Guardrails("5/day", daily_usd=3.0, usage=PostgresUsage(pool))
    g.charge(0.5)
    with pytest.raises(HTTPException) as refused:
        g.admit("10.0.0.1")
    assert refused.value.detail["code"] == "daily_limit"
    assert [params[1] for q, params in pool.sent if q.startswith("insert")] == [0.5]  # the charge


@pytest.fixture
def copies():
    """Two copies of the API, each with its own connections to one database; a far-off day, so real use
    of the local database isn't counted (asking clears its old rows, as a real question does)."""
    now = [datetime(2101, 1, 2, 3, 0, tzinfo=UTC)]
    clear = "delete from public.api_usage where at > '2100-01-01'"
    with store.open_pool() as one, store.open_pool() as two:
        with one.connection() as conn:
            conn.execute(clear)
        limits = ("2/minute; 3/day", 1.0, lambda: now[0])
        yield now, one, [Guardrails(*limits, PostgresUsage(pool)) for pool in (one, two)]
        with one.connection() as conn:
            conn.execute(clear)


@pytest.mark.integration
def test_copies_share_one_rate_and_a_refused_question_counts_for_nothing(copies):
    now, _, (a, b) = copies
    a.admit("10.0.0.1")
    now[0] += timedelta(seconds=20)
    b.admit("10.0.0.1")
    with pytest.raises(HTTPException) as refused:
        a.admit("10.0.0.1")
    assert refused.value.headers == {"Retry-After": "40"}  # when the first question is a minute old
    b.admit("10.0.0.2")
    now[0] += timedelta(minutes=1)
    a.admit("10.0.0.1")  # its third of the day: the refused one wasn't counted
    now[0] += timedelta(minutes=2)
    with pytest.raises(HTTPException):
        b.admit("10.0.0.1")


@pytest.mark.integration
def test_copies_share_the_rate_for_everyone(copies):
    _, _, (one, other) = copies
    for n in range(EVERYONE.amount):
        (one if n % 2 else other).admit(f"10.0.0.{n}")
    with pytest.raises(HTTPException):
        one.admit("10.0.1.1")


@pytest.mark.integration
def test_copies_share_one_daily_budget(copies):
    now, _, (a, b) = copies
    a.charge(0.6)
    b.charge(0.6)
    assert a.spent_usd == b.spent_usd == pytest.approx(1.2)
    with pytest.raises(HTTPException) as refused:
        a.admit("10.0.0.1")
    assert refused.value.detail["code"] == "daily_limit"
    now[0] += timedelta(days=1)
    a.admit("10.0.0.1")


@pytest.mark.integration
def test_no_address_is_stored_and_the_next_day_the_rows_are_deleted(copies):
    now, pool, _ = copies
    g = Guardrails("5/day", 1.0, lambda: now[0], PostgresUsage(pool))

    def rows():
        with pool.connection() as conn:
            return conn.execute("select * from public.api_usage where at > '2100-01-01'").fetchall()

    g.admit("10.0.0.1")
    assert len(rows()) == 1 and "10.0.0.1" not in repr(rows())
    now[0] += timedelta(days=1, seconds=1)
    g.admit("10.0.0.2")
    assert len(rows()) == 1


# ---------------------------------------------------------------- logs


@pytest.fixture
def lines():
    """The API's JSON log lines, as written."""
    out = io.StringIO()
    handler, root = json_handler(out), logging.getLogger()
    level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    yield lambda: [json.loads(line) for line in out.getvalue().splitlines()]
    root.removeHandler(handler)
    root.setLevel(level)


class BrokenToolbox(FakeToolbox):
    def search_filings(self, *args, **kwargs):
        raise RuntimeError(SECRET)


def test_every_line_of_a_request_carries_its_id_and_one_line_sums_it_up(lines):
    with client(FakeModel([SEARCH, text_reply("300조원입니다 [p1].")])) as c:
        response = c.post("/ask", json={"question": "삼성전자 매출은?"})
        c.post("/ask", json={"question": ""})
    request_id = parse(response.text)[0][1]["request_id"]
    assert response.headers["x-request-id"] == request_id
    done, refused = (line for line in lines() if line["event"] == "api_request")
    assert (done["request_id"], done["status"], done["path"]) == (request_id, 200, "/ask")
    assert (refused["status"], refused["request_id"] != request_id) == (422, True)
    mine = [line for line in lines() if line.get("request_id") == request_id]
    # the agent's own lines too, though its steps run in other threads
    assert {"lean_tool", "api_answer", "api_request"} <= {line["event"] for line in mine}
    assert "삼성전자" not in json.dumps(lines(), ensure_ascii=False)


def test_an_error_is_reported_by_type_and_place_never_by_its_text(lines):
    with client(FakeModel([SEARCH, RuntimeError(SECRET)]), toolbox=BrokenToolbox) as c:
        events = ask(c)
    assert events[-1][0] == "error"
    errors = [line for line in lines() if line["level"] == "error"]
    assert {line["event"] for line in errors} == {"lean_tool_error", "api_error"}
    assert all(line["error"] == "RuntimeError" and ".py:" in line["at"] for line in errors)
    assert all(line["request_id"] == events[0][1]["request_id"] for line in errors)
    assert SECRET not in json.dumps(lines()) + repr(events)


# ---------------------------------------------------------------- traces


@pytest.fixture
def spans(monkeypatch):
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "true")
    key = f"pk-lf-test-{uuid.uuid4().hex}"  # one client per key in the SDK: a fresh one each test
    exporter, provider = InMemorySpanExporter(), TracerProvider()
    made = tracing.make_client(
        public_key=key,
        secret_key="sk-lf-test",
        base_url="http://127.0.0.1:9",  # never reached: the exporter is in memory
        span_exporter=exporter,
        tracer_provider=provider,
    )
    monkeypatch.setattr(tracing, "client", lambda: made)
    real = tracing._callback_handler
    monkeypatch.setattr(tracing, "_callback_handler", lambda: real(public_key=key))

    def finished():
        provider.force_flush()
        return exporter.get_finished_spans()

    return finished


def test_a_question_is_one_trace_in_its_threads_session_with_its_pipeline(spans):
    with client(FakeModel([SEARCH, text_reply("300조원입니다 [p1].")])) as c:
        ask(c, thread_id=THREAD)
    found = spans()
    assert len({s.context.trace_id for s in found}) == 1
    assert {s.attributes["session.id"] for s in found} == {THREAD}
    (root,) = [s for s in found if s.parent is None]
    assert set(root.attributes["langfuse.trace.tags"]) == {"v2", "answer"}


def test_a_v1_question_is_one_trace_too_named_as_v1s(spans):
    with client(FakeModel([]), v1=v1_deps(Scripted(form()))) as c:
        ask(c, "삼성전자의 2025년 매출액은?", thread_id=THREAD, pipeline="v1")
    found = spans()
    assert len({s.context.trace_id for s in found}) == 1 and len(found) > 4
    assert {s.attributes["session.id"] for s in found} == {THREAD}
    (root,) = [s for s in found if s.parent is None]
    assert set(root.attributes["langfuse.trace.tags"]) == {"v1", "answer"}


def test_a_trace_names_an_errors_type_never_its_text(spans):
    with client(FakeModel([SEARCH, RuntimeError(SECRET)]), toolbox=BrokenToolbox) as c:
        ask(c)
    found = spans()
    assert SECRET not in repr([(dict(s.attributes), s.status.description, s.events) for s in found])
    failed = [s for s in found if s.attributes.get("langfuse.observation.level") == "ERROR"]
    assert failed
    assert any(s.attributes["langfuse.observation.status_message"] == "RuntimeError" for s in failed)


def test_the_api_does_not_start_with_tracing_asked_for_but_not_working(monkeypatch):
    monkeypatch.setattr(tracing, "enabled", lambda: True)
    monkeypatch.setattr(tracing, "client", lambda: None)
    with pytest.raises(RuntimeError, match="LANGFUSE"):
        api.check_tracing()
