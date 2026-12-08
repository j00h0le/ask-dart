"""The reranker module (task 5.2): reordering, the cutoff split, the fallback, and Voyage's request and
response handling, with a fake scorer and a stand-in HTTP transport (no network)."""

from __future__ import annotations

import json
import logging

import httpx
import pytest

from backend.search import rerank
from backend.search.rerank import Scored, VoyageReranker
from tests.test_hybrid import hit


class FakeReranker:
    """Scores each passage by a lookup on its content; records what it was sent."""

    id = "fake/scorer"

    def __init__(self, scores: dict[str, float] | None = None, error: Exception | None = None):
        self.scores = scores or {}
        self.error = error
        self.calls: list[tuple[str, list[str]]] = []

    def score(self, query, documents):
        self.calls.append((query, list(documents)))
        if self.error:
            raise self.error
        return Scored([self.scores[d.split("\n", 1)[1]] for d in documents], model="fake-1", total_tokens=42)


def pool(*contents: str):
    from dataclasses import replace

    return [replace(hit(i), content=c, header=f"[h{i}]") for i, c in enumerate(contents)]


def test_hits_are_reordered_by_score_and_keep_their_pool_rank():
    scorer = FakeReranker({"개요": 0.2, "표": 0.9, "주석": 0.5})

    out = rerank.rerank("매출액은?", pool("개요", "표", "주석"), k=3, reranker=scorer)

    assert [h.hit.content for h in out.hits] == ["표", "주석", "개요"]
    assert [(h.rank, h.pool_rank, h.score) for h in out.hits] == [(1, 2, 0.9), (2, 3, 0.5), (3, 1, 0.2)]
    assert (out.fallback, out.error, out.model, out.total_tokens) == (False, None, "fake-1", 42)
    assert out.below_cutoff == []


def test_the_reranker_reads_header_and_content_and_the_question_text():
    scorer = FakeReranker({"표": 0.9})

    rerank.rerank("매출액은?", pool("표"), k=1, reranker=scorer)

    assert scorer.calls == [("매출액은?", ["[h0]\n표"])]


def test_only_the_top_k_are_returned():
    out = rerank.rerank("q", pool("a", "b", "c"), k=2, reranker=FakeReranker({"a": 0.1, "b": 0.3, "c": 0.2}))

    assert [h.hit.content for h in out.hits] == ["b", "c"]


def test_equal_scores_keep_the_pool_order():
    out = rerank.rerank("q", pool("a", "b"), k=2, reranker=FakeReranker({"a": 0.5, "b": 0.5}))

    assert [h.pool_rank for h in out.hits] == [1, 2]


def test_the_cutoff_moves_top_k_passages_under_it_apart_so_callers_can_log_them():
    scorer = FakeReranker({"a": 0.9, "b": 0.4, "c": 0.6, "d": 0.1})

    out = rerank.rerank("q", pool("a", "b", "c", "d"), k=3, cutoff=0.5, reranker=scorer)

    assert [h.hit.content for h in out.hits] == ["a", "c"]
    assert [(h.hit.content, h.rank) for h in out.below_cutoff] == [("b", 3)]  # d was past k, not cut


def test_a_score_equal_to_the_cutoff_is_kept():
    out = rerank.rerank("q", pool("a"), k=1, cutoff=0.5, reranker=FakeReranker({"a": 0.5}))

    assert len(out.hits) == 1


def test_an_empty_pool_calls_nothing():
    scorer = FakeReranker()

    out = rerank.rerank("q", [], k=5, reranker=scorer)

    assert (out.hits, out.below_cutoff, out.fallback) == ([], [], False)
    assert scorer.calls == []


def test_a_scorer_returning_the_wrong_number_of_scores_falls_back():
    class Short:
        id = "fake/short"

        def score(self, query, documents):
            return Scored([0.9], None, None)

    out = rerank.rerank("q", pool("a", "b"), k=2, reranker=Short())

    assert out.fallback is True
    assert "1 scores for 2 candidates" in out.error


