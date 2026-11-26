"""Reciprocal Rank Fusion: a pure function over ranked lists of keys (no database)."""

from __future__ import annotations

import pytest

from backend.search.rrf import Fused, rrf


def test_a_key_in_both_lists_beats_keys_in_one_list():
    fused = rrf([["a", "b"], ["c", "a"]], k=60)

    assert fused[0] == Fused("a", 1 / 61 + 1 / 62, (1, 2))


def test_scores_add_one_over_k_plus_rank_per_list():
    fused = rrf([["a", "b", "c"]], k=10)

    assert [(f.key, f.score) for f in fused] == [("a", 1 / 11), ("b", 1 / 12), ("c", 1 / 13)]


def test_a_key_in_one_list_only_has_no_rank_in_the_other():
    fused = rrf([["a"], ["b", "c"]], k=60)

    by_key = {f.key: f for f in fused}
    assert by_key["a"].ranks == (1, None)
    assert by_key["c"].ranks == (None, 2)
    assert by_key["c"].score == pytest.approx(1 / 62)


def test_equal_scores_go_to_the_better_single_rank_then_the_earlier_list():
    # x and y tie exactly (rank 1 in one list each); x's list comes first.
    fused = rrf([["x", "q"], ["y"]], k=60)

    assert [f.key for f in fused][:2] == ["x", "y"]


def test_ties_are_broken_the_same_way_whatever_the_list_contents_order():
    first = rrf([["a", "b"], ["b", "a"]], k=60)
    again = rrf([["a", "b"], ["b", "a"]], k=60)

    assert first == again
    assert first[0].score == first[1].score
    assert [f.key for f in first] == ["a", "b"]  # both best rank 1: a has it in the earlier list


def test_empty_lists_give_nothing():
    assert rrf([]) == []
    assert rrf([[], []]) == []


def test_one_empty_list_leaves_the_other_in_order_with_none_ranks():
    fused = rrf([[], ["a", "b"]], k=60)

    assert [(f.key, f.ranks) for f in fused] == [("a", (None, 1)), ("b", (None, 2))]


def test_a_repeated_key_in_one_list_counts_once_at_its_best_rank():
    fused = rrf([["a", "b", "a"]], k=60)

    assert [(f.key, f.score, f.ranks) for f in fused] == [("a", 1 / 61, (1,)), ("b", 1 / 62, (2,))]


def test_the_default_k_is_60():
    assert rrf([["a"]])[0].score == 1 / 61


@pytest.mark.parametrize("k", [0, -1])
def test_k_must_be_positive(k):
    with pytest.raises(ValueError, match="k must be positive"):
        rrf([["a"]], k=k)
