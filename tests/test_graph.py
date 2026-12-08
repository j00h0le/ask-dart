"""The 6a graph (task 6a.8): understand → search (+ financials) → generate, with caps in code; fake model
calls, a fake search and reranker, a fake financials tool (no database, no network)."""

from __future__ import annotations

import time
from dataclasses import replace

import pytest

from backend.agent import graph
from backend.agent.facts import FactsResult
from backend.agent.financials import FinancialsResult
from backend.agent.generate import Draft, DraftClaim, assemble
from backend.agent.graph import Deps, _answered, answer_question, financial_accounts
from backend.agent.understand import QueryForm, Turn
from backend.agent.verify import ClaimVerdict, Verdicts
from backend.ingest import store
from backend.llm.call import BadRequest, Reply, Usage
from tests.test_generate import REV, REV_ID
from tests.test_generate import draft as make_draft
from tests.test_generate import evidence as make_evidence
from tests.test_retrieve import Reranker, Search
from tests.test_understand import COVER, form

PASSAGE_ID = "20260101000001#1"  # the fake search's first hit


class Provider:
    """Answers understand with `form`, generate with `draft`, verify with all supported; can fail or stall."""

    def __init__(self, form: QueryForm, draft: Draft | None = None, error=None, delay=0.0):
        self.form, self.draft, self.error, self.delay = form, draft, error, delay
        self.schemas: list[type] = []

    def complete(self, spec, system, user, schema, timeout):
        self.schemas.append(schema)
        time.sleep(self.delay)
        if self.error:
            raise self.error
        if schema is Verdicts:  # every claim supported
            n = user.count("Claim ")
            reply = Verdicts(verdicts=[ClaimVerdict(claim=i, supported=True, unneeded=[], reason="ok")
                                       for i in range(1, n + 1)])  # fmt: skip
        else:
            reply = self.form if schema is QueryForm else self.draft
        return Reply(reply, Usage(input_tokens=2000, output_tokens=300), spec.model)


class Financials:
    def __init__(self, result=None, error=None):
        self.result = result or FinancialsResult((REV,), ())
        self.error = error
        self.calls: list[tuple] = []

    def __call__(self, conn, companies, periods, accounts, basis):
        self.calls.append((tuple(companies), tuple(periods), tuple(accounts), basis))
        if self.error:
            raise self.error
        return self.result


def deps(provider, *, search=None, financials=None, providers=None, reranker=None) -> Deps:
    return Deps(
        coverage=COVER,
        providers=providers or {"anthropic": provider},
        search=search or Search(),
        reranker=reranker or Reranker(),
        db=store.OneConnection(None),
        get_financials=financials or Financials(),
    )


DRAFT = Draft(
    claims=[
        DraftClaim(text="삼성전자의 2025년 연결 매출액은 300조원입니다.", sources=[REV_ID]),
        DraftClaim(text="본문에 따르면 반도체가 주력입니다.", sources=[f"[{PASSAGE_ID}]"]),
    ],
    calculations=[],
    missing=[],
    notes=[],
)
QUESTION = "삼성전자의 2025년 매출액은?"


def test_a_figure_question_runs_understand_search_financials_and_generate():
    provider, fin = Provider(form(), DRAFT), Financials()
    steps = []
    r = answer_question(QUESTION, deps=deps(provider, financials=fin), on_step=lambda n, s: steps.append(n))
    assert r.outcome == "answer", r
    assert steps == ["understand", "search", "generate", "verify"]
    assert fin.calls == [(("00126380",), ("2025FY",), ("revenue",), "연결")]
    assert provider.schemas == [QueryForm, Draft, Verdicts]
    assert r.answer is not None and r.answer.repaired == 1
    assert r.text.startswith("삼성전자의 2025년 연결 매출액은 300조원입니다.[1]")
    assert "재무 수치는 연결 기준입니다." in r.text
    assert r.spend["calls"] == {"generate": 1, "understand": 1, "verify": 1}


def test_a_text_question_skips_the_financials_tool():
    provider, fin = Provider(form(measure="text", metric="최대주주"), DRAFT), Financials()
    answer_question("삼성전자의 2025년 최대주주는?", deps=deps(provider, financials=fin))
    assert fin.calls == []


