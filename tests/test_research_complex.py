"""The complex route (task 6b.11, ADR 0070): the router's targets each get a research loop on the planner's
sub-question, run in parallel under one shared loop budget; figures come from one `get_financials` call
in code; each loop checks its own evidence; what the loops found reaches generate under each target's
label. Fake models, search, reranker and financials (no database, no network)."""

from __future__ import annotations

import threading

import pytest

from backend.agent import research as rs
from backend.agent.evidence import Grade, Grades
from backend.agent.financials import FinancialsResult
from backend.agent.generate import gather
from backend.agent.plan import Plan, SubQuestion
from backend.agent.research import PROMPTS, BestEffort, MissingPart, research
from backend.agent.resolve import Company
from backend.agent.tools import TOOLS
from backend.llm.call import Budget, BudgetExceeded, Reply, Usage
from backend.llm.prompts import load_prompt
from backend.llm.settings import (
    AGENT_COMPLEX_MAX_SECONDS,
    AGENT_MAX_USD,
    AGENT_RESERVE_SECONDS,
    AGENT_RESERVE_USD,
    AGENT_SIMPLE_MAX_SECONDS,
    MAX_LOOPS,
)
from backend.llm.tools import ToolTurn
from tests.test_generate import REV
from tests.test_graph import Financials
from tests.test_research import Clock, deps, scores, texts
from tests.test_retrieve import HYNIX, SAMSUNG, understanding
from tests.test_understand import form

END = "end"
QUESTION = "삼성전자와 SK하이닉스의 2025년 연구개발비를 비교해 줘"
HYNIX_REV = type(REV)(**{**vars(REV), "corp_code": HYNIX.corp_code})


def search(company, *queries, period="2025FY"):
    return (
        "search_filings",
        {"queries": list(queries or ("연구개발비용",)), "company": company, "period": period},
    )


class Loops:
    """Plays one script per company: each loop's turns come from the script of the company its scope
    names. Answers the planner with `plan` (or each target's sub-question by default), the grader with
    `grades`, best-effort with an empty write-up. `barrier`: every loop's first turn waits on it, so a test
    can prove the loops run at the same time."""

    def __init__(self, scripts, *, plan=None, grades=(), barrier=None, raise_in=None, best=None):
        self.scripts = {k: list(v) for k, v in scripts.items()}
        self.plan, self.grades, self.barrier, self.raise_in = (
            plan,
            {str(g) for g in grades},
            barrier,
            raise_in,
        )
        self.openings: dict[str, str] = {}
        self.plan_users: list[str] = []
        self.best, self.best_users, self.grade_users = best, [], []
        self.lock = threading.Lock()

    def _company(self, conversation) -> str:
        scope = conversation.user.split("<scope>", 1)[1]
        line = next(x for x in scope.splitlines() if x.startswith("companies:"))
        return next(k for k in self.scripts if k in line)

    def complete_tools(self, spec, system, tools, conversation, timeout):
        company = self._company(conversation)
        with self.lock:
            first = company not in self.openings
            self.openings.setdefault(company, conversation.user)
            item = self.scripts[company].pop(0)
        if first and self.barrier is not None:
            self.barrier.wait()
        if self.raise_in == company:
            raise BudgetExceeded("question spend cap", label="question", kind="spend")
        calls = (
            [] if item == END else [TOOLS.validate(f"{company}{i}", n, x) for i, (n, x) in enumerate(item)]
        )
        turn = ToolTurn(calls=calls, text="요약" if item == END else "", ended=not calls, history=[])
        return Reply(turn, Usage(input_tokens=1000, output_tokens=200), spec.model)

    def complete(self, spec, system, user, schema, timeout):
        if schema is Plan:
            self.plan_users.append(user)
            reply = self.plan or Plan(
                sub_questions=[
                    SubQuestion(
                        target=1, question="삼성전자의 2025년 연구개발비는?", queries=["연구개발비용"]
                    ),
                    SubQuestion(
                        target=2, question="SK하이닉스의 2025년 연구개발비는?", queries=["연구개발비용"]
                    ),
                ]
            )
            return Reply(reply, Usage(input_tokens=800, output_tokens=200), spec.model)
        if schema is Grades:
            self.grade_users.append(user)
            ids = [line[1:].split("]", 1)[0] for line in user.splitlines() if line.startswith("[")]
            grades = Grades(grades=[Grade(source_id=i, answers=i.split("#")[-1] in self.grades) for i in ids])
            return Reply(grades, Usage(input_tokens=500, output_tokens=50), spec.model)
        assert schema is BestEffort
        self.best_users.append(user)
        reply = self.best or BestEffort(found=[], missing=[])
        return Reply(reply, Usage(input_tokens=500, output_tokens=50), spec.model)


