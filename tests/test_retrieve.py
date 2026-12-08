"""The search node (task 6a.4): one search per resolved company × period, merged over the report-term
queries and the question, reranked against the question, top 5 with the cutoff; a fake search and a fake
reranker (no database, no network)."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import date

import pytest

from backend.agent import retrieve
from backend.agent.resolve import Company, PeriodResolution
from backend.agent.retrieve import search_filings, targets
from backend.agent.understand import QueryForm, Understanding
from backend.search.keyword import SearchFilters
from backend.search.rerank import Scored
from tests.test_hybrid import hit

SAMSUNG = Company("005930", "00126380", "삼성전자")
HYNIX = Company("000660", "00164779", "SK하이닉스")


def form(**changes) -> QueryForm:
    base = QueryForm(
        standalone_question="삼성전자 2025년 연구개발비는?",
        companies=["삼성전자"],
        period_words=["2025년"],
        basis=None,
        metric="연구개발비",
        measure="flow",
        intent="lookup",
        out_of_scope_reason=None,
        event=False,
        language="ko",
        section=None,
        queries=["연구개발비용"],
    )
    return base.model_copy(update=changes)


def understanding(
    companies=(SAMSUNG,),
    periods=("2025FY",),
    date_range=None,
    queries=("연구개발비용", "연구개발 실적"),
    basis="연결",
    form_basis=None,
    question="삼성전자 2025년 연구개발비는?",
) -> Understanding:
    return Understanding(
        form=form(basis=form_basis),
        question=question,
        companies=tuple(companies),
        not_covered=(),
        ambiguous=(),
        periods=PeriodResolution(tuple(periods), (), date_range, ()),
        basis=basis,
        queries=tuple(queries),
        decision="proceed",
        reason="",
        detail="",
    )


class Search:
    """Each query returns its own chunk ids (or `default`); records (query, filters, k)."""

    def __init__(self, results: dict[str, list[int]] | None = None, default=(1, 2, 3)):
        self.results = results or {}
        self.default = list(default)
        self.calls: list[tuple[str, SearchFilters, int]] = []

    def __call__(self, query, filters, k):
        self.calls.append((query, filters, k))
        return [
            replace(hit(n), content=f"c{n}", header=f"[h{n}]") for n in self.results.get(query, self.default)
        ][:k]


class Reranker:
    """Scores chunk `cN` by `scores[N]` (default 0.9); records each call; can fail."""

    id = "fake/scorer"

    def __init__(self, scores: dict[int, float] | None = None, error: Exception | None = None, retried=False):
        self.scores = scores or {}
        self.error = error
        self.retried = retried
        self.calls: list[tuple[str, int]] = []

    def score(self, query, documents):
        self.calls.append((query, len(documents)))
        if self.error:
            raise self.error
        ids = [int(d.split("\n", 1)[1][1:]) for d in documents]
        return Scored([self.scores.get(i, 0.9) for i in ids], "fake-1", 7, retried=self.retried)


# ---- targets: one search per company × period ------------------------------------------------


def test_one_target_per_company_and_period_in_order():
    u = understanding(companies=(SAMSUNG, HYNIX), periods=("2024FY", "2025FY"))

    assert [(t.company.stock_code, t.period) for t in targets(u)] == [
        ("005930", "2024FY"),
        ("005930", "2025FY"),
        ("000660", "2024FY"),
        ("000660", "2025FY"),
    ]


def test_a_period_label_filters_by_fiscal_year_and_period():
    [t] = targets(understanding(periods=("2026Q3",)))

    f = t.filters()
    assert (f.corp_codes, f.fiscal_years, f.periods, f.report_types) == (("00126380",), (2026,), ("Q3",), ())


def test_an_event_range_searches_event_filings_filed_in_it():
    u = understanding(periods=(), date_range=(date(2025, 1, 1), date(2025, 12, 31)))

    [t] = targets(u)

    f = t.filters()
    assert (t.period, t.date_range) == (None, (date(2025, 1, 1), date(2025, 12, 31)))
    assert (f.report_types, f.filed_from, f.filed_to, f.fiscal_years) == (
        ("주요사항보고서",),
        date(2025, 1, 1),
        date(2025, 12, 31),
        (),
    )


def test_a_year_named_beside_an_event_range_gets_its_own_search():
    u = understanding(periods=("2025FY",), date_range=(date(2025, 1, 1), date(2025, 12, 31)))

    assert [(t.period, t.date_range is not None) for t in targets(u)] == [("2025FY", False), (None, True)]


def test_no_period_and_no_range_searches_the_company_alone():
    [t] = targets(understanding(periods=()))

    f = t.filters()
    assert (f.corp_codes, f.fiscal_years, f.periods, f.report_types) == (("00126380",), (), (), ())


def test_the_base_filters_carry_into_every_search():
    [t] = targets(understanding())

    assert t.filters(SearchFilters(rcept_nos=("1", "2"))).rcept_nos == ("1", "2")


def test_only_a_basis_the_question_wrote_filters_the_search():
    # The default 연결 is for the answer to state: a company with no subsidiaries files 별도 only.
    [default] = targets(understanding(basis="연결", form_basis=None))
    [written] = targets(understanding(basis="별도", form_basis="별도"))

    assert (default.basis, written.basis) == (None, "별도")
    assert written.filters().basis == "별도"


def test_the_target_count_is_capped_in_code_and_the_rest_reported():
    companies = [Company(f"00000{i}", f"0000000{i}", f"회사{i}") for i in range(4)]
    u = understanding(companies=companies, periods=("2024FY", "2025FY"))

    kept, skipped = retrieve.plan(u)

    assert len(kept) == retrieve.MAX_SEARCHES == 6
    assert [(t.company.name, t.period) for t in skipped] == [("회사3", "2024FY"), ("회사3", "2025FY")]


# ---- search_filings: the tool 6b reuses -------------------------------------------------------


def test_the_question_and_each_query_are_searched_under_the_same_filters_and_merged():
    search = Search({"q": [1, 2], "연구개발비용": [3, 1]})
    filters = SearchFilters(corp_codes=("00126380",))

    out = search_filings("q", ["연구개발비용"], filters, search=search, reranker=Reranker())

    assert [(c[0], c[1]) for c in search.calls] == [("q", filters), ("연구개발비용", filters)]
    assert out.queries == ("q", "연구개발비용")
    assert out.pool == 3


def test_a_query_equal_to_the_question_is_searched_once():
    search = Search()

    out = search_filings("q", ["q", " q ", "r"], SearchFilters(), search=search, reranker=Reranker())

    assert out.queries == ("q", "r")


def test_the_top_50_of_the_merge_are_reranked_against_the_question():
    search = Search(default=range(80))
    reranker = Reranker()

    search_filings("질문", ["다른 말"], SearchFilters(), search=search, reranker=reranker)

    assert reranker.calls == [("질문", retrieve.RERANK_DEPTH)]
    assert retrieve.RERANK_DEPTH == 50


def test_the_best_k_above_the_cutoff_are_kept_with_their_source_ids_and_scores():
    search = Search({"q": [1, 2, 3, 4]})
    reranker = Reranker({1: 0.5, 2: 0.95, 3: 0.8, 4: 0.7})

    out = search_filings("q", [], SearchFilters(), search=search, reranker=reranker, k=3, cutoff=0.75)

    assert [p.source_id for p in out.passages] == ["20260101000001#2", "20260101000001#3"]
    first = out.passages[0]
    assert (first.rerank_score, first.rank, first.pool_rank, first.query_ranks) == (0.95, 1, 2, (2,))
    assert first.rrf_score == pytest.approx(1 / 62)
    assert first.hit.content == "c2"
    assert [(p.source_id, p.rerank_score) for p in out.dropped] == [("20260101000001#4", 0.7)]


def test_the_defaults_are_top_5_and_the_cutoff_of_the_questions_language():
    from backend.search.rerank import CUTOFFS

    ko, en = CUTOFFS["ko"], CUTOFFS["en"]
    search = Search(default=range(10))
    reranker = Reranker({i: ko for i in range(10)} | {0: ko - 0.0001})

    out = search_filings("질문", [], SearchFilters(), search=search, reranker=reranker)

    assert retrieve.TOP_K == 5
    assert (len(out.passages), out.cutoff) == (5, ko)
    assert all(p.rerank_score == ko for p in out.passages)
    english = search_filings("question", [], SearchFilters(), search=search, reranker=reranker)
    assert english.cutoff == en


def test_an_explicit_cutoff_overrides_the_language_rule():
    out = search_filings(
        "질문", [], SearchFilters(), search=Search(default=range(3)), reranker=Reranker(), cutoff=None
    )

    assert out.cutoff is None and not out.dropped


def test_passages_under_the_cutoff_are_logged_as_dropped(caplog):
    search = Search({"q": [1, 2]})
    reranker = Reranker({1: 0.9, 2: 0.1})

    with caplog.at_level(logging.INFO, logger="retrieve"):
        search_filings("q", [], SearchFilters(), search=search, reranker=reranker, cutoff=0.5)

    [record] = [r for r in caplog.records if r.getMessage() == "passages_dropped"]
    assert record.fields["dropped"] == [{"source_id": "20260101000001#2", "score": 0.1, "rank": 2}]
    assert record.fields["cutoff"] == 0.5


def test_a_reranker_fallback_keeps_the_merge_order_unscored_and_flagged():
    search = Search({"q": [3, 1, 2]})

    out = search_filings(
        "q", [], SearchFilters(), search=search, reranker=Reranker(error=ValueError("boom")), k=2
    )

    assert [p.source_id for p in out.passages] == ["20260101000001#3", "20260101000001#1"]
    assert all(p.rerank_score is None for p in out.passages)
    assert (out.fallback, out.dropped) == (True, ())
    assert "ValueError" in out.error


def test_a_retried_rerank_call_is_marked():
    out = search_filings("q", [], SearchFilters(), search=Search(), reranker=Reranker(retried=True))

    assert (out.retried, out.fallback) == (True, False)


def test_nothing_found_means_no_passages_and_no_rerank_call():
    reranker = Reranker()

    out = search_filings("q", [], SearchFilters(), search=Search(default=()), reranker=reranker)

    assert (out.passages, out.dropped, out.pool, reranker.calls) == ((), (), 0, [])


def test_a_blank_question_is_refused():
    with pytest.raises(ValueError, match="question"):
        search_filings("  ", ["r"], SearchFilters(), search=Search(), reranker=Reranker())


# ---- retrieve: the node ----------------------------------------------------------------------


def test_the_node_runs_one_search_per_target_with_the_standalone_question_and_its_queries():
    search = Search()
    reranker = Reranker()
    u = understanding(companies=(SAMSUNG, HYNIX), question="두 회사 2025년 연구개발비는?")

    out = retrieve.retrieve(u, search=search, reranker=reranker)

    assert [r.target.company.stock_code for r in out.results] == ["005930", "000660"]
    assert {c[1].corp_codes for c in search.calls} == {("00126380",), ("00164779",)}
    assert {c[0] for c in search.calls} == {"두 회사 2025년 연구개발비는?", "연구개발비용", "연구개발 실적"}
    assert [q for q, _ in reranker.calls] == ["두 회사 2025년 연구개발비는?"] * 2


def test_the_node_narrows_every_search_to_the_base_filters():
    search = Search()
    u = understanding(companies=(SAMSUNG, HYNIX))

    retrieve.retrieve(u, search=search, reranker=Reranker(), base=SearchFilters(rcept_nos=("r1", "r2")))

    assert search.calls and {c[1].rcept_nos for c in search.calls} == {("r1", "r2")}


def test_the_node_counts_fallbacks_and_retries_and_reports_skipped_targets():
    companies = [Company(f"00000{i}", f"0000000{i}", f"회사{i}") for i in range(7)]
    u = understanding(companies=companies)

    out = retrieve.retrieve(u, search=Search(), reranker=Reranker(error=ValueError("x")))

    assert (out.fallbacks, out.retries, len(out.results)) == (6, 0, 6)
    assert [t.company.name for t in out.skipped] == ["회사6"]


def test_the_node_only_runs_on_a_proceed_decision():
    u = replace(understanding(), decision="ask_back")

    with pytest.raises(ValueError, match="proceed"):
        retrieve.retrieve(u, search=Search(), reranker=Reranker())


def test_the_settings_record_the_search_shape():
    from backend.search.rerank import CUTOFFS

    assert retrieve.settings() == {
        "top_k": 5,
        "mode": "pipeline",
        "cutoff": {
            "by": "language of the reranked text (ADR 0055)",
            "ko": CUTOFFS["ko"],
            "en": CUTOFFS["en"],
        },
        "rerank_depth": 50,
        "with_question": True,
        "max_searches": 6,
        "basis_filter": "written only",
    }


# ---- shared budget, cache hits and the keyword fallback (task 6b.5) ----------------------------


def test_a_search_charges_the_voyage_tokens_it_was_billed_to_every_budget():
    from backend.llm.call import Budget

    question, run = Budget("question", 1.0, max_voyage_tokens=1000), Budget("run", 5.0)

    search_filings("q", [], SearchFilters(), search=Search(), reranker=Reranker(), budgets=[question, run])

    assert question.voyage_tokens == 7 and run.voyage_tokens == 7


def test_a_cache_hit_charges_nothing_and_is_marked(tmp_path):
    from backend.llm.call import Budget
    from backend.search.rerank import CachedReranker

    budget = Budget("question", 1.0)
    reranker = CachedReranker(Reranker(), tmp_path)
    search_filings("q", [], SearchFilters(), search=Search(), reranker=reranker, budgets=[budget])

    out = search_filings("q", [], SearchFilters(), search=Search(), reranker=reranker, budgets=[budget])

    assert out.cached is True and budget.voyage_tokens == 7


def test_a_budget_past_its_voyage_cap_or_cancelled_stops_the_search_before_it_runs():
    from backend.llm.call import Budget, BudgetExceeded, Cancelled

    spent = Budget("question", 1.0, max_voyage_tokens=7)
    spent.charge_voyage(7)
    cancelled = Budget("question", 1.0)
    cancelled.cancel()
    search = Search()

    with pytest.raises(BudgetExceeded, match="Voyage"):
        search_filings("q", [], SearchFilters(), search=search, reranker=Reranker(), budgets=[spent])
    with pytest.raises(Cancelled):
        search_filings("q", [], SearchFilters(), search=search, reranker=Reranker(), budgets=[cancelled])
    assert search.calls == []


class _HitsWithError(list):
    vector_error: str | None = "RuntimeError: MPS out of memory"


def test_a_keyword_only_search_is_flagged_on_the_result_and_counted_by_the_node():
    def search(query, filters, k):
        return _HitsWithError([replace(hit(1), content="c1", header="[h1]")])

    out = search_filings("q", ["보고서 용어"], SearchFilters(), search=search, reranker=Reranker())
    node = retrieve.retrieve(understanding(), search=search, reranker=Reranker())

    assert out.vector_error == "RuntimeError: MPS out of memory" and out.passages
    assert node.vector_fallbacks == 1


def test_a_normal_search_has_no_vector_error():
    out = search_filings("q", [], SearchFilters(), search=Search(), reranker=Reranker())

    assert out.vector_error is None and out.cached is False


def test_the_settings_record_the_cutoffs_of_their_mode(monkeypatch):
    from backend.search import rerank

    monkeypatch.setitem(rerank.MODE_CUTOFFS, "agent", {"ko": 0.5, "en": 0.4})
    s = retrieve.settings("agent")
    assert (s["mode"], s["cutoff"]["ko"], s["cutoff"]["en"]) == ("agent", 0.5, 0.4)
    assert s["max_searches"] is None  # agent mode's caps are the research loop's
    assert retrieve.settings()["max_searches"] == retrieve.MAX_SEARCHES
