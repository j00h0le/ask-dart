"""The reranker spike's pure parts (task 5.1): how a pool is reordered, what text the reranker
reads, and how latency is summarised. The model and the database are not touched here."""

from __future__ import annotations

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
