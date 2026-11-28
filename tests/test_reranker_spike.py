"""The reranker spike's pure parts (task 5.1): how a pool is reordered, what text the reranker
reads, and how latency is summarised. The model and the database are not touched here."""

from __future__ import annotations

import httpx
import pytest

from research.spikes import reranker


def chunk(i: int) -> dict:
    return {"rcept_no": "20260318001082", "chunk_index": i, "header": f"h{i}", "content": f"c{i}"}


def test_reorder_sorts_the_top_depth_by_score_and_keeps_the_rest_in_pool_order():
    pool = [chunk(i) for i in range(5)]

    out = reranker.reorder(pool, scores=[0.1, 0.9, 0.5], depth=3)

    assert [c["chunk_index"] for c in out] == [1, 2, 0, 3, 4]


def test_reorder_breaks_score_ties_by_pool_order():
    pool = [chunk(i) for i in range(3)]

    out = reranker.reorder(pool, scores=[0.5, 0.5, 0.7], depth=3)

    assert [c["chunk_index"] for c in out] == [2, 0, 1]


def test_reorder_needs_one_score_per_candidate_within_depth():
    with pytest.raises(ValueError, match="3 scores for 2 candidates"):
        reranker.reorder([chunk(0), chunk(1)], scores=[0.1, 0.2, 0.3], depth=50)


def test_reorder_of_a_short_pool_scores_every_candidate():
    pool = [chunk(0), chunk(1)]

    out = reranker.reorder(pool, scores=[0.2, 0.8], depth=50)

    assert [c["chunk_index"] for c in out] == [1, 0]


def test_passage_is_the_text_the_indexes_hold():
    assert reranker.passage({"header": "삼성전자 | 사업의 내용", "content": "반도체"}) == (
        "삼성전자 | 사업의 내용\n반도체"
    )


def test_timing_summary_reports_median_p95_and_max():
    out = reranker.timing_summary([100.0, 200.0, 300.0, 400.0, 1000.0])

    assert out == {"n": 5, "median_ms": 300.0, "p95_ms": 880.0, "max_ms": 1000.0}


def test_timing_summary_of_one_run():
    assert reranker.timing_summary([42.0]) == {"n": 1, "median_ms": 42.0, "p95_ms": 42.0, "max_ms": 42.0}


# --- API rerankers (Voyage, Cohere): request bodies, scores, retries, pacing. No call leaves the machine.


def test_voyage_body_puts_the_instruction_before_the_query():
    body = reranker.VOYAGE.body("질문", ["a", "b"], instruction="표를 우선")

    assert body == {
        "model": "rerank-3",
        "query": "표를 우선\n질문",
        "documents": ["a", "b"],
        "truncation": True,
    }


def test_voyage_body_without_instruction_sends_the_query_as_is():
    assert reranker.VOYAGE.body("질문", ["a"])["query"] == "질문"


def test_cohere_body_has_no_instruction_field():
    body = reranker.COHERE.body("질문", ["a", "b"])

    assert body == {
        "model": "rerank-v5.0-pro",
        "query": "질문",
        "documents": ["a", "b"],
        "max_tokens_per_doc": 4096,
    }


def test_cohere_refuses_an_instruction():
    with pytest.raises(ValueError, match="takes no instruction"):
        reranker.COHERE.body("질문", ["a"], instruction="표를 우선")


def test_scores_come_back_in_input_order():
    items = [
        {"index": 2, "relevance_score": 0.9},
        {"index": 0, "relevance_score": 0.1},
        {"index": 1, "relevance_score": 0.5},
    ]

    assert reranker.scores_in_order(items, 3) == [0.1, 0.5, 0.9]


def test_scores_in_order_refuses_a_missing_document():
    with pytest.raises(ValueError, match="no score for documents \\[1\\]"):
        reranker.scores_in_order([{"index": 0, "relevance_score": 0.1}], 2)


def test_voyage_and_cohere_responses_are_read_from_their_own_fields():
    assert reranker.VOYAGE.items({"data": [{"index": 0, "relevance_score": 0.3}]}) == [
        {"index": 0, "relevance_score": 0.3}
    ]
    assert reranker.COHERE.items({"results": [{"index": 0, "relevance_score": 0.3}]}) == [
        {"index": 0, "relevance_score": 0.3}
    ]


def test_post_retries_a_rate_limit_then_returns_the_body():
    replies = iter(
        [httpx.Response(429, json={"detail": "slow down"}), httpx.Response(200, json={"data": []})]
    )
    client = httpx.Client(transport=httpx.MockTransport(lambda request: next(replies)))
    waits = []

    out = reranker.post(client, "https://x/rerank", "k", {"q": 1}, sleep=waits.append)

    assert out == {"data": []}
    assert waits == [reranker.BACKOFF_S]


def test_post_sends_the_key_as_a_bearer_token():
    seen = {}

    def reply(request):
        seen["auth"] = request.headers["authorization"]
        return httpx.Response(200, json={})

    reranker.post(
        httpx.Client(transport=httpx.MockTransport(reply)), "https://x", "secret", {}, sleep=lambda s: None
    )

    assert seen["auth"] == "Bearer secret"


def test_post_gives_up_after_the_last_try():
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(503, json={})))

    with pytest.raises(httpx.HTTPStatusError):
        reranker.post(client, "https://x", "k", {}, sleep=lambda s: None, tries=3)


def test_post_does_not_retry_a_bad_request():
    calls = []

    def reply(request):
        calls.append(1)
        return httpx.Response(400, json={"message": "bad"})

    with pytest.raises(httpx.HTTPStatusError):
        reranker.post(
            httpx.Client(transport=httpx.MockTransport(reply)), "https://x", "k", {}, sleep=lambda s: None
        )
    assert len(calls) == 1


def test_pacer_waits_out_the_rest_of_the_interval():
    now = [100.0]
    waits = []
    pacer = reranker.Pacer(6.0, clock=lambda: now[0], sleep=waits.append)

    pacer.wait()
    now[0] = 102.0
    pacer.wait()

    assert waits == [4.0]


def test_api_key_must_be_set(monkeypatch):
    monkeypatch.setattr(reranker, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("VOYAGE_API_KEY", raising=False)

    with pytest.raises(SystemExit, match="VOYAGE_API_KEY is not set"):
        reranker.api_key(reranker.VOYAGE)