def budget(seconds=AGENT_COMPLEX_MAX_SECONDS, usd=AGENT_MAX_USD) -> Budget:
    return Budget("question", usd, seconds, clock=Clock(), max_voyage_tokens=1_000_000)


def two(**kw):
    return understanding(companies=(SAMSUNG, HYNIX), question=QUESTION, **kw)


def run(model, u=None, b=None, steps=None, reports=None, **kw):
    b = b or budget()
    return research(
        u or two(),
        deps=deps(model, **kw),
        budget=b,
        guard=b.check,
        report=(reports.append if reports is not None else lambda _: None),
        step=(steps.append if steps is not None else lambda _: None),
    )


def test_two_companies_take_the_complex_route_one_loop_each_on_its_own_scope():
    model = Loops({"삼성전자": [[search("삼성전자")], END], "SK하이닉스": [[search("SK하이닉스")], END]})

    out = run(model)

    assert out.route == "complex" and out.planner == "planner" and out.loops == 2
    samsung, hynix = model.openings["삼성전자"], model.openings["SK하이닉스"]
    assert "삼성전자의 2025년 연구개발비는?" in samsung and "SK하이닉스" not in samsung
    assert "SK하이닉스의 2025년 연구개발비는?" in hynix and "삼성전자" not in hynix
    assert out.tool_calls["search_filings"].ok == 2
    assert len(out.retrieval.results) == 2


def test_a_loop_s_search_outside_its_target_is_refused():
    model = Loops(
        {"삼성전자": [[search("SK하이닉스")], END, END], "SK하이닉스": [[search("SK하이닉스")], END]}
    )

    out = run(model)

    assert out.tool_calls["search_filings"].refused == 1


def test_the_loops_run_at_the_same_time():
    barrier = threading.Barrier(2, timeout=5)  # a loop waits here for the other's first turn
    model = Loops({"삼성전자": [END, END], "SK하이닉스": [END, END]}, barrier=barrier)

    out = run(model)

    assert out.loops == 2 and not barrier.broken


def test_every_loop_shares_one_loop_budget_kept_apart_from_the_reserve(monkeypatch):
    seen = []
    real = rs.Loop.__init__

    def spy(self, *args, **kwargs):
        real(self, *args, **kwargs)
        seen.append(self.budget)

    monkeypatch.setattr(rs.Loop, "__init__", spy)
    b = budget()
    run(Loops({"삼성전자": [END, END], "SK하이닉스": [END, END]}), b=b)

    assert len(seen) == 2 and seen[0] is seen[1]
    planner_spend = b.spent_usd - sum(0 for _ in ())  # what the planner spent before the loops started
    assert seen[0].max_usd <= AGENT_MAX_USD - AGENT_RESERVE_USD
    assert seen[0].max_usd >= AGENT_MAX_USD - AGENT_RESERVE_USD - planner_spend
    assert seen[0].max_seconds == pytest.approx(AGENT_COMPLEX_MAX_SECONDS - AGENT_RESERVE_SECONDS)