def test_a_failing_financials_call_leaves_the_text_answer_standing(caplog):
    provider = Provider(form(), DRAFT)
    r = answer_question(QUESTION, deps=deps(provider, financials=Financials(error=ValueError("too many"))))
    assert r.outcome == "partial"  # the figure claim cites an id no longer in the evidence
    assert [c.text for c in r.answer.claims] == ["본문에 따르면 반도체가 주력입니다."]
    assert "financials_failed" in caplog.text


def test_a_group_name_asks_back_without_searching():
    provider, search = Provider(form(companies=["LG"], standalone_question="LG 매출은?")), Search()
    r = answer_question("LG의 2025년 매출은?", deps=deps(provider, search=search))
    assert r.outcome == "clarify" and "LG화학" in r.options
    assert search.calls == [] and provider.schemas == [QueryForm]


def test_a_company_outside_the_corpus_is_refused_without_searching():
    provider, search = Provider(form(companies=["TSMC"], standalone_question="TSMC 매출은?")), Search()
    r = answer_question("TSMC의 2025년 매출은?", deps=deps(provider, search=search))
    assert (r.outcome, r.reason) == ("refuse", "not_covered")
    assert "TSMC" in r.text and search.calls == []


def test_history_reaches_the_understand_node():
    provider = Provider(form(standalone_question=QUESTION), DRAFT)
    turns = [Turn("user", "삼성전자 2024년 매출은?"), Turn("assistant", "...")]
    r = answer_question("2025년은?", turns, deps=deps(provider))
    assert r.understanding is not None and r.understanding.question == QUESTION


def test_the_question_is_stopped_at_its_time_cap():
    class SlowSearch(Search):
        def __call__(self, query, filters, k):
            time.sleep(2)
            return super().__call__(query, filters, k)

    provider = Provider(form(), DRAFT)
    start = time.monotonic()
    r = answer_question(QUESTION, deps=deps(provider, search=SlowSearch()), max_seconds=0.3)
    assert time.monotonic() - start < 1.5
    assert (r.outcome, r.reason) == ("error", "time_cap")
    assert "시간" in r.text


def test_the_question_is_stopped_at_its_spend_cap():
    provider = Provider(form(), DRAFT)
    r = answer_question(QUESTION, deps=deps(provider), max_usd=1e-9)
    assert (r.outcome, r.reason) == ("error", "spend_cap")


def test_a_billing_or_auth_stop_is_a_provider_stop_the_eval_can_tell_apart():
    from backend.llm.call import BillingOrAuth

    provider = Provider(form(), error=BillingOrAuth("credit balance too low"))
    r = answer_question(QUESTION, deps=deps(provider, providers={"anthropic": provider, "openai": provider}))
    assert (r.outcome, r.reason) == ("error", "provider_stop")
    assert "credit" not in r.text


def test_a_model_failure_is_an_error_result_without_its_details():
    provider = Provider(form(), error=BadRequest("secret detail"))
    r = answer_question(QUESTION, deps=deps(provider, providers={"anthropic": provider, "openai": provider}))
    assert (r.outcome, r.reason) == ("error", "model_error")
    assert "secret detail" not in r.text


def test_an_english_question_gets_english_notes_and_messages():
    provider = Provider(form(language="en", standalone_question="Samsung revenue in 2025?"), DRAFT)
    r = answer_question("What was Samsung Electronics' revenue in 2025?", deps=deps(provider))
    assert "Financial figures are consolidated." in r.text


def test_the_compiled_graph_carries_a_recursion_limit():
    assert 3 <= graph.RECURSION_LIMIT <= 20


@pytest.mark.parametrize(
    ("metric", "accounts"),
    [
        ("매출액", ("revenue",)),
        ("영업이익률", ("operating_income", "revenue")),
        ("부채 비율", ("total_liabilities", "total_equity")),
        ("ROE", ("net_income_owners", "equity_owners")),
        ("연구개발비", ()),  # not in the catalog: the passages answer it
        (None, ()),
    ],
)
def test_financial_accounts_maps_a_metric_to_catalog_accounts(metric, accounts):
    assert financial_accounts(metric) == accounts


