"""Hybrid search: merging keyword and vector hits (unit) and the full path (integration).

Integration tests reuse the vector tests' test company, whose chunks have one-hot vectors.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from backend.search.hybrid import DEPTH, HybridHit, fuse, search_hybrid
from backend.search.keyword import Hit, search_keyword
from backend.search.vector import search_vector
from tests import test_vector
from tests.test_keyword_search import REPORT, TEST_CORP
from tests.test_vector import FixedEmbedder, Unused, _chunk_id, _test_corp, one_hot

conn = test_vector.conn  # the vector tests' module fixture: test company with one-hot vectors

BASE = Hit(
    chunk_id=0,
    score=0.0,
    rcept_no="20260101000001",
    chunk_index=0,
    corp_code="00000001",
    company="테스트",
    report_name="사업보고서 (2025.12)",
    report_type="사업보고서",
    filing_date=date(2026, 3, 1),
    fiscal_year=2025,
    period="FY",
    event_type=None,
    section_path=["II. 사업의 내용"],
    kind="text",
    basis="none",
    unit=None,
    page_start=1,
    page_end=1,
    table_no=None,
    row_no=None,
    header="",
    content="본문",
)


def hit(chunk_id: int, score: float = 0.0) -> Hit:
    return replace(BASE, chunk_id=chunk_id, chunk_index=chunk_id, score=score)


# --- unit -----------------------------------------------------------------------------------


def test_fuse_puts_a_chunk_found_by_both_lists_first_and_keeps_its_ranks():
    fused = fuse([hit(1, 9.0), hit(2, 8.0)], [hit(3, 0.9), hit(2, 0.8)], k=10)

    # k = 40, vector × 2: chunk 2 3/42, vector-only rank 1 2/41, keyword-only rank 1 1/41.
    assert [h.chunk_id for h in fused] == [2, 3, 1]
    assert (fused[0].keyword_rank, fused[0].vector_rank) == (2, 2)
    assert (fused[1].keyword_rank, fused[1].vector_rank) == (None, 1)
    assert (fused[2].keyword_rank, fused[2].vector_rank) == (1, None)


def test_fuse_scores_are_rrf_scores_not_the_lists_own_scores():
    fused = fuse([hit(1, 12.5)], [hit(1, 0.7)], k=10)

    assert isinstance(fused[0], HybridHit)
    assert fused[0].score == pytest.approx(1 / 41 + 2 / 41)


def test_fuse_keeps_the_chunk_fields_and_cuts_to_k():
    fused = fuse([hit(i) for i in range(1, 6)], [], k=3)

    assert [h.chunk_id for h in fused] == [1, 2, 3]
    assert fused[0].content == "본문" and fused[0].section_path == ["II. 사업의 내용"]


def test_fuse_of_two_empty_lists_is_empty():
    assert fuse([], [], k=10) == []


@pytest.mark.parametrize("k", [0, DEPTH + 1])
def test_k_out_of_range_is_refused_before_embedding(k):
    with pytest.raises(ValueError, match="k must be between"):
        search_hybrid(None, "매출", k=k, embedder=Unused())


def test_a_blank_query_returns_nothing_without_embedding():
    assert search_hybrid(None, "  ", embedder=Unused()) == []


# --- integration ----------------------------------------------------------------------------


@pytest.mark.integration
def test_each_hit_carries_its_rank_in_each_layers_own_search(conn):
    filters, target = _test_corp(), _chunk_id(conn, REPORT.rcept_no, 3)
    keyword_ids = [h.chunk_id for h in search_keyword(conn, "사업 내용", filters, k=DEPTH)]
    embedder = FixedEmbedder(one_hot(target))
    vector_ids = [h.chunk_id for h in search_vector(conn, "사업 내용", filters, k=DEPTH, embedder=embedder)]

    hits = search_hybrid(conn, "사업 내용", filters, k=DEPTH, embedder=embedder)

    assert keyword_ids and vector_ids
    for h in hits:
        assert h.keyword_rank == (keyword_ids.index(h.chunk_id) + 1 if h.chunk_id in keyword_ids else None)
        assert h.vector_rank == (vector_ids.index(h.chunk_id) + 1 if h.chunk_id in vector_ids else None)
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)


@pytest.mark.integration
def test_the_top_chunk_of_both_layers_comes_first(conn):
    filters = _test_corp()
    top = search_keyword(conn, "사업 내용", filters, k=1)[0].chunk_id

    hits = search_hybrid(conn, "사업 내용", filters, k=5, embedder=FixedEmbedder(one_hot(top)))

    assert (hits[0].chunk_id, hits[0].keyword_rank, hits[0].vector_rank) == (top, 1, 1)


@pytest.mark.integration
def test_results_stay_inside_the_filters_in_both_layers(conn):
    target = _chunk_id(conn, REPORT.rcept_no, 3)  # in the 2025 report: must not leak into 2024

    hits = search_hybrid(
        conn, "사업", _test_corp(fiscal_years=(2024,)), k=DEPTH, embedder=FixedEmbedder(one_hot(target))
    )

    assert hits
    assert {(h.corp_code, h.fiscal_year) for h in hits} == {(TEST_CORP, 2024)}
    assert any(h.keyword_rank for h in hits) and any(h.vector_rank for h in hits)


def test_fuse_weights_the_vector_list_twice_at_k_40():
    fused = fuse([hit(1)], [hit(2)], k=10)

    assert [(h.chunk_id, h.score) for h in fused] == [(2, 2 / 41), (1, 1 / 41)]


# --- vector search down: keyword only, flagged (task 6b.5) -----------------------------------


def _layers(monkeypatch, vector):
    import backend.search.hybrid as hybrid

    monkeypatch.setattr(hybrid, "search_vector", vector)
    monkeypatch.setattr(hybrid, "search_keyword", lambda conn, q, f, k: [hit(1, 3.0), hit(2, 2.0)])


@pytest.mark.parametrize(
    "error", [RuntimeError("MPS out of memory"), ValueError("bad vector"), OSError("weights missing")]
)
def test_a_failed_vector_search_falls_back_to_keyword_only_flagged_and_logged(monkeypatch, caplog, error):
    import logging

    def broken(*args, **kwargs):
        raise error

    _layers(monkeypatch, broken)

    with caplog.at_level(logging.WARNING, logger="hybrid"):
        hits = search_hybrid(None, "매출액", k=2)

    assert [h.chunk_id for h in hits] == [1, 2] and all(h.vector_rank is None for h in hits)
    assert hits.vector_error == f"{type(error).__name__}: {error}"
    (record,) = [r for r in caplog.records if r.getMessage() == "vector_fallback"]
    assert record.fields["error_type"] == type(error).__name__


def test_a_database_error_in_vector_search_falls_back_too(monkeypatch):
    import psycopg

    def broken(*args, **kwargs):
        raise psycopg.OperationalError("statement timeout")

    _layers(monkeypatch, broken)

    assert search_hybrid(None, "매출액", k=2).vector_error.startswith("OperationalError")


def test_a_working_vector_search_carries_no_flag(monkeypatch):
    _layers(monkeypatch, lambda *a, **kw: [hit(2, 0.9)])

    hits = search_hybrid(None, "매출액", k=2)

    assert hits.vector_error is None and hits[0].chunk_id == 2


def test_a_failed_keyword_search_still_raises(monkeypatch):
    import backend.search.hybrid as hybrid

    monkeypatch.setattr(hybrid, "search_vector", lambda *a, **kw: [hit(2, 0.9)])

    def broken(*args):
        raise RuntimeError("keyword down")

    monkeypatch.setattr(hybrid, "search_keyword", broken)
    with pytest.raises(RuntimeError, match="keyword down"):
        search_hybrid(None, "매출액", k=2)


def test_the_hits_say_how_many_each_stage_found_and_how_long_it_took(monkeypatch):
    _layers(monkeypatch, lambda *a, **kw: [hit(2, 0.9), hit(3, 0.8), hit(4, 0.7)])

    hits = search_hybrid(None, "매출액", k=2)

    assert {name: found for name, (found, _) in hits.stages.items()} == {"dense": 3, "bm25": 2, "fusion": 2}
    assert all(ms >= 0 for _, ms in hits.stages.values())
