"""The API (task L.12): one question in, the agent's steps as server-sent events, then one `result` or
`error`. Fake model and tools; the disconnect test runs a real server on a local port."""

from __future__ import annotations

import io
import itertools
import json
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import replace
from typing import Any

import anthropic
import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from backend.agent.understand import QueryForm
from backend.api.app import Runtime, create_app
from backend.api.events import QUESTION_MAX_CHARS
from backend.api.guardrails import Guardrails
from backend.api.logs import json_handler
from backend.ingest.dart_client import Filing
from backend.llm.call import MIN_TRY_S, BadRequest
from backend.memory.checkpointer import new_checkpointer
from backend.search.hybrid import HybridHit, HybridHits
from tests.test_generate import REV_ID
from tests.test_graph import PASSAGE_ID
from tests.test_graph import deps as v1_deps
from tests.test_lean_agent import FILING_TEXT, FakeModel, FakeToolbox, call, text_reply, tools_reply
from tests.test_lean_report import FETCH, NOTES, Box, ReportModel, draft
from tests.test_memory import CHOICE, CLARIFY, Scripted, _ask_form
from tests.test_retrieve import Reranker, Search
from tests.test_understand import form

SEARCH = tools_reply(call("search_filings", 1, query="매출"))
THREAD = str(uuid.uuid4())