def test_the_cli_prints_the_steps_and_the_answer(monkeypatch, capsys):
    from contextlib import nullcontext

    from backend.agent import __main__ as cli
    from backend.ingest import store

    monkeypatch.setattr(store, "open_pool", lambda: nullcontext(None))
    code = cli.main([QUESTION], deps=lambda conn: deps(Provider(form(), DRAFT)))
    out, err = capsys.readouterr()
    assert code == 0
    assert "· understood: 삼성전자 · 2025FY · proceed" in err
    assert out.startswith("삼성전자의 2025년 연결 매출액은 300조원입니다.[1]")
    assert "— answer · " in out and "출처:" in out


def test_the_cli_exits_1_on_an_error_result(monkeypatch, capsys):
    from contextlib import nullcontext

    from backend.agent import __main__ as cli
    from backend.ingest import store

    monkeypatch.setattr(store, "open_pool", lambda: nullcontext(None))
    failing = Provider(form(), error=BadRequest("x"))
    code = cli.main(
        [QUESTION], deps=lambda conn: deps(failing, providers={"anthropic": failing, "openai": failing})
    )
    assert code == 1 and "— error" in capsys.readouterr().out


def test_any_other_failure_is_an_internal_error_result_and_logged(caplog):
    class BrokenSearch(Search):
        def __call__(self, query, filters, k):
            raise ConnectionError("db at 10.0.0.5 is down")

    provider = Provider(form(), DRAFT)
    r = answer_question(QUESTION, deps=deps(provider, search=BrokenSearch()))
    assert (r.outcome, r.reason) == ("error", "internal_error")
    assert "10.0.0.5" not in r.text and r.steps == ("understood: 삼성전자 · 2025FY · proceed",)
    (record,) = [r for r in caplog.records if r.getMessage() == "question_failed"]
    # the message and traceback reach the log, never the visitor (review, checkpoint 6a)
    assert record.fields == {
        "reason": "internal_error",
        "error": "ConnectionError",
        "detail": "db at 10.0.0.5 is down",
    }
    assert record.exc_info is not None and record.exc_info[0] is ConnectionError


def test_a_model_failure_is_logged_with_its_type(caplog):
    provider = Provider(form(), error=BadRequest("x"))
    answer_question(QUESTION, deps=deps(provider, providers={"anthropic": provider, "openai": provider}))
    (record,) = [r for r in caplog.records if r.getMessage() == "question_failed"]
    assert record.fields["reason"] == "model_error" and record.fields["error"] == "LLMRequestError"
    assert "rejected the request" in record.fields["detail"]


def test_a_period_note_is_in_the_answer_language():
    q = "삼성전자의 최대주주는?"
    ko = form(standalone_question=q, period_words=[], measure="text", metric="최대주주")
    r = answer_question(q, deps=deps(Provider(ko, DRAFT)))
    assert "- 기간이 없어 최신 보고서(2026년 3분기보고서)를 기준으로 했습니다" in r.text
    en_q = "Who is Samsung Electronics' largest shareholder?"
    en = form(standalone_question=en_q, period_words=[], measure="text", metric="최대주주", language="en")
    r = answer_question(en_q, deps=deps(Provider(en, DRAFT)))
    assert "- no period named: used the latest report (2026Q3)" in r.text


def test_every_drop_is_on_the_result_with_its_stage():
    draft = Draft(
        claims=[*DRAFT.claims, DraftClaim(text="영업이익은 많습니다.", sources=["nope"])],
        calculations=[],
        missing=[],
        notes=[],
    )
    r = answer_question(QUESTION, deps=deps(Provider(form(), draft)))
    assert r.outcome == "partial"
    assert [(d.stage, d.reason) for d in r.drops] == [("generate", "unknown_id")]


def test_the_result_keeps_the_drafted_answer_and_its_evidence_for_the_judge():
    wrong = Draft(claims=[DraftClaim(text="삼성전자의 2025년 매출액은 999조원입니다.", sources=[REV_ID])],
                  calculations=[], missing=[], notes=[])  # fmt: skip
    r = answer_question(QUESTION, deps=deps(Provider(form(), wrong)))  # verify drops it in code
    assert r.outcome == "refuse" and r.answer is not None and not r.answer.claims
    assert r.drafted is not None and len(r.drafted.claims) == 1  # before verify dropped it
    assert r.evidence is not None and r.drafted.claims[0].source_ids[0] in r.evidence.texts