def test_the_simple_route_narrows_the_question_to_its_own_time_cap():
    b = budget(seconds=AGENT_COMPLEX_MAX_SECONDS)

    out = run(Loops({"삼성전자": [END, END]}), u=understanding(), b=b)

    assert out.route == "simple" and out.planner == "simple"
    assert b.max_seconds == AGENT_SIMPLE_MAX_SECONDS


def test_the_complex_route_keeps_the_complex_time_cap():
    b = budget(seconds=AGENT_COMPLEX_MAX_SECONDS)

    run(Loops({"삼성전자": [END, END], "SK하이닉스": [END, END]}), b=b)

    assert b.max_seconds == AGENT_COMPLEX_MAX_SECONDS


def test_each_loop_checks_its_own_evidence_and_a_missing_target_is_named_alone():
    model = Loops(
        {
            "삼성전자": [[search("삼성전자", "연구개발비용")], END],
            "SK하이닉스": [[search("SK하이닉스", "없는말")], END, [search("SK하이닉스", "또없음")], END],
        }
    )

    out = run(model, search_fake=texts(연구개발비용=[1]), reranker=scores(c1=0.9))

    assert out.gaps == ("공시에서 질문에 답하는 근거를 찾지 못했습니다: SK하이닉스 2025년",)
    assert out.retries == 1  # the SK하이닉스 loop's; 삼성전자's passed at once
    assert sorted(v.split(":")[0] for v in out.evidence) == ["fail", "fail", "pass"]


def test_figures_come_from_one_call_in_code_before_the_loops():
    fin = Financials(FinancialsResult((REV, HYNIX_REV), ()))
    u = two(queries=("매출액",))
    u = type(u)(**{**vars(u), "form": form(metric="매출액")})  # a catalog account
    model = Loops({"삼성전자": [END], "SK하이닉스": [END]})

    out = run(model, u=u, fin=fin)

    assert fin.calls == [((SAMSUNG.corp_code, HYNIX.corp_code), ("2025FY",), ("revenue",), "연결")]
    assert {f.corp_code for f in out.financials.figures} == {SAMSUNG.corp_code, HYNIX.corp_code}
    # each loop's own figure passes its evidence check without a search or a retry
    assert out.retries == 0 and out.gaps == ()
    assert "already fetched" in model.openings["삼성전자"]


def test_a_text_question_makes_no_figures_call_in_code():
    fin = Financials()
    u = understanding(companies=(SAMSUNG, HYNIX), question=QUESTION)
    u = type(u)(**{**vars(u), "form": form(measure="text", metric="연구개발비")})

    run(Loops({"삼성전자": [END, END], "SK하이닉스": [END, END]}), u=u, fin=fin)

    assert fin.calls == []


def test_steps_name_the_route_the_plan_and_each_call_s_target():
    steps = []

    run(Loops({"삼성전자": [[search("삼성전자")], END], "SK하이닉스": [END, END]}), steps=steps)

    assert steps[0] == "route: complex · 2 sub-questions (planner)"
    assert any(s.startswith("[삼성전자 2025년] search_filings 삼성전자") for s in steps)


def test_a_partial_report_holds_every_loop_so_far():
    reports = []

    run(
        Loops({"삼성전자": [[search("삼성전자")], END], "SK하이닉스": [[search("SK하이닉스")], END]}),
        reports=reports,
    )

    assert reports[-1].loops == 2 and reports[-1].calls == 2


def test_each_search_result_carries_its_target_s_label_to_generate():
    model = Loops(
        {
            "삼성전자": [[search("삼성전자")], END],
            "SK하이닉스": [[search("SK하이닉스", "연구개발 실적")], END],
        }
    )

    out = run(model, search_fake=texts(연구개발비용=[1], 연구개발_실적=[2]))

    assert len(out.labels) == len(out.retrieval.results) == 2
    assert set(out.labels) == {"삼성전자 2025년", "SK하이닉스 2025년"}
    ev = gather(out.retrieval, out.financials, {}, labels=out.labels)
    assert all(b.startswith("Sub-question: ") for b in ev.passages)


