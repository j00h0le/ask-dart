"""The planner (task 6b.11, ADR 0070): code fixes the targets (the router's), the planner model writes each
target's sub-question and queries in report terms; anything it gets wrong falls back to a template code
writes, never an error. Fake models (no network)."""

from __future__ import annotations

import pytest

from backend.agent.plan import MAX_SUB_QUESTION_CHARS, Plan, SubQuestion, plan
from backend.agent.route import route
from backend.llm.call import Budget, BudgetExceeded, Reply, TimedOut, Usage
from tests.test_retrieve import HYNIX, SAMSUNG, understanding

QUESTION = "삼성전자와 SK하이닉스의 2025년 연구개발비를 비교해 줘"


class Planner:
    """Answers the planner call with `reply` (or raises `error`); records each user message."""

    def __init__(self, reply=None, error=None):
        self.reply, self.error = reply, error
        self.users: list[str] = []
        self.systems: list[str] = []

    def complete(self, spec, system, user, schema, timeout):
        assert schema is Plan
        self.users.append(user)
        self.systems.append(system)
        if self.error:
            raise self.error
        return Reply(self.reply, Usage(input_tokens=800, output_tokens=200), spec.model)


def sub(target, question, *queries):
    return SubQuestion(target=target, question=question, queries=list(queries or ("연구개발비용",)))


def two():
    return understanding(companies=(SAMSUNG, HYNIX), question=QUESTION)


def run(model, u=None, budget=None, fallback=None):
    u = u or two()
    providers = {"anthropic": model}
    if fallback is not None:
        providers["openai"] = fallback
    return plan(u, route(u), providers=providers, budgets=[budget or Budget("question", 0.08, 180)])


def test_each_target_gets_the_planner_s_sub_question_and_queries():
    model = Planner(
        Plan(
            sub_questions=[
                sub(1, "삼성전자의 2025년 연구개발비는?", "연구개발비용", "연구개발 실적"),
                sub(2, "SK하이닉스의 2025년 연구개발비는?", "연구개발비용"),
            ]
        )
    )

    out = run(model)

    assert out.source == "planner"
    assert [s.question for s in out.subs] == [
        "삼성전자의 2025년 연구개발비는?",
        "SK하이닉스의 2025년 연구개발비는?",
    ]
    assert out.subs[0].queries == ("연구개발비용", "연구개발 실적")
    assert [s.scope.companies[0].name for s in out.subs] == ["삼성전자", "SK하이닉스"]
    assert [s.label for s in out.subs] == ["삼성전자 2025년", "SK하이닉스 2025년"]
    assert all(s.planned for s in out.subs)


def test_the_planner_sees_the_question_and_numbered_targets_as_data_with_the_fixed_prompt_first():
    model = Planner(Plan(sub_questions=[sub(1, "삼성전자 연구개발비"), sub(2, "SK하이닉스 연구개발비")]))

    run(model)

    user, system = model.users[0], model.systems[0]
    assert "<question>" in user and QUESTION in user
    assert "<targets>" in user and "1. 삼성전자 2025년" in user and "2. SK하이닉스 2025년" in user
    assert "<suggested_queries>" in user and "연구개발비용" in user
    assert "{" not in system and "target" in system


def test_a_target_the_planner_skips_gets_a_template_in_code():
    model = Planner(Plan(sub_questions=[sub(1, "삼성전자의 2025년 연구개발비는?")]))

    out = run(model)

    assert out.source == "planner"
    assert out.subs[1].planned is False
    assert out.subs[1].question == f"SK하이닉스 2025년: {QUESTION}"
    assert out.subs[1].queries == ("연구개발비용", "연구개발 실적")  # the understand node's


def test_an_unknown_or_repeated_target_number_is_ignored():
    model = Planner(
        Plan(
            sub_questions=[
                sub(1, "삼성전자 연구개발비"),
                sub(1, "삼성전자 연구개발비 다시"),
                sub(7, "어딘가"),
                sub(2, "SK하이닉스 연구개발비"),
            ]
        )
    )

    out = run(model)

    assert [s.question for s in out.subs] == ["삼성전자 연구개발비", "SK하이닉스 연구개발비"]


def test_a_sub_question_naming_a_company_outside_its_target_falls_back_to_the_template():
    model = Planner(
        Plan(sub_questions=[sub(1, "삼성전자와 SK하이닉스 연구개발비"), sub(2, "SK하이닉스 연구개발비")])
    )

    out = run(model)

    assert out.subs[0].planned is False and out.subs[0].question.startswith("삼성전자 2025년: ")
    assert out.subs[1].planned is True


@pytest.mark.parametrize("bad", ["", "   ", "[링크](https://x.y) 연구개발비", "<b>연구개발비</b>"])
def test_an_empty_or_marked_up_sub_question_falls_back_to_the_template(bad):
    model = Planner(Plan(sub_questions=[sub(1, bad), sub(2, "SK하이닉스 연구개발비")]))

    out = run(model)

    assert out.subs[0].planned is False


def test_a_long_sub_question_is_cut_and_its_queries_are_cleaned():
    model = Planner(
        Plan(
            sub_questions=[
                sub(1, "삼성전자 " + "연구개발비 " * 100, "연구개발비용 2025", "", "a", "b", "c"),
                sub(2, "SK하이닉스 연구개발비"),
            ]
        )
    )

    out = run(model)

    assert len(out.subs[0].question) <= MAX_SUB_QUESTION_CHARS
    assert out.subs[0].queries == ("연구개발비용", "a", "b")  # years cut, empties dropped, at most three


def test_a_failed_planner_call_gives_every_target_its_template():
    model = Planner(error=TimedOut("planner timed out"))

    out = run(model, fallback=Planner(error=TimedOut("fallback timed out")))

    assert out.source == "template"
    assert [s.question for s in out.subs] == [
        f"삼성전자 2025년: {QUESTION}",
        f"SK하이닉스 2025년: {QUESTION}",
    ]


def test_a_budget_stop_during_planning_stops_the_question():
    spent = Budget("question", 0.0, 180)

    with pytest.raises(BudgetExceeded):
        run(Planner(Plan(sub_questions=[])), budget=spent)


def test_the_simple_route_needs_no_plan_and_makes_no_call():
    model = Planner(error=AssertionError("no call on the simple route"))

    out = run(model, u=understanding())

    assert out.source == "simple"
    assert len(out.subs) == 1 and out.subs[0].question == "삼성전자 2025년 연구개발비는?"
    assert model.users == []