def test_k_must_be_positive():
    with pytest.raises(ValueError, match="k must be"):
        rerank.rerank("q", pool("a"), k=0, reranker=FakeReranker())


@pytest.mark.parametrize(
    "error",
    [
        httpx.ReadTimeout("slow"),
        httpx.HTTPStatusError(
            "429", request=httpx.Request("POST", "https://x"), response=httpx.Response(429)
        ),
        ValueError("no score for documents [1]"),
    ],
)
def test_a_failure_returns_the_pool_order_flagged_and_logged_never_an_error(error, caplog):
    caplog.set_level(logging.WARNING, logger="rerank")

    out = rerank.rerank("q", pool("a", "b", "c"), k=2, cutoff=0.9, reranker=FakeReranker(error=error))

    assert [h.hit.content for h in out.hits] == ["a", "b"]  # the hybrid order, cutoff not applied
    assert [(h.rank, h.pool_rank, h.score) for h in out.hits] == [(1, 1, None), (2, 2, None)]
    assert out.fallback is True
    assert type(error).__name__ in out.error
    assert (out.model, out.total_tokens, out.below_cutoff) == (None, None, [])
    [record] = caplog.records
    assert record.getMessage() == "rerank_fallback"
    assert record.fields["reranker"] == "fake/scorer"
    assert record.fields["candidates"] == 3
    assert record.fields["error_type"] == type(error).__name__


# ---- Voyage over HTTPS -----------------------------------------------------------------------


def _voyage(handler) -> VoyageReranker:
    return VoyageReranker("test-key", client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_voyage_sends_the_frozen_instruction_before_the_question_with_the_key_and_a_2_s_timeout():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        seen["auth"] = request.headers["Authorization"]
        seen["timeout"] = request.extensions["timeout"]
        seen["url"] = str(request.url)
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [{"index": 1, "relevance_score": 0.8}, {"index": 0, "relevance_score": 0.3}],
                "model": "rerank-3",
                "usage": {"total_tokens": 120},
            },
        )

    scored = _voyage(handler).score("매출액은?", ["A", "B"])

    assert scored == Scored([0.3, 0.8], model="rerank-3", total_tokens=120)  # in the order sent
    assert seen["url"] == "https://api.voyageai.com/v1/rerank"
    assert seen["auth"] == "Bearer test-key"
    assert seen["body"] == {
        "model": "rerank-3",
        "query": f"{rerank.INSTRUCTION}\n매출액은?",
        "documents": ["A", "B"],
        "truncation": True,
    }
    assert seen["timeout"]["read"] == 2.0


def test_voyage_gives_up_after_its_total_deadline_even_if_the_reply_keeps_trickling_in():
    import time

    def slow(request):
        time.sleep(0.5)  # each phase would stay under httpx's per-phase timeout; the total does not
        return httpx.Response(200, json={"data": [{"index": 0, "relevance_score": 0.5}]})

    reranker = VoyageReranker(
        "test-key", client=httpx.Client(transport=httpx.MockTransport(slow)), deadline_s=0.1
    )
    start = time.perf_counter()

    with pytest.raises(httpx.TimeoutException, match="0.1 s in total"):
        reranker.score("q", ["A"])
    assert time.perf_counter() - start < 0.4


def test_a_missed_deadline_falls_back_to_the_pool_order():
    import time

    def slow(request):
        time.sleep(0.3)
        return httpx.Response(200, json={"data": []})

    reranker = VoyageReranker(
        "test-key", client=httpx.Client(transport=httpx.MockTransport(slow)), deadline_s=0.05
    )

    out = rerank.rerank("q", pool("a", "b"), k=2, reranker=reranker)

    assert out.fallback is True
    assert "ReadTimeout" in out.error


def test_the_default_deadline_is_the_request_paths_2_s():
    assert VoyageReranker("k").deadline_s == rerank.TIMEOUT_S == 2.0