def test_gather_without_labels_is_unchanged():
    model = Loops({"삼성전자": [[search("삼성전자")], END]})
    out = run(model, u=understanding())

    ev = gather(out.retrieval, out.financials, {})

    assert out.labels == ()
    assert not any(b.startswith("Sub-question: ") for b in ev.passages)


def test_companies_past_the_loop_cap_are_named_as_not_searched():
    many = tuple(Company(f"{i:06d}", f"{i:08d}", f"회사{i}") for i in range(MAX_LOOPS + 1))
    scripts = {c.name: [END, END] for c in many}
    plan = Plan(sub_questions=[])

    out = run(Loops(scripts, plan=plan), u=understanding(companies=many))

    assert out.loops == MAX_LOOPS
    assert "검색 상한으로 찾지 않음: 회사6" in out.gaps


def test_a_question_cap_in_one_loop_stops_the_question():
    model = Loops({"삼성전자": [END, END], "SK하이닉스": [END, END]}, raise_in="SK하이닉스")

    with pytest.raises(BudgetExceeded):
        run(model)


# ---- fixes from the doubt review ----------------------------------------------------------------------


def test_with_many_loops_the_question_always_sees_the_first_loop_s_error_never_a_sibling_s_stop():
    # LangGraph re-raises one failed branch from a set; siblings stopped by the first error raise
    # `LoopsStopped`, which must never be the one the question sees (it would read as an internal error)
    companies = tuple(Company(f"{i:06d}", f"{i:08d}", f"회사{i}") for i in range(4))
    for _ in range(25):
        model = Loops({c.name: [END, END] for c in companies}, raise_in="회사0", plan=Plan(sub_questions=[]))
        with pytest.raises(BudgetExceeded):
            run(model, u=understanding(companies=companies))


def _result(company, n, score):
    from dataclasses import replace as dc_replace

    from backend.agent.retrieve import Passage, SearchResult, Target
    from tests.test_hybrid import hit

    h = dc_replace(hit(n), content="가" * 1500, header="[" + "헤" * 150 + "]")
    passages = tuple(
        Passage(f"{h.rcept_no}#{n * 10 + i}", dc_replace(h, chunk_index=n * 10 + i), score - i / 100,
                i + 1, i + 1, 0.1, (1,))
        for i in range(5)
    )  # fmt: skip
    return SearchResult(
        ("q",), passages, (), 50, False, None, False, "m", 1, 1.0, 1.0, Target(company, "2025FY")
    )