def test_the_result_carries_the_searches_for_the_eval_to_count_reranker_fallbacks():
    r = answer_question(QUESTION, deps=deps(Provider(form(), DRAFT), reranker=Reranker({2: 0.01})))
    assert r.retrieval is not None and r.retrieval.results
    assert r.retrieval.results[0].cutoff is not None


def test_the_questions_budget_counts_the_voyage_tokens_of_its_searches_under_a_cap():
    r = answer_question(QUESTION, deps=deps(Provider(form(), DRAFT)))

    searches = len(r.retrieval.results)
    assert searches and r.spend["voyage_tokens"] == sum(x.total_tokens for x in r.retrieval.results)
    assert r.spend["max_voyage_tokens"] == 1_000_000


def test_passages_under_the_rerank_cutoff_are_recorded_as_cutoff_drops():
    r = answer_question(QUESTION, deps=deps(Provider(form(), DRAFT), reranker=Reranker({2: 0.01})))
    cutoff = [d for d in r.drops if d.stage == "cutoff"]
    assert cutoff and all(d.target == "passage" and d.reason == "cutoff" for d in cutoff)


# ---- notes facts (task 6a.15) ------------------------------------------------------------


class Facts:
    """A fake `get_facts`: one notes fact per call, or an error."""

    def __init__(self, error=None):
        self.error = error
        self.calls: list[tuple] = []

    def __call__(self, conn, corp_code, period, queries, basis, *, rcept_nos=()):
        from tests.test_generate import note_fact

        self.calls.append((corp_code, period, tuple(queries), basis, tuple(rcept_nos)))
        if self.error:
            raise self.error
        return FactsResult((note_fact(),), ())


def test_facts_are_read_for_a_figure_question_when_the_tool_is_set():
    provider, facts = Provider(form(), DRAFT), Facts()
    d = deps(provider)
    d.get_facts = facts
    r = answer_question(QUESTION, deps=d)
    corp, period, queries, basis, _ = facts.calls[0]
    assert (corp, period, basis) == ("00126380", "2025FY", "연결")
    assert queries[-1] == "매출액"  # the metric closes the queries, after the question
    assert not any("삼성전자" in q for q in queries)  # company names left out
    assert r.facts is not None and len(r.facts.facts) == 1
    assert any("주석" in line for line in r.evidence.figures)
    assert "notes facts" in r.steps[1]


def test_facts_are_off_unless_the_tool_is_set_and_never_read_for_a_text_question():
    r = answer_question(QUESTION, deps=deps(Provider(form(), DRAFT)))
    assert r.facts is None
    provider, facts = Provider(form(measure="text", metric="최대주주"), DRAFT), Facts()
    d = deps(provider)
    d.get_facts = facts
    answer_question("삼성전자의 2025년 최대주주는?", deps=d)
    assert facts.calls == []


def test_a_failing_facts_call_is_logged_and_the_answer_goes_on(caplog):
    d = deps(Provider(form(), DRAFT))
    d.get_facts = Facts(error=FileNotFoundError("zip"))
    r = answer_question(QUESTION, deps=d)
    assert r.outcome == "answer"
    assert "facts_failed" in caplog.text


def test_nicknames_are_left_out_of_the_fact_queries_too():
    provider, facts = Provider(form(), DRAFT), Facts()
    d = deps(provider)
    d.get_facts = facts
    answer_question("삼전 2025년 매출액은?", deps=d)
    assert not any("삼전" in q or "삼성전자" in q for q in facts.calls[0][2])


def test_the_trace_output_carries_the_notes_and_what_each_drop_was():
    d = make_draft([("매출액은 300조원입니다.", [REV_ID])], notes=["기준일 참고", "<b>x</b>"])
    out = _answered(assemble(d, make_evidence(), language="ko"))
    assert out["caveats"] == ["기준일 참고"]
    assert out["drops"] == [{"what": "<b>x</b>", "reason": "markup", "stage": "generate", "target": "note"}]