class Clock:
    """A fake monotonic clock: each `sleep` moves it on; `step` is added on every reading."""

    def __init__(self, step: float = 0.0):
        self.now = 0.0
        self.step = step
        self.slept: list[float] = []

    def __call__(self) -> float:
        self.now += self.step
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def _replies(*statuses: int):
    """A handler answering with these statuses in turn (200 = a good reply for one document)."""
    calls = []

    def handler(request):
        status = statuses[len(calls)]
        calls.append(request)
        if status == 200:
            return httpx.Response(
                200, json={"data": [{"index": 0, "relevance_score": 0.7}], "model": "rerank-3"}
            )
        return httpx.Response(status, json={"detail": "busy"})

    return handler, calls


def _voyage_clocked(handler, clock: Clock, jitter: float = 0.0) -> VoyageReranker:
    return VoyageReranker(
        "test-key",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=clock.sleep,
        clock=clock,
        jitter=lambda: jitter,
    )


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_a_rate_limit_or_server_error_is_retried_once_after_a_short_wait(status):
    handler, calls = _replies(status, 200)
    clock = Clock()

    scored = _voyage_clocked(handler, clock, jitter=0.5).score("q", ["A"])

    assert scored.scores == [0.7]
    assert scored.retried is True
    assert len(calls) == 2
    assert clock.slept == [rerank.RETRY_WAIT_S * 1.5]  # 0.25 s, plus up to as much again of jitter


def test_a_second_failure_raises_after_one_retry():
    handler, calls = _replies(429, 429)

    with pytest.raises(httpx.HTTPStatusError):
        _voyage_clocked(handler, Clock()).score("q", ["A"])
    assert len(calls) == 2


@pytest.mark.parametrize("status", [400, 401, 403, 422])
def test_an_error_that_cannot_pass_is_not_retried(status):
    handler, calls = _replies(status)

    with pytest.raises(httpx.HTTPStatusError):
        _voyage_clocked(handler, Clock()).score("q", ["A"])
    assert len(calls) == 1


def test_no_retry_when_the_deadline_has_no_room_left_for_one():
    handler, calls = _replies(429, 200)
    clock = Clock(step=1.0)  # the first try takes 1 s: 2 - 1 - 0.25 leaves 0.75 s, under MIN_RETRY_S

    with pytest.raises(httpx.HTTPStatusError):
        _voyage_clocked(handler, clock).score("q", ["A"])
    assert len(calls) == 1
    assert clock.slept == []


def test_the_retry_gets_only_the_time_left_of_the_2_s_deadline():
    seen = []

    def handler(request):
        seen.append(request.extensions["timeout"]["read"])
        if len(seen) == 1:
            return httpx.Response(429, json={})
        return httpx.Response(200, json={"data": [{"index": 0, "relevance_score": 0.7}]})

    clock = Clock()
    _voyage_clocked(handler, clock).score("q", ["A"])

    assert seen == [2.0, pytest.approx(2.0 - rerank.RETRY_WAIT_S)]


def test_a_first_try_that_works_is_not_marked_retried():
    handler, calls = _replies(200)

    assert _voyage_clocked(handler, Clock()).score("q", ["A"]).retried is False


def test_rerank_reports_a_retried_call_so_callers_can_count_it():
    handler, _ = _replies(503, 200)

    out = rerank.rerank("q", pool("a"), k=1, reranker=_voyage_clocked(handler, Clock()))

    assert (out.fallback, out.retried) == (False, True)


def test_a_fallback_after_the_retry_is_still_marked_retried():
    handler, _ = _replies(429, 429)

    out = rerank.rerank("q", pool("a"), k=1, reranker=_voyage_clocked(handler, Clock()))

    assert (out.fallback, out.retried) == (True, True)
    assert "HTTPStatusError" in out.error


def _then(second):
    """A handler: a 429 first, then `second` (a response, or an exception to raise)."""
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, json={})
        if isinstance(second, Exception):
            raise second
        return second

    return handler


