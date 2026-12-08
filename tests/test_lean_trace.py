"""The retrieval trace (task U.7): what each filing search reports while it runs. Fakes only."""

from __future__ import annotations

import threading

import pytest

from backend.lean.agent import Result, Step, stream_answer
from backend.lean.trace import SearchTrace
from backend.search.hybrid import HybridHit, HybridHits
from tests.test_api import ask, client
from tests.test_lean_agent import FakeModel, call, text_reply, tools_reply
from tests.test_lean_tools import Search, box, passage
from tests.test_retrieve import Reranker


def hybrid(n, dense, bm25):
    return HybridHit(**vars(passage(n)) | {"keyword_rank": bm25, "vector_rank": dense})


class Hybrid:
    """Two fused passages, as the live search returns them."""

    def __init__(self, vector_error=None):
        self.vector_error = vector_error

    def __call__(self, query, filters, k):
        hits = HybridHits([hybrid(1, 1, 2), hybrid(2, 9, None)])
        hits.stages = {"dense": (100, 30.0), "bm25": (40, 9.0), "fusion": (2, 0.5)}
        hits.vector_error = self.vector_error
        return hits


def traces(query="매출", search=None, reranker=None, **args):
    seen: list[SearchTrace] = []
    b = box(search=search or Hybrid(), reranker=reranker or Reranker(scores={1: 0.2, 2: 0.9}))
    b.on_search = seen.append
    b.search_filings(query, **args)
    return seen


def statuses(trace):
    return [s.status for s in trace.stages]


def test_a_search_reports_its_start_its_candidates_and_its_reranked_passages():
    first, second, last = traces(company="삼성전자", year=2025)

    assert statuses(first) == ["running", "running", "running", "waiting"]
    assert [(s.name, s.k) for s in first.stages] == [
        ("dense", 100),
        ("bm25", 100),
        ("fusion", 50),
        ("rerank", 8),
    ]
    assert (first.query, first.filters) == ("매출", {"company": "삼성전자", "year": "2025"})
    assert statuses(second) == ["done", "done", "done", "running"] and second.passages == ()
    assert [s.found for s in second.stages] == [100, 40, 2, None]
    assert statuses(last) == ["done"] * 4 and last.stages[3].found == 2
    assert [(p.dense, p.bm25, p.fusion, p.score) for p in last.passages] == [
        (9, None, 2, 0.9),
        (1, 2, 1, 0.2),
    ]
    assert {t.number for t in (first, second, last)} == {1}


def test_the_settings_shown_are_the_ones_search_uses():
    details = " | ".join(s.detail for s in traces()[0].stages)

    for setting in ("bge-m3", "1024-d", "k1 = 1.5", "b = 0.75", "k = 40", "2 : 1"):
        assert setting in details


def test_a_widened_search_is_a_second_search_and_the_first_ends_with_nothing_to_rerank():
    s = Search(when=lambda f: not f.fiscal_years)
    seen = traces(search=s, company="삼성전자", year=2019)

    assert [t.number for t in seen] == [1, 1, 2, 2, 2]
    assert statuses(seen[1])[3] == "skipped" and not seen[1].widened
    assert seen[2].widened and seen[2].filters == {"company": "삼성전자"}


def test_a_failed_layer_is_marked_and_the_search_goes_on():
    assert statuses(traces(search=Hybrid(vector_error="secret"))[-1]) == ["failed", "done", "done", "done"]
    down = traces(reranker=Reranker(error=ValueError("secret")))[-1]
    assert statuses(down)[3] == "failed" and [p.score for p in down.passages] == [None, None]
    assert "secret" not in repr(down)


def test_a_search_that_breaks_never_stays_running():
    def broken(*args):
        raise RuntimeError("secret")

    seen: list[SearchTrace] = []
    b = box(search=broken)
    b.on_search = seen.append
    with pytest.raises(RuntimeError):
        b.search_filings("매출")
    assert statuses(seen[-1]) == ["failed", "failed", "failed", "skipped"]


SEARCH = tools_reply(call("search_filings", 1, query="매출"))


def test_the_agent_streams_a_search_between_its_call_and_its_result():
    model = FakeModel([SEARCH, text_reply("답")])
    items = list(stream_answer("매출은?", model=model, toolbox=box(search=Hybrid())))

    kinds = [i.kind if isinstance(i, Step) else type(i).__name__ for i in items]
    assert kinds == ["call", *["SearchTrace"] * 3, "result", "writing", "Result"]
    assert isinstance(items[-1], Result)


def test_a_search_reaches_the_agents_stream_before_it_has_finished():
    """Each state is sent as it happens: the reranker waits here until the stream has shown it running."""
    shown = threading.Event()

    class Waiting(Reranker):
        def score(self, query, documents):
            assert shown.wait(5), "the trace was held back until the tool ended"
            return super().score(query, documents)

    model = FakeModel([SEARCH, text_reply("답")])
    for item in stream_answer("매출은?", model=model, toolbox=box(search=Hybrid(), reranker=Waiting())):
        if isinstance(item, SearchTrace) and item.stages[3].status == "running":
            shown.set()
    assert isinstance(item, Result) and item.trace[0].ok


def test_the_api_sends_each_state_of_a_search_without_filing_text():
    with client(FakeModel([SEARCH, text_reply("답")]), toolbox=lambda: box(search=Hybrid())) as c:
        sent = [data for name, data in ask(c) if name == "search"]

    assert len(sent) == 3 and sent[-1]["type"] == "search"
    assert sent[-1]["passages"][0] == {
        "company": "삼성전자",
        "report": "사업보고서 (2025.12)",
        "section": "II. 사업의 내용 > 1. 사업의 개요",
        "dense": 1,
        "bm25": 2,
        "fusion": 1,
        "score": 0.9,
        "dropped": False,
    }
    assert "content" not in repr(sent)