# ---- agent mode beside pipeline mode (task 6b.7) ----------------------------------------------------


def research_outcome(**changes):
    from backend.agent.retrieve import Retrieval
    from backend.agent.tools import ResearchOutcome, ToolCounts

    base = ResearchOutcome(
        retrieval=Retrieval((), ()),
        financials=FinancialsResult((REV,), ()),
        loops=2,
        tool_calls={"get_financials": ToolCounts(calls=1, ok=1)},
        caps_hit=("turns",),
        best_effort=True,
    )
    return replace(base, **changes)


class Research:
    """A stand-in for 6b.8's research loop: records the understanding, returns `outcome`."""

    def __init__(self, outcome=None):
        self.outcome = outcome or research_outcome()
        self.asked = []

    def __call__(self, u, *, deps, budget, guard, report, step):
        guard()
        self.asked.append(u)
        return self.outcome


def test_agent_mode_runs_research_in_place_of_search_and_feeds_generate():
    provider, research, s = Provider(form(), DRAFT), Research(), Search()
    d = replace(deps(provider, search=s), research=research)
    steps = []

    r = answer_question(QUESTION, deps=d, mode="agent", on_step=lambda n, _: steps.append(n))

    assert steps == ["understand", "research", "generate", "verify"]
    assert [c.name for c in research.asked[0].companies] == ["삼성전자"]
    assert s.calls == []  # the pipeline's search node didn't run
    assert r.mode == "agent" and r.research is research.outcome
    assert REV_ID in r.evidence.registry  # research's figures reached generate


def test_agent_mode_step_summary_counts_loops_and_tool_calls():
    d = replace(deps(Provider(form(), DRAFT)), research=Research())
    seen = []

    answer_question(QUESTION, deps=d, mode="agent", on_step=lambda n, s: seen.append(s))

    assert (
        seen[1]
        == "researched: 2 loops · 1 tool calls · 0 passages · 1 figures · caps hit: turns · best effort"
    )


def test_pipeline_mode_is_the_default_and_records_itself():
    r = answer_question(QUESTION, deps=deps(Provider(form(), DRAFT)))

    assert r.mode == "pipeline" and r.research is None


def test_agent_mode_without_a_research_step_is_refused_up_front():
    with pytest.raises(ValueError, match="research"):
        answer_question(QUESTION, deps=deps(Provider(form(), DRAFT)), mode="agent")


def test_an_unknown_mode_is_refused():
    with pytest.raises(ValueError, match="mode"):
        answer_question(QUESTION, deps=deps(Provider(form(), DRAFT)), mode="loop")


def test_agent_mode_asks_back_without_research():
    research = Research()
    d = replace(deps(Provider(form(companies=["LG"]), DRAFT)), research=research)

    r = answer_question("LG 매출은?", deps=d, mode="agent")

    assert r.outcome == "clarify" and research.asked == []
    assert r.mode == "agent"


def test_a_research_failure_is_an_internal_error_result(caplog):
    class Broken(Research):
        def __call__(self, u, *, deps, budget, guard, report, step):
            raise RuntimeError("loop broke")

    d = replace(deps(Provider(form(), DRAFT)), research=Broken())

    r = answer_question(QUESTION, deps=d, mode="agent")

    assert r.outcome == "error" and r.reason == "internal_error" and r.mode == "agent"
    assert "loop broke" not in r.text


def test_the_cli_runs_agent_mode_with_the_flag(monkeypatch, capsys):
    from contextlib import nullcontext

    from backend.agent import __main__ as cli

    monkeypatch.setattr(store, "open_pool", lambda: nullcontext(None))
    research = Research()
    code = cli.main(
        ["--agent", QUESTION], deps=lambda db: replace(deps(Provider(form(), DRAFT)), research=research)
    )

    assert code == 0 and research.asked
    assert "· researched: 2 loops" in capsys.readouterr().err