@pytest.mark.parametrize(
    "second",
    [
        httpx.ReadTimeout("slow"),
        httpx.ConnectError("down"),
        httpx.Response(200, json={"data": []}),
        httpx.Response(200, content=b"not json"),
    ],
)
def test_a_retry_that_fails_any_way_still_counts_as_retried(second):
    reranker = _voyage_clocked(_then(second), Clock())

    out = rerank.rerank("q", pool("a"), k=1, reranker=reranker)

    assert (out.fallback, out.retried) == (True, True)


def test_a_retry_whose_reply_scores_the_wrong_number_still_counts_as_retried():
    reply = httpx.Response(200, json={"data": [{"index": 0, "relevance_score": 0.7}]})
    reranker = _voyage_clocked(_then(reply), Clock())

    out = rerank.rerank("q", pool("a", "b"), k=1, reranker=reranker)

    assert (out.fallback, out.retried) == (True, True)


@pytest.mark.parametrize(
    "body",
    [
        {"data": [{"index": 0, "relevance_score": 0.5}], "model": "rerank-3", "usage": {"total_tokens": 1}},
        {"data": "nope", "model": "rerank-3", "usage": {}},
        {"model": "rerank-3"},
        {"data": [{"index": 0, "relevance_score": "high"}, {"index": 1, "relevance_score": 0.1}]},
        {"data": [{"index": 0, "relevance_score": True}, {"index": 1, "relevance_score": 0.1}]},
    ],
)
def test_voyage_refuses_a_response_that_misses_a_score_or_has_the_wrong_shape(body):
    with pytest.raises(ValueError):
        _voyage(lambda request: httpx.Response(200, json=body)).score("q", ["A", "B"])


def _item(index, score):
    return {"index": index, "relevance_score": score}


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ([_item(0, float("nan")), _item(1, 0.1)], "bad item"),  # Python's json reads NaN and Infinity
        ([_item(0, float("inf")), _item(1, 0.1)], "bad item"),
        ([_item(0, 0.5), _item(0, 0.4), _item(1, 0.1)], "scored twice"),
        ([_item(0, 0.5), _item(1, 0.4), _item(2, 0.1)], "out of range"),
        ([_item(-1, 0.5), _item(0, 0.5), _item(1, 0.4)], "out of range"),
    ],
)
def test_a_reply_scoring_a_document_twice_out_of_range_or_with_a_non_finite_number_is_refused(data, message):
    with pytest.raises(ValueError, match=message):
        rerank._parse({"data": data}, 2)


