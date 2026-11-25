"""Kiwi morphemes for keyword search (ADR 0027): the same cut for chunks and questions."""

from __future__ import annotations

from backend.search.morphemes import morphemes, morphemes_many, token_text


def test_particles_and_endings_are_dropped_so_inflected_words_match():
    assert morphemes("매출액은") == morphemes("매출액이") == ["매출액"]
    assert "취득" in morphemes("자기주식을 취득하기로 결정")


def test_numbers_and_foreign_words_are_kept_and_lowercased():
    words = morphemes("2025년 HBM 판매 3.5%")
    assert "2025" in words
    assert "hbm" in words
    assert "3.5" in words
    assert "판매" in words


def test_punctuation_and_counters_are_not_words():
    assert morphemes("(단위 : 백만원) |  | ---") == ["단위", "백만"]


def test_batch_cut_matches_one_at_a_time():
    texts = ["연구개발비용은 매출액 대비", "", "보통주 1주당 배당금"]
    assert morphemes_many(texts) == [morphemes(t) for t in texts]


def test_token_text_joins_words_with_single_spaces():
    assert token_text(["삼성전자", "매출액"]) == "삼성전자 매출액"
    assert token_text([]) == ""