def test_a_failure_mid_research_keeps_the_counts_it_reported():
    partial = research_outcome(loops=1, caps_hit=(), best_effort=False)

    class StopsHalfway(Research):
        def __call__(self, u, *, deps, budget, guard, report, step):
            report(partial)
            raise RuntimeError("cap hit mid-loop")

    r = answer_question(
        QUESTION, deps=replace(deps(Provider(form(), DRAFT)), research=StopsHalfway()), mode="agent"
    )

    assert r.outcome == "error" and r.research is partial


def test_build_graph_refuses_an_unknown_mode_and_agent_mode_without_research():
    import threading

    from backend.agent.graph import build_graph
    from backend.llm.call import Budget

    d, b = deps(Provider(form(), DRAFT)), Budget("question", 1.0, 60)
    with pytest.raises(ValueError, match="mode"):
        build_graph(d, b, threading.Event(), mode="loop")
    with pytest.raises(ValueError, match="research"):
        build_graph(d, b, threading.Event(), mode="agent")


def test_the_cli_refuses_agent_mode_without_a_research_loop(monkeypatch, capsys):
    from contextlib import nullcontext

    from backend.agent import __main__ as cli

    monkeypatch.setattr(store, "open_pool", lambda: nullcontext(None))

    assert cli.main(["--agent", QUESTION], deps=lambda db: deps(Provider(form(), DRAFT))) == 2
    assert "research loop" in capsys.readouterr().err


# ---- the complex route's caps and labels (task 6b.11) ------------------------------------------------


def test_agent_mode_s_hard_stop_is_the_complex_route_s_cap():
    from backend.llm.settings import AGENT_COMPLEX_MAX_SECONDS, AGENT_MAX_USD

    assert graph.MODE_CAPS["agent"] == (AGENT_MAX_USD, AGENT_COMPLEX_MAX_SECONDS)


def test_a_time_cap_after_the_router_narrowed_the_budget_names_the_narrowed_cap():
    from backend.llm.call import BudgetExceeded

    class NarrowsThenStops(Research):
        def __call__(self, u, *, deps, budget, guard, report, step):
            budget.limit_seconds(150)
            raise BudgetExceeded("question time cap", label="question", kind="time")

    r = answer_question(
        QUESTION, deps=replace(deps(Provider(form(), DRAFT)), research=NarrowsThenStops()), mode="agent"
    )

    assert r.outcome == "error" and r.reason == "time_cap"
    assert "150초" in r.text


def test_each_search_result_s_label_reaches_generate():
    from backend.agent.retrieve import Retrieval, retrieve
    from tests.test_retrieve import Reranker as RetrieveReranker
    from tests.test_retrieve import Search as RetrieveSearch
    from tests.test_retrieve import understanding

    found = retrieve(understanding(), search=RetrieveSearch(), reranker=RetrieveReranker())
    outcome = research_outcome(
        retrieval=Retrieval(found.results, ()), labels=("삼성전자 2025년",), route="complex"
    )
    d = replace(deps(Provider(form(), DRAFT)), research=Research(outcome))

    r = answer_question(QUESTION, deps=d, mode="agent")

    assert r.evidence.passages and all(
        b.startswith("Sub-question: 삼성전자 2025년\n") for b in r.evidence.passages
    )


def test_a_cap_the_router_narrows_is_the_hard_stop_too():
    import time as _time

    class NarrowsThenStalls(Research):
        def __call__(self, u, *, deps, budget, guard, report, step):
            budget.limit_seconds(0.5)
            _time.sleep(3)
            return self.outcome

    start = _time.monotonic()
    r = answer_question(
        QUESTION, deps=replace(deps(Provider(form(), DRAFT)), research=NarrowsThenStalls()), mode="agent"
    )

    assert r.outcome == "error" and r.reason == "time_cap"
    assert _time.monotonic() - start < 2.5


def test_a_worker_s_own_timeout_error_is_an_internal_error_not_the_time_cap():
    class RaisesTimeout(Research):
        def __call__(self, u, *, deps, budget, guard, report, step):
            raise TimeoutError("socket timed out")

    r = answer_question(
        QUESTION,
        deps=replace(deps(Provider(form(), DRAFT)), research=RaisesTimeout()),
        mode="agent",
        max_seconds=5,
    )

    assert r.outcome == "error" and r.reason == "internal_error" and r.seconds < 2