def test_voyage_needs_its_key(monkeypatch):
    monkeypatch.setattr(rerank, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("VOYAGE_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="VOYAGE_API_KEY"):
        VoyageReranker.from_env()

    monkeypatch.setenv("VOYAGE_API_KEY", " k ")
    assert VoyageReranker.from_env().id == "voyage/rerank-3"


def test_settings_record_the_reranker_its_instruction_timeout_and_retry():
    assert rerank.settings(VoyageReranker("k"), depth=50) == {
        "id": "voyage/rerank-3",
        "instruction": rerank.INSTRUCTION,
        "depth": 50,
        "timeout_s": 2.0,
        "retries": 1,
        "retry_on": [429, 500, 502, 503, 504],
    }


# ---- the real API (needs VOYAGE_API_KEY; not run by default) ---------------------------------


@pytest.mark.integration
def test_voyage_reranks_a_korean_table_above_an_overview():
    overview = "[삼성전자 · FY2025 사업보고서 · II. 사업의 내용]\n당사는 반도체와 가전 사업을 영위합니다."
    table = "[삼성전자 · FY2025 사업보고서 · 연구개발]\n| 연구개발비용 합계 | 35,021,551 |"

    scored = VoyageReranker.from_env().score("연구개발비용은 얼마인가요?", [overview, table])

    assert scored.scores[1] > scored.scores[0]
    assert scored.model.startswith("rerank")


# ---- the provisional cutoff (task 5.4) -------------------------------------------------------


def test_the_cutoff_is_the_highest_that_keeps_an_expected_source_for_the_share_asked():
    best = [0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2, 0.1, 0.05]

    assert rerank.provisional_cutoff(best, keep=0.9) == 0.1  # 9 of 10 at or above it
    assert rerank.provisional_cutoff(best, keep=0.5) == 0.5
    assert rerank.provisional_cutoff(best, keep=1.0) == 0.05


def test_the_cutoff_keeps_at_least_the_share_asked_rounding_up():
    best = [0.9, 0.8, 0.7]  # 95% of 3 is 2.85: all 3 must stay

    assert rerank.provisional_cutoff(best, keep=0.95) == 0.7


def test_a_sub_question_whose_expected_source_was_not_scored_counts_as_dropped():
    best = [0.9, None, 0.7, 0.6]

    assert rerank.provisional_cutoff(best, keep=0.75) == 0.6
    assert rerank.provisional_cutoff(best, keep=1.0) is None  # no cutoff keeps them all


def test_the_cutoff_needs_sub_questions_and_a_share_between_0_and_1():
    with pytest.raises(ValueError, match="no sub-questions"):
        rerank.provisional_cutoff([], keep=0.95)
    with pytest.raises(ValueError, match="keep"):
        rerank.provisional_cutoff([0.5], keep=0.0)


def test_a_tiny_share_still_keeps_one_sub_question():
    assert rerank.provisional_cutoff([0.9, 0.1], keep=1e-12) == 0.9


# ---- the final cutoff (ADR 0055, task 6a.14) ------------------------------------------------


def test_the_cutoff_is_chosen_by_the_language_of_the_reranked_text():
    assert rerank.cutoff_for("삼성전자 2025년 R&D 비용은?") == rerank.CUTOFFS["ko"]  # Hangul: Korean
    assert rerank.cutoff_for("Samsung's 2025 R&D spending?") == rerank.CUTOFFS["en"]


def test_the_english_cutoff_is_never_above_the_korean_one():
    assert set(rerank.CUTOFFS) == {"ko", "en"}
    assert 0 < rerank.CUTOFFS["en"] <= rerank.CUTOFFS["ko"] < 1


# ---- the rerank cache on disk (task 6b.5, ADR 0061 decision 8) ---------------------------------


def test_a_cache_miss_scores_and_saves_and_the_same_call_then_hits_without_the_reranker(tmp_path):
    inner = FakeReranker({"a": 0.2, "b": 0.9})
    cached = rerank.CachedReranker(inner, tmp_path)
    docs = ["[h0]\na", "[h1]\nb"]

    first = cached.score("질문", docs)
    second = rerank.CachedReranker(FakeReranker(error=AssertionError("not called")), tmp_path).score(
        "질문", docs
    )

    assert first.cached is False and first.total_tokens == 42 and len(inner.calls) == 1
    assert second.scores == [0.2, 0.9] and second.model == "fake-1"
    assert second.cached is True and second.total_tokens == 0  # nothing billed on a hit
    assert cached.id == inner.id
    assert len(list(tmp_path.rglob("*.json"))) == 1


@pytest.mark.parametrize(
    ("query", "docs"),
    [
        ("다른 질문", ["[h0]\na", "[h1]\nb"]),  # another query
        ("질문", ["[h0]\na", "[h1]\nb changed"]),  # a chunk's text changed
        ("질문", ["[h1]\nb", "[h0]\na"]),  # the same candidates in another order
    ],
)
def test_a_changed_query_text_or_candidate_order_misses(tmp_path, query, docs):
    inner = FakeReranker({"a": 0.2, "b": 0.9, "b changed": 0.5})
    cached = rerank.CachedReranker(inner, tmp_path)
    cached.score("질문", ["[h0]\na", "[h1]\nb"])

    out = cached.score(query, docs)

    assert out.cached is False and len(inner.calls) == 2


def test_another_reranker_model_misses(tmp_path):
    rerank.CachedReranker(FakeReranker({"a": 0.2}), tmp_path).score("q", ["[h]\na"])
    other = FakeReranker({"a": 0.3})
    other.id = "fake/other"

    assert rerank.CachedReranker(other, tmp_path).score("q", ["[h]\na"]).scores == [0.3]


def test_the_key_holds_the_frozen_instruction(tmp_path, monkeypatch):
    cached = rerank.CachedReranker(FakeReranker({"a": 0.2}), tmp_path)
    cached.score("q", ["[h]\na"])
    monkeypatch.setattr(rerank, "INSTRUCTION", "another instruction")

    assert cached.score("q", ["[h]\na"]).cached is False


def test_a_failed_call_is_not_cached(tmp_path):
    failing = rerank.CachedReranker(FakeReranker(error=httpx.ConnectError("down")), tmp_path)
    with pytest.raises(httpx.ConnectError):
        failing.score("q", ["[h]\na"])

    assert list(tmp_path.rglob("*.json")) == []


@pytest.mark.parametrize("body", ['{"scores": [0.2, 0.5]}', "[0.2]", "null", "{"])
def test_an_unreadable_cache_entry_is_scored_again_and_replaced(tmp_path, body):
    inner = FakeReranker({"a": 0.2})
    cached = rerank.CachedReranker(inner, tmp_path)
    cached.score("q", ["[h]\na"])
    (entry,) = tmp_path.rglob("*.json")
    entry.write_text(body)  # wrong length, not an object, not JSON: never trusted

    out = cached.score("q", ["[h]\na"])

    assert out.cached is False and out.scores == [0.2] and len(inner.calls) == 2


def test_rerank_reports_a_cache_hit_so_callers_can_count_it(tmp_path):
    cached = rerank.CachedReranker(FakeReranker({"a": 0.2, "b": 0.9}), tmp_path)
    rerank.rerank("q", pool("a", "b"), k=2, reranker=cached)

    out = rerank.rerank("q", pool("a", "b"), k=2, reranker=cached)

    assert out.cached is True and out.total_tokens == 0 and [r.score for r in out.hits] == [0.9, 0.2]


# ---- pacing across threads (task 6b.5, ADR 0061 decision 7) -------------------------------------


def test_the_default_pace_is_80_percent_of_voyages_limit():
    assert (rerank.PACER.tokens_per_window, rerank.PACER.requests_per_window) == (1_600_000, 1_600)
    assert rerank.PACER.window_s == 60.0


def test_a_call_with_room_does_not_wait():
    clock = Clock()
    pacer = rerank.Pacer(1000, 10, clock=clock, sleep=clock.sleep)

    assert pacer.acquire(600) == 0.0 and clock.slept == []


def test_a_call_past_the_token_room_waits_for_the_bucket_to_refill():
    clock = Clock()
    pacer = rerank.Pacer(1000, 10, clock=clock, sleep=clock.sleep)  # 1000 tokens a minute
    pacer.acquire(800)

    waited = pacer.acquire(500)  # 200 left, 300 more come back in 18 s

    assert waited == pytest.approx(18.0) and sum(clock.slept) == pytest.approx(18.0)


def test_a_call_past_the_request_room_waits_too():
    clock = Clock()
    pacer = rerank.Pacer(1_000_000, 2, clock=clock, sleep=clock.sleep)  # 2 requests a minute
    pacer.acquire(1)
    pacer.acquire(1)

    assert pacer.acquire(1) == pytest.approx(30.0)


def test_a_call_larger_than_the_whole_window_waits_for_a_full_bucket_not_forever():
    clock = Clock()
    pacer = rerank.Pacer(1000, 10, clock=clock, sleep=clock.sleep)
    pacer.acquire(500)

    assert pacer.acquire(5000) == pytest.approx(30.0)  # waits until the bucket is full again


def test_settling_charges_the_tokens_voyage_counted_instead_of_the_estimate():
    clock = Clock()
    pacer = rerank.Pacer(1000, 10, clock=clock, sleep=clock.sleep)
    pacer.acquire(900)
    pacer.settle(estimated=900, actual=300)  # 600 back

    assert pacer.acquire(700) == 0.0


def test_parallel_calls_never_take_more_than_the_window_allows():
    import threading
    import time as real_time

    pacer = rerank.Pacer(100, 1000, window_s=0.2)  # 100 tokens per 0.2 s, real clock
    granted: list[float] = []
    lock = threading.Lock()
    start = real_time.monotonic()

    def worker():
        pacer.acquire(50)
        with lock:
            granted.append(real_time.monotonic() - start)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)

    granted.sort()
    assert len(granted) == 8
    for n, at in enumerate(granted, start=1):  # n × 50 tokens by `at`: at most the bucket plus refill
        assert n * 50 <= 100 + 500 * at + 25  # 25: timing slack
    assert granted[-1] >= 0.5


def test_voyage_waits_for_room_with_an_upper_estimate_then_settles_on_the_tokens_it_counted():
    class Recorder:
        def __init__(self):
            self.acquired, self.settled = [], []

        def acquire(self, tokens):
            self.acquired.append(tokens)
            return 0.0

        def settle(self, estimated, actual):
            self.settled.append((estimated, actual))

    def handler(request):
        return httpx.Response(
            200,
            json={
                "data": [{"index": 0, "relevance_score": 0.7}, {"index": 1, "relevance_score": 0.1}],
                "model": "rerank-3",
                "usage": {"total_tokens": 30},
            },
        )

    pacer = Recorder()
    voyage = VoyageReranker(
        "test-key", client=httpx.Client(transport=httpx.MockTransport(handler)), pacer=pacer
    )
    voyage.score("질문", ["문서 하나", "문서 둘"])

    query = f"{rerank.INSTRUCTION}\n질문"
    estimate = len(query) * 2 + len("문서 하나") + len("문서 둘")  # Voyage: query × documents + documents
    assert pacer.acquired == [estimate] and pacer.settled == [(estimate, 30)]


def test_a_cache_that_cannot_be_written_still_returns_the_scores_and_logs(tmp_path, caplog):
    blocked = tmp_path / "cache"
    blocked.write_text("a file where the directory should be")
    cached = rerank.CachedReranker(FakeReranker({"a": 0.2}), blocked)

    with caplog.at_level(logging.WARNING, logger="rerank"):
        out = cached.score("q", ["[h]\na"])

    assert out.scores == [0.2] and out.cached is False
    assert any(r.getMessage() == "rerank_cache_write_failed" for r in caplog.records)


def test_cutoffs_are_kept_per_mode_and_the_agents_come_from_its_own_rerun(monkeypatch):
    # task 6b.7 (ADR 0060 decision 1); task 6b.9 (ADR 0055 decision 8): the rule on the agent's searches
    import json
    from pathlib import Path

    run = Path(__file__).parents[1] / "evals/results/2026-12-03T201552_cutoff_agent.json"
    result = json.loads(run.read_text(encoding="utf-8"))
    assert rerank.MODE_CUTOFFS["pipeline"] is rerank.CUTOFFS
    assert rerank.MODE_CUTOFFS["agent"] == {lang: result[lang]["cutoff"] for lang in ("ko", "en")}
    assert rerank.MODE_FLOORS["agent"] == {lang: result[lang]["floor"] for lang in ("ko", "en")}
    assert rerank.MODE_FLOORS["pipeline"] is rerank.FLOORS
    monkeypatch.setitem(rerank.MODE_CUTOFFS, "agent", {"ko": 0.5, "en": 0.4})
    assert rerank.cutoff_for("영업이익", mode="agent") == 0.5
    assert rerank.cutoff_for("영업이익") == rerank.CUTOFFS["ko"]
    with pytest.raises(KeyError):
        rerank.cutoff_for("x", mode="loop")
