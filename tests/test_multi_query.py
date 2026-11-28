"""Searching several queries under the same filters and merging the lists (task 5.2; moved from
evals/rewrite.py, where task 4.9 built it)."""

from __future__ import annotations

from backend.search.multi_query import SEARCH_DEPTH, multi_query_search
from tests.test_hybrid import hit


class RecordingSearch:
    """Each query returns its own ranked chunks; calls are recorded."""

    def __init__(self, results):
        self.results = results
        self.calls = []

    def __call__(self, query, filters, k):
        self.calls.append((query, filters, k))
        return [hit(n) for n in self.results[query]][:k]


def test_each_query_is_searched_at_full_depth_and_the_lists_are_merged_by_equal_rrf():
    search = RecordingSearch({"환율변동 위험": [1, 2, 3], "통화선도 계약": [3, 4]})

    merged = multi_query_search(search, ["환율변동 위험", "통화선도 계약"], "filters", 3)

    assert [m.hit.chunk_id for m in merged] == [3, 1, 2]  # in both lists first, then by best single rank
    assert search.calls == [
        ("환율변동 위험", "filters", SEARCH_DEPTH),
        ("통화선도 계약", "filters", SEARCH_DEPTH),
    ]


def test_each_hit_records_its_merged_rank_score_and_its_rank_in_every_query():
    search = RecordingSearch({"a": [1, 2], "b": [2]})

    first, second = multi_query_search(search, ["a", "b"], None, 5)

    assert (first.hit.chunk_id, first.rank, first.query_ranks) == (2, 1, (2, 1))
    assert (second.hit.chunk_id, second.rank, second.query_ranks) == (1, 2, (1, None))
    assert first.score == 1 / 62 + 1 / 61


def test_no_queries_find_nothing():
    assert multi_query_search(RecordingSearch({}), [], None, 5) == []