def runtime(
    model, toolbox=FakeToolbox, memory=None, guardrails=None, filings=list, v1=None, ready=lambda: None
):
    memory = memory or new_checkpointer()
    return Runtime(
        models={"answer": model, "report": model},
        toolbox=toolbox,
        v1=replace(v1 or v1_deps(Scripted()), memory=memory),
        memory=memory,
        guardrails=guardrails or Guardrails(rate="1000/minute"),
        filings=filings,
        ready=ready,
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
        {"question": "q", "pipeline": "v3"},
        {"question": "q", "pipeline": "v1", "mode": "report"},  # reports are v2's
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


# ---------------------------------------------------------------- v1 (task L.16)

V1 = {"pipeline": "v1"}
V1_QUESTION = "삼성전자의 2025년 매출액은?"
LG_CHEM = form(standalone_question="LG화학 매출 알려줘", companies=["LG화학"], period_words=[])


def names(events):
    return [f"search {data['number']}" if e == "search" else data.get("name", e) for e, data in events]


def test_v1_streams_its_four_stages_then_the_same_result_as_v2():
    with client(FakeModel([]), v1=v1_deps(Scripted(form()))) as c:
        events = ask(c, V1_QUESTION, thread_id=THREAD, **V1)
    assert names(events) == ["start", "understand", "search", "search 1", "write", "check", "result"]
    assert events[1] == ("stage", {"type": "stage", "name": "understand"})
    assert (events[0][1]["pipeline"], events[0][1]["thread_id"]) == ("v1", THREAD)
    result = events[-1][1]
    assert result["outcome"] == "answer"
    assert result["answer"].startswith(
        f"삼성전자의 2025년 연결 매출액은 300조원입니다.[{REV_ID}] "
        f"본문에 따르면 반도체가 주력입니다.[{PASSAGE_ID}]"
    )
    assert "출처:" not in result["answer"]  # the sources are their own field
    figure, passage = result["sources"]
    assert (figure["id"], figure["kind"], figure["company"]) == (REV_ID, "figure", "삼성전자")
    assert (figure["value"], figure["basis"], figure["period"]) == ("300조원", "연결", "2025FY")
    assert figure["url"].startswith("https://dart.fss.or.kr/")
    assert (passage["id"], passage["kind"]) == (PASSAGE_ID, "passage")
    assert passage["text"] == "[h1]\nc1" and passage["report"] and passage["section"]
    assert (result["report"], result["stop"], result["cut"], result["steps"]) == (None, None, 0, 4)
    assert result["usd"] > 0


class HybridSearch:
    """Each query finds chunks 1 and 2, ranked by `ranks[query number]`: (chunk, dense, bm25), best first."""

    def __init__(self, ranks, vector_error=None):
        self.ranks, self.vector_error, self.calls = ranks, vector_error, 0

    def __call__(self, query, filters, k):
        ranked = self.ranks[self.calls % len(self.ranks)]
        self.calls += 1
        chunks = {h.chunk_index: h for h in Search()(query, filters, k)}
        hits = HybridHits(
            HybridHit(**vars(chunks[n]) | {"vector_rank": dense, "keyword_rank": bm25})
            for n, dense, bm25 in ranked
        )
        hits.stages = {"dense": (100, 30.0), "bm25": (40, 9.0), "fusion": (len(hits), 0.5)}
        hits.vector_error = self.vector_error
        return hits


TWO_QUERIES = [[(1, 1, 8), (2, 9, None)], [(2, 2, 3), (1, 7, 5)]]


def v1_searches(question=V1_QUESTION, asked=None, **deps):
    asked = asked or form(queries=["매출 현황"])
    with client(FakeModel([]), v1=v1_deps(Scripted(asked), **deps)) as c:
        return [data for e, data in ask(c, question, **V1) if e == "search"]


def test_a_search_of_v1s_reports_its_merged_queries_and_the_passages_under_the_cutoff():
    (sent,) = v1_searches(search=HybridSearch(TWO_QUERIES), reranker=Reranker({1: 0.01, 2: 0.95}))

    assert sent["number"] == 1 and sent["queries"] == ["매출 현황"] and sent["query"] not in sent["queries"]
    assert sent["filters"] == {"company": "삼성전자", "period": "2025FY"}
    assert [(s["name"], s["k"], s["queries"], s["found"], s["ms"]) for s in sent["stages"][:3]] == [
        ("dense", 100, 2, 200, 60.0),
        ("bm25", 100, 2, 80, 18.0),
        ("fusion", 100, 2, 4, 1.0),
    ]
    merge, rerank = sent["stages"][3:]
    assert (merge["name"], merge["k"], merge["found"]) == ("merge", 50, 2) and "k = 60" in merge["detail"]
    assert (rerank["name"], rerank["k"], rerank["found"]) == ("rerank", 5, 1) and "cutoff" in rerank["detail"]
    assert {s["status"] for s in sent["stages"]} == {"done"}
    # the best rank any query gave it, then its rank in the merged pool
    assert [(p["dense"], p["bm25"], p["score"], p["dropped"]) for p in sent["passages"]] == [
        (2, 3, 0.95, False),
        (1, 5, 0.01, True),
    ]
    assert sorted(p["fusion"] for p in sent["passages"]) == [1, 2]
    assert "content" not in repr(sent)


def test_v1_reports_one_search_per_company():
    both = form(
        standalone_question="삼성전자와 SK하이닉스의 2025년 매출액은?", companies=["삼성전자", "SK하이닉스"]
    )
    sent = v1_searches("삼성전자와 SK하이닉스의 2025년 매출액은?", both, search=HybridSearch(TWO_QUERIES))

    assert [(s["number"], s["filters"]["company"]) for s in sent] == [(1, "삼성전자"), (2, "SK하이닉스")]
    assert [s["stages"][0]["found"] for s in sent] == [200, 200]  # each counts only its own queries


def test_a_failed_layer_of_v1s_search_is_marked_without_its_error():
    (no_dense,) = v1_searches(search=HybridSearch(TWO_QUERIES, vector_error="secret"))
    assert [s["status"] for s in no_dense["stages"]] == ["failed", "done", "done", "done", "done"]
    (unranked,) = v1_searches(reranker=Reranker(error=ValueError("secret")))
    assert unranked["stages"][-1]["status"] == "failed"
    assert {(p["score"], p["dropped"]) for p in unranked["passages"]} == {(None, False)}
    assert "secret" not in repr((no_dense, unranked))


def test_a_search_of_v1s_that_finds_nothing_has_nothing_to_rerank():
    (sent,) = v1_searches(search=Search(default=()))
    assert sent["stages"][-1]["status"] == "skipped" and sent["passages"] == []


def test_a_calculation_of_v1s_is_cited_with_the_figures_behind_it():
    from backend.api.v1 import from_result
    from tests import test_generate as g

    evidence = g.evidence()
    claim = ("삼성전자의 2025년 영업이익률은 [[c1]]입니다.", [])
    margin = ("c1", "ratio", [g.OI_ID, g.REV_ID], None)
    answer = g.assemble(g.draft([claim], [margin]), evidence, language="ko")
    final = from_result(v1_result(answer=answer, evidence=evidence))
    calc = next(s for s in final.sources if s.kind == "calc")
    inputs = evidence.registry[calc.id].inputs
    assert (
        calc.url is None and calc.value and calc.text.startswith("formula: ") and "\ninputs:\n" in calc.text
    )
    assert inputs and {s.id for s in final.sources} >= set(inputs)
    assert all(f"[{s.id}]" in final.answer for s in final.sources)


def v1_result(**fields):
    from backend.agent.graph import Result

    return Result("answer", "", spend={"spent_usd": 0.01}, **fields)


def test_v1_asks_back_with_choices_and_the_reply_resumes_it():
    p = Scripted(_ask_form(), LG_CHEM)
    with client(FakeModel([]), v1=v1_deps(p)) as c:
        asked = ask(c, CLARIFY.question, **V1)
        assert names(asked) == ["start", "understand", "result"]
        result = asked[-1][1]
        assert (result["outcome"], set(result["candidates"])) == ("clarify", set(CLARIFY.clarify_options))
        assert result["answer"] and "\n- " not in result["answer"]  # the choices are `candidates`
        resumed = ask(c, CHOICE.question, thread_id=asked[0][1]["thread_id"], **V1)
    assert names(resumed) == ["start", "understand", "search", "search 1", "write", "check", "result"]
    assert resumed[-1][1]["steps"] == 4
    assert CLARIFY.question in p.sent[1]


def test_a_reply_that_is_still_unclear_counts_only_its_own_stage():
    with client(FakeModel([]), v1=v1_deps(Scripted(_ask_form(), _ask_form()))) as c:
        ask(c, CLARIFY.question, thread_id=THREAD, **V1)
        again = ask(c, "LG 거", thread_id=THREAD, **V1)
    assert (again[-1][1]["outcome"], again[-1][1]["steps"]) == ("clarify", 1)


def test_v1_refuses_what_the_filings_do_not_cover():
    out = form(standalone_question="주가 전망은?", intent="out_of_scope", out_of_scope_reason="전망")
    with client(FakeModel([]), v1=v1_deps(Scripted(out))) as c:
        events = ask(c, "삼성전자 주가 전망은?", **V1)
    assert names(events) == ["start", "understand", "result"]
    assert (events[-1][1]["outcome"], events[-1][1]["sources"]) == ("refuse", [])
    assert events[-1][1]["answer"]


def test_the_same_thread_id_is_another_conversation_in_each_pipeline():
    model, p = FakeModel([text_reply("A"), text_reply("B")]), Scripted(form())
    with client(model, v1=v1_deps(p)) as c:
        ask(c, "q1", thread_id=THREAD)
        ask(c, V1_QUESTION, thread_id=THREAD, **V1)
        ask(c, "q2", thread_id=THREAD)
    assert "<history>" not in p.sent[0]
    assert [m.content for m in model.calls[-1][0][1:]] == ["q1", "A", "q2"]


def test_the_rate_limit_and_the_daily_cap_cover_both_pipelines_together():
    with client(FakeModel([text_reply("A")]), guardrails=Guardrails(rate="1/minute")) as c:
        ask(c)
        assert c.post("/ask", json={"question": "q", **V1}).status_code == 429
    g = Guardrails(rate="1000/minute", daily_usd=0.0001)
    with client(FakeModel([]), guardrails=g, v1=v1_deps(Scripted(form()))) as c:
        usd = ask(c, V1_QUESTION, **V1)[-1][1]["usd"]
        assert g.spent_usd == pytest.approx(usd, abs=1e-5)
        refused = c.post("/ask", json={"question": "q"})
    assert (refused.status_code, refused.json()["detail"]["code"]) == (429, "daily_limit")


SECRET = "password=hunter2"


@pytest.mark.parametrize(
    ("error", "code"), [(BadRequest(SECRET), "no_answer"), (RuntimeError(SECRET), "internal")]
)
def test_a_v1_failure_is_charged_and_names_no_internals(error, code, caplog):
    class FailsAtWriting(Scripted):
        def complete(self, spec, system, user, schema, timeout):
            if schema is not QueryForm:
                raise error
            return super().complete(spec, system, user, schema, timeout)

    out = io.StringIO()
    handler = json_handler(out)
    logging.getLogger().addHandler(handler)
    caplog.set_level(logging.INFO)
    g = Guardrails(rate="1000/minute")
    try:
        with client(FakeModel([]), guardrails=g, v1=v1_deps(FailsAtWriting(form()))) as c:
            events = ask(c, V1_QUESTION, **V1)
    finally:
        logging.getLogger().removeHandler(handler)
    assert names(events) == ["start", "understand", "search", "search 1", "write", "error"]
    assert events[-1][1]["code"] == code
    assert g.spent_usd > 0
    lines = [json.loads(line) for line in out.getvalue().splitlines()]
    assert "hunter2" not in repr(events) + out.getvalue() and "삼성전자" not in out.getvalue()
    (failed,) = [line for line in lines if line["event"] == "question_failed"]
    assert failed["request_id"] == events[0][1]["request_id"]  # though it ran in v1's own thread
    (answered,) = [line for line in lines if line["event"] == "api_answer"]
    assert (answered["pipeline"], answered["outcome"]) == ("v1", "error") and answered["usd"] > 0


def test_a_call_that_ends_after_v1s_time_cap_is_charged_too():
    from backend.agent.graph import answer_question

    g, p = Guardrails(), Scripted(form())
    p.delay = MIN_TRY_S + 0.5
    cap = MIN_TRY_S + 0.2  # room for the call to start, not to end
    late = answer_question(V1_QUESTION, deps=v1_deps(p), max_seconds=cap, on_spend=g.charge)
    assert late.reason == "time_cap" and g.spent_usd == 0
    wait_for(lambda: g.spent_usd > 0)


def test_v1_begins_no_stage_before_the_one_is_read_whatever_searches_came_between():
    from backend.api import v1

    p = Scripted(form())
    deps = replace(v1_deps(p), memory=new_checkpointer())
    stream = v1.stream_answer(V1_QUESTION, deps=deps, thread_id=THREAD, on_spend=lambda usd: None)
    with closing(stream):  # the client leaves
        read = [getattr(item, "name", "a search") for item in itertools.islice(stream, 4)]
        time.sleep(0.3)  # time enough for the writing call, if it didn't wait
    time.sleep(0.3)
    assert read == ["understand", "search", "a search", "write"]
    assert p.schemas == [QueryForm]


def test_a_client_that_leaves_stops_v1_before_its_next_stage():
    gate = Gate()

    class GatedSearch(Search):
        def __call__(self, *args):
            gate.wait()
            return super().__call__(*args)

    p = Scripted(form(), form())
    memory, g = new_checkpointer(), Guardrails(rate="1000/minute")
    v1 = v1_deps(p, search=GatedSearch())
    with server(FakeModel([]), v1=v1, memory=memory, guardrails=g) as url:
        body = {"question": V1_QUESTION, "thread_id": THREAD, **V1}
        with httpx.stream("POST", f"{url}/ask", json=body) as response:
            assert response.status_code == 200
            assert gate.started.wait(10)
            assert httpx.post(f"{url}/ask", json=body).status_code == 409
        time.sleep(0.3)  # the server reads the closed connection
        gate.release.set()
        time.sleep(0.5)  # time enough for the writing call, if one were coming
        assert p.schemas == [QueryForm]
        assert g.spent_usd > 0
        assert memory.get_tuple({"configurable": {"thread_id": f"v1:{THREAD}"}}) is None
        assert parse(httpx.post(f"{url}/ask", json=body).text)[-1][0] == "result"  # the thread is free


# ---------------------------------------------------------------- while the search model loads (ADR 0082)


@pytest.mark.parametrize("pipeline", ["v1", "v2"])
def test_the_api_serves_while_the_model_loads_and_a_question_waits_for_it(pipeline):
    loaded, waiting = threading.Event(), threading.Event()

    def ready():
        waiting.set()
        assert loaded.wait(10)

    model, provider = FakeModel([text_reply("답")]), Scripted(form())
    with client(model, v1=v1_deps(provider), ready=ready) as c, ThreadPoolExecutor(1) as pool:
        question = pool.submit(ask, c, V1_QUESTION, pipeline=pipeline)
        assert waiting.wait(10)
        assert c.get("/health").status_code == 200
        assert c.get("/filings").status_code == 200
        assert not question.done()
        assert not model.calls
        loaded.set()
        assert question.result(10)[-1][0] == "result"


def test_a_model_that_could_not_load_is_an_error_event_without_internals():
    def ready():
        raise OSError("no weights in /models")

    with client(FakeModel([]), ready=ready) as c:
        events = ask(c)
    assert [name for name, _ in events] == ["start", "error"]
    assert "weights" not in json.dumps(events)