def test_the_complex_route_hands_generate_a_prompt_inside_the_reserve_s_size_in_the_worst_case():
    from backend.agent.generate import user_message
    from backend.agent.plan import Planned, Sub
    from backend.agent.retrieve import Retrieval
    from backend.agent.route import route
    from backend.agent.tools import ResearchOutcome

    companies = tuple(Company(f"{i:06d}", f"{i:08d}", f"회사{i}") for i in range(MAX_LOOPS))
    u = understanding(companies=companies)
    r = route(u)
    subs = tuple(Sub(t, "질문", ("q",), t.label(english=False), True) for t in r.targets)
    outs = [
        ResearchOutcome(
            Retrieval(tuple(_result(c, k * 100 + j, 0.9) for j in range(4)), ()), None, loops=1, tool_calls={}
        )
        for k, c in enumerate(companies)
    ]  # 6 loops × 4 searches × 5 passages = 120 passages

    figures = FinancialsResult(
        tuple(
            type(REV)(**{**vars(REV), "corp_code": c.corp_code, "period": p, "account": a})
            for c in companies
            for p in ("2023FY", "2024FY", "2025FY")
            for a in ("revenue", "operating_income")
        ),
        (),
    )  # 6 companies × 3 years × 2 accounts, a ratio question's worst case
    gaps = [f"공시에서 질문에 답하는 근거를 찾지 못했습니다: {'가' * 40} 2025년"] * rs.MAX_COMBINED_GAPS

    out = rs.combine(r, Planned(subs, "planner"), outs, figures, english=False)
    ev = gather(out.retrieval, out.financials, {c.corp_code: "가" * 40 for c in companies},
                gaps=gaps, labels=[f"{'가' * 40} {lb}" for lb in out.labels])  # fmt: skip

    assert len(ev.passages) == rs.MAX_GENERATE_PASSAGES
    system = load_prompt(PROMPTS / "generate.md").system
    # ADR 0066's reserve is priced for generate prompts (system + user) up to 50,000 characters
    assert len(system) + len(user_message(QUESTION, ev, english=False)) <= 50_000
    assert (
        sum(d.reason == "trimmed" and d.stage == "evidence" for d in out.drops)
        == 120 - rs.MAX_GENERATE_PASSAGES
    )
    per_loop = {}
    for x, label in zip(out.retrieval.results, out.labels, strict=True):
        per_loop[label] = per_loop.get(label, 0) + len(x.passages)
    share = rs.MAX_GENERATE_PASSAGES // MAX_LOOPS
    assert sorted(per_loop.values()) == [share] * MAX_LOOPS  # each loop's best in turn, round-robin


def test_a_loop_counts_only_its_own_period_s_fetched_figure():
    fin = Financials(FinancialsResult((REV,), ()))  # 삼성전자 2025FY only
    u = understanding(periods=("2024FY", "2025FY"))
    u = type(u)(**{**vars(u), "form": form(metric="매출액")})
    model = Loops({"삼성전자": [END, END, END, END]})

    out = run(model, u=u, fin=fin)

    assert out.route == "complex"
    assert out.gaps == ("공시에서 질문에 답하는 근거를 찾지 못했습니다: 삼성전자 2024년",)


def test_companies_past_the_loop_cap_get_no_figures_fetched():
    many = tuple(Company(f"{i:06d}", f"{i:08d}", f"회사{i}") for i in range(MAX_LOOPS + 1))
    fin = Financials(FinancialsResult((), ()))
    u = understanding(companies=many)
    u = type(u)(**{**vars(u), "form": form(metric="매출액")})

    run(Loops({c.name: [END, END] for c in many}, plan=Plan(sub_questions=[])), u=u, fin=fin)

    assert len(fin.calls) == 1 and "00000006" not in fin.calls[0][0]


def test_the_question_s_voyage_cap_stops_a_loop_as_a_cap_not_the_question():
    model = Loops({"삼성전자": [[search("삼성전자")], END]})
    b = budget()
    b.max_voyage_tokens = 0  # already used up

    out = run(model, u=understanding(), b=b)

    assert out.caps_hit == ("voyage",)
    assert out.tool_calls["search_filings"].refused == 1


def test_loops_a_shared_cap_stops_get_one_best_effort_write_up_after_they_end():
    from backend.llm.settings import MAX_LOOP_TURNS

    fin = [
        ("get_financials", {"companies": [c], "periods": ["2025FY"], "accounts": ["매출액"], "basis": None})
        for c in ("삼성전자", "SK하이닉스")
    ]
    best = BestEffort(
        found=[], missing=[MissingPart(company="SK하이닉스", period="2025FY", item="연구개발비")]
    )
    model = Loops(
        {"삼성전자": [[fin[0]]] * MAX_LOOP_TURNS, "SK하이닉스": [[fin[1]]] * MAX_LOOP_TURNS}, best=best
    )

    out = run(model)

    assert out.caps_hit == ("turns", "turns") and out.best_effort is True
    assert len(model.best_users) == 1  # one call for both capped loops, inside the reserve's one write-up
    assert "삼성전자 2025년" in model.best_users[0] and "SK하이닉스 2025년" in model.best_users[0]
    assert "SK하이닉스 2025년: 연구개발비" in out.gaps
    # each capped loop with no evidence is named by code too
    assert "공시에서 질문에 답하는 근거를 찾지 못했습니다: 삼성전자 2025년" in out.gaps


def test_the_gap_cap_keeps_every_not_searched_line_and_each_loop_s_first_line():
    from backend.agent.plan import Planned, Sub
    from backend.agent.retrieve import Retrieval
    from backend.agent.route import route
    from backend.agent.tools import ResearchOutcome

    many = tuple(Company(f"{i:06d}", f"{i:08d}", f"회사{i}") for i in range(MAX_LOOPS + 1))
    r = route(understanding(companies=many))
    subs = tuple(Sub(t, "q", ("q",), t.label(english=False), True) for t in r.targets)
    outs = [
        ResearchOutcome(Retrieval((), ()), None, loops=1, tool_calls={}, gaps=(f"{i}-a", f"{i}-b", f"{i}-c"))
        for i in range(MAX_LOOPS)
    ]

    out = rs.combine(r, Planned(subs, "planner"), outs, None, english=False)

    assert out.gaps[0] == "검색 상한으로 찾지 않음: 회사6"
    assert {f"{i}-a" for i in range(MAX_LOOPS)} <= set(out.gaps)
    assert len(out.gaps) == rs.MAX_COMBINED_GAPS


def test_the_complex_route_keeps_every_loops_report_facts_once():
    from backend.agent.plan import Planned, Sub
    from backend.agent.retrieve import Retrieval
    from backend.agent.route import route
    from backend.agent.tools import ResearchOutcome
    from tests.test_tools import rfact

    r = route(understanding(companies=(SAMSUNG, HYNIX)))
    subs = tuple(Sub(t, "q", ("q",), t.label(english=False), True) for t in r.targets)
    shared, own = rfact(derived=True), rfact("평균 근속연수", 12, "년", row=1, label="DX · 남")
    outs = [
        ResearchOutcome(Retrieval((), ()), None, loops=1, tool_calls={}, report_facts=(shared,)),
        ResearchOutcome(Retrieval((), ()), None, loops=1, tool_calls={}, report_facts=(shared, own)),
    ]

    out = rs.combine(r, Planned(subs, "planner"), outs, None, english=False)

    assert out.report_facts == (shared, own)


def test_the_evidence_check_judges_code_s_words_not_the_planner_s():
    plan = Plan(
        sub_questions=[
            SubQuestion(target=1, question="삼성전자의 2025년 매출은?", queries=["매출액"]),  # drifted
            SubQuestion(target=2, question="SK하이닉스의 2025년 연구개발비는?", queries=["연구개발비용"]),
        ]
    )
    model = Loops({"삼성전자": [[search("삼성전자")], END, END, END], "SK하이닉스": [END, END]}, plan=plan)

    run(model, search_fake=texts(연구개발비용=[1]), reranker=scores(c1=0.65))  # in the band: graded

    graded = [u for u in model.grade_users if "삼성전자" in u]
    assert graded and f"삼성전자 2025년: {QUESTION}" in graded[0]
    assert "삼성전자의 2025년 매출은?" not in graded[0]


def test_what_verify_reads_of_a_passage_has_no_label():
    model = Loops({"삼성전자": [[search("삼성전자")], END], "SK하이닉스": [[search("SK하이닉스")], END]})
    out = run(model, search_fake=texts(연구개발비용=[1]))

    ev = gather(out.retrieval, out.financials, {}, labels=out.labels)

    assert ev.texts and not any("Sub-question:" in t for t in ev.texts.values())


def test_a_planner_reply_with_no_usable_entry_is_recorded_as_the_template():
    out = run(Loops({"삼성전자": [END, END], "SK하이닉스": [END, END]}, plan=Plan(sub_questions=[])))

    assert out.planner == "template"
