"""Tool calling in the model-call layer (task 6b.4, ADR 0061): one tool definition for both providers,
model-written inputs validated in code, the whole-loop fallback, a budget that reserves before each try
and is safe from parallel branches, and the cancel flag. Provider replies are recorded API shapes played
through stand-in HTTP transports (no network, no API key; SPEC §7)."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import anthropic
import httpx2
import openai
import pytest

from backend.llm import call as llm
from backend.llm import prompts, settings
from backend.llm.call import (
    AnthropicProvider,
    Budget,
    BudgetExceeded,
    Cancelled,
    LLMStop,
    LLMUnavailable,
    OpenAIProvider,
    Refusal,
    Reply,
    SchemaError,
    StrictOutput,
    TimedOut,
    Transient,
    Usage,
)
from backend.llm.settings import ModelSpec, Price, RoleSpec
from backend.llm.tools import Tool, ToolConversation, ToolResult, ToolSet, ToolTurn, call_tools


class SearchInput(StrictOutput):
    query: str
    company: str | None


class FinancialsInput(StrictOutput):
    company: str
    years: list[int]


SEARCH = Tool("search_filings", "Search the filings for passages.", SearchInput)
FINANCIALS = Tool("get_financials", "Read figures from the financial statements.", FinancialsInput)
TOOLS = ToolSet((SEARCH, FINANCIALS))


# ---------------------------------------------------------------- tool definitions


def test_one_definition_gives_each_providers_strict_tool_schema():
    a = SEARCH.anthropic_param()
    assert a["name"] == "search_filings" and a["description"].startswith("Search")
    assert a["strict"] is True
    assert a["input_schema"]["additionalProperties"] is False
    assert set(a["input_schema"]["required"]) == {"query", "company"}

    o = SEARCH.openai_param()
    assert o["type"] == "function" and o["name"] == "search_filings" and o["strict"] is True
    assert o["parameters"]["additionalProperties"] is False
    assert set(o["parameters"]["required"]) == {"query", "company"}


def test_a_tool_input_outside_what_both_providers_enforce_is_refused():
    from pydantic import BaseModel

    class Loose(BaseModel):
        query: str

    with pytest.raises(ValueError, match="extra"):
        Tool("loose", "d", Loose)


@pytest.mark.parametrize("name", ["has space", "", "x" * 65, "한글"])
def test_a_tool_name_must_be_a_plain_identifier(name):
    with pytest.raises(ValueError, match="name"):
        Tool(name, "d", SearchInput)


def test_a_tool_set_refuses_two_tools_of_one_name_and_keeps_its_order():
    with pytest.raises(ValueError, match="search_filings"):
        ToolSet((SEARCH, SEARCH))
    assert [t["name"] for t in TOOLS.anthropic()] == ["search_filings", "get_financials"]
    assert [t["name"] for t in TOOLS.openai()] == ["search_filings", "get_financials"]
    assert len(TOOLS.sha256) == 64
    assert ToolSet((FINANCIALS, SEARCH)).sha256 != TOOLS.sha256


# ---------------------------------------------------------------- Anthropic (recorded shapes)


def anthropic_message(content: list[dict], stop: str) -> dict:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {
            "input_tokens": 300,
            "output_tokens": 80,
            "cache_read_input_tokens": 1500,
            "cache_creation_input_tokens": 200,
        },
    }


THINKING = {"type": "thinking", "thinking": "", "signature": "sig-abc"}


def tool_use(call_id: str, name: str, payload: dict) -> dict:
    return {"type": "tool_use", "id": call_id, "name": name, "input": payload}


def anthropic_provider(body: dict, seen: list | None = None):
    def handle(request):
        if seen is not None:
            seen.append(json.loads(request.content))
        return httpx2.Response(200, json=body)

    client = anthropic.Anthropic(
        api_key="test",
        max_retries=0,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handle)),
    )
    return AnthropicProvider(client)


def turn_on(provider, conversation: ToolConversation, spec: ModelSpec | None = None) -> Reply[ToolTurn]:
    spec = spec or settings.ROLES["research"].primary
    return provider.complete_tools(spec, "fixed part", TOOLS, conversation, 5.0)


def test_anthropic_one_tool_call_is_read_and_validated():
    seen: list = []
    body = anthropic_message(
        [THINKING, tool_use("toolu_1", "search_filings", {"query": "배당", "company": "005930"})], "tool_use"
    )
    conversation = ToolConversation("삼성전자 배당 정책은?")

    reply = turn_on(anthropic_provider(body, seen), conversation)

    turn = reply.parsed
    assert [(c.id, c.name, c.input) for c in turn.calls] == [
        ("toolu_1", "search_filings", SearchInput(query="배당", company="005930"))
    ]
    assert turn.text == "" and turn.invalid == 0 and turn.ended is False
    assert reply.usage == Usage(300, 80, cache_read_tokens=1500, cache_write_tokens=200)
    sent = seen[0]
    # tools come first in the cached prefix, in the set's order, then the cached system block
    assert [t["name"] for t in sent["tools"]] == ["search_filings", "get_financials"]
    assert all(t["strict"] is True for t in sent["tools"])
    assert sent["system"] == [{"type": "text", "text": "fixed part", "cache_control": {"type": "ephemeral"}}]
    assert sent["tool_choice"] == {"type": "auto"}
    assert sent["messages"] == [{"role": "user", "content": "삼성전자 배당 정책은?"}]
    assert sent["output_config"] == {"effort": "medium"}
    assert "thinking" not in sent and "temperature" not in sent


def test_anthropic_parallel_calls_go_back_as_one_user_message_with_every_result():
    seen: list = []
    body = anthropic_message(
        [
            THINKING,
            tool_use("toolu_1", "search_filings", {"query": "배당", "company": None}),
            tool_use("toolu_2", "get_financials", {"company": "005930", "years": [2024, 2025]}),
        ],
        "tool_use",
    )
    provider = anthropic_provider(body, seen)
    conversation = ToolConversation("질문")

    reply = turn_on(provider, conversation)
    conversation.record(reply.parsed, provider="anthropic")
    conversation.add_results(
        [ToolResult("toolu_1", "passage text"), ToolResult("toolu_2", "no figures", is_error=True)]
    )
    turn_on(provider, conversation)

    assert [c.name for c in reply.parsed.calls] == ["search_filings", "get_financials"]
    assert reply.parsed.calls[1].input == FinancialsInput(company="005930", years=[2024, 2025])
    second = seen[1]["messages"]
    assert second[0] == {"role": "user", "content": "질문"}
    # the assistant turn goes back whole, thinking block and signature included
    assert second[1]["role"] == "assistant"
    assert second[1]["content"][0] == THINKING
    assert [b["id"] for b in second[1]["content"][1:]] == ["toolu_1", "toolu_2"]
    assert second[2] == {
        "role": "user",
        "content": [
            {"type": "tool_result", "tool_use_id": "toolu_1", "content": "passage text"},
            {"type": "tool_result", "tool_use_id": "toolu_2", "content": "no figures", "is_error": True},
        ],
    }
    assert len(second) == 3


def test_anthropic_text_ending_has_no_calls():
    body = anthropic_message([THINKING, {"type": "text", "text": "충분합니다."}], "end_turn")

    turn = turn_on(anthropic_provider(body), ToolConversation("q")).parsed

    assert turn.calls == [] and turn.text == "충분합니다." and turn.ended is True


def test_anthropic_refusal_and_cut_off_carry_their_usage():
    with pytest.raises(Refusal) as refused:
        turn_on(anthropic_provider(anthropic_message([], "refusal")), ToolConversation("q"))
    assert refused.value.usage.input_tokens == 300

    cut = anthropic_message([tool_use("toolu_1", "search_filings", {"query": "x"})], "max_tokens")
    with pytest.raises(SchemaError, match="max_tokens") as cut_off:
        turn_on(anthropic_provider(cut), ToolConversation("q"))
    assert cut_off.value.usage.output_tokens == 80


def test_anthropic_invalid_inputs_become_tool_errors_counted_and_never_run():
    body = anthropic_message(
        [
            tool_use("toolu_1", "search_filings", {"query": 3, "company": None}),  # wrong type
            tool_use("toolu_2", "get_financials", {"company": "x", "years": [2024], "extra": 1}),
            tool_use("toolu_3", "drop_table", {}),  # no such tool
            tool_use("toolu_4", "search_filings", {"query": "ok", "company": None}),
        ],
        "tool_use",
    )

    turn = turn_on(anthropic_provider(body), ToolConversation("q")).parsed

    assert turn.invalid == 3
    assert [c.valid for c in turn.calls] == [False, False, False, True]
    assert all(c.input is None for c in turn.calls[:3])
    assert "query" in turn.calls[0].error and "string_type" in turn.calls[0].error
    assert "extra" in turn.calls[1].error
    assert "unknown tool" in turn.calls[2].error and "drop_table" in turn.calls[2].error
    results = turn.error_results()
    assert [(r.call_id, r.is_error) for r in results] == [
        ("toolu_1", True),
        ("toolu_2", True),
        ("toolu_3", True),
    ]


def test_a_tool_error_never_echoes_the_values_the_model_sent():
    body = anthropic_message(
        [tool_use("toolu_1", "search_filings", {"query": ["SECRET-VALUE"], "company": None})], "tool_use"
    )

    turn = turn_on(anthropic_provider(body), ToolConversation("q")).parsed

    assert "SECRET-VALUE" not in turn.calls[0].error


# ---------------------------------------------------------------- OpenAI Responses (recorded shapes)


REASONING = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "enc-xyz"}


def function_call(call_id: str, name: str, arguments: str) -> dict:
    return {
        "type": "function_call",
        "id": f"fc_{call_id}",
        "call_id": call_id,
        "name": name,
        "arguments": arguments,
        "status": "completed",
    }


def openai_response(output: list[dict], status: str = "completed") -> dict:
    return {
        "id": "resp_1",
        "object": "response",
        "created_at": 1,
        "model": "gpt-5-mini-2025-08-07",
        "status": status,
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
        "output": output,
        "usage": {
            "input_tokens": 1000,
            "input_tokens_details": {"cached_tokens": 600},
            "output_tokens": 50,
            "output_tokens_details": {"reasoning_tokens": 30},
            "total_tokens": 1050,
        },
    }


def message(content: list[dict]) -> dict:
    return {"type": "message", "id": "m1", "role": "assistant", "status": "completed", "content": content}


def openai_provider(body: dict, seen: list | None = None):
    def handle(request):
        if seen is not None:
            seen.append(json.loads(request.content))
        return httpx2.Response(200, json=body)

    client = openai.OpenAI(
        api_key="test",
        max_retries=0,
        http_client=openai.DefaultHttpxClient(transport=httpx2.MockTransport(handle)),
    )
    return OpenAIProvider(client)


FALLBACK_SPEC = settings.ROLES["research"].fallback


def test_openai_one_tool_call_keeps_the_reasoning_item_for_the_next_turn():
    seen: list = []
    body = openai_response(
        [REASONING, function_call("call_1", "search_filings", '{"query":"배당","company":"005930"}')]
    )
    provider = openai_provider(body, seen)
    conversation = ToolConversation("삼성전자 배당 정책은?")

    reply = turn_on(provider, conversation, FALLBACK_SPEC)
    conversation.record(reply.parsed, provider="openai")
    conversation.add_results([ToolResult("call_1", "passage text")])
    turn_on(provider, conversation, FALLBACK_SPEC)

    turn = reply.parsed
    assert [(c.id, c.input) for c in turn.calls] == [("call_1", SearchInput(query="배당", company="005930"))]
    assert reply.usage == Usage(input_tokens=400, output_tokens=50, cache_read_tokens=600)
    first = seen[0]
    assert [t["name"] for t in first["tools"]] == ["search_filings", "get_financials"]
    assert all(t["strict"] is True and t["type"] == "function" for t in first["tools"])
    assert first["instructions"] == "fixed part"
    assert first["input"] == [{"role": "user", "content": "삼성전자 배당 정책은?"}]
    assert first["include"] == ["reasoning.encrypted_content"]
    assert first["store"] is False and first["tool_choice"] == "auto"
    assert first["parallel_tool_calls"] is True
    assert first["reasoning"] == {"effort": "medium"}
    assert first["max_output_tokens"] == FALLBACK_SPEC.max_tokens
    second = seen[1]["input"]
    assert second[1]["type"] == "reasoning" and second[1]["encrypted_content"] == "enc-xyz"
    assert second[2]["type"] == "function_call" and second[2]["call_id"] == "call_1"
    assert second[3] == {"type": "function_call_output", "call_id": "call_1", "output": "passage text"}


def test_openai_parallel_calls_and_an_error_result():
    body = openai_response(
        [
            REASONING,
            function_call("call_1", "search_filings", '{"query":"a","company":null}'),
            function_call("call_2", "get_financials", '{"company":"005930","years":[2025]}'),
        ]
    )
    conversation = ToolConversation("q")

    turn = turn_on(openai_provider(body), conversation, FALLBACK_SPEC).parsed
    conversation.record(turn, provider="openai")
    conversation.add_results([ToolResult("call_1", "ok"), ToolResult("call_2", "failed", is_error=True)])

    assert [c.id for c in turn.calls] == ["call_1", "call_2"]
    outputs = [i for i in conversation.history if i.get("type") == "function_call_output"]
    assert outputs[1] == {"type": "function_call_output", "call_id": "call_2", "output": "Error: failed"}


def test_openai_text_ending_has_no_calls():
    body = openai_response([REASONING, message([{"type": "output_text", "text": "done", "annotations": []}])])

    turn = turn_on(openai_provider(body), ToolConversation("q"), FALLBACK_SPEC).parsed

    assert turn.calls == [] and turn.text == "done" and turn.ended is True


def test_openai_refusal_and_cut_off_carry_their_usage():
    refused = openai_response([message([{"type": "refusal", "refusal": "no"}])])
    with pytest.raises(Refusal) as err:
        turn_on(openai_provider(refused), ToolConversation("q"), FALLBACK_SPEC)
    assert err.value.usage.cache_read_tokens == 600

    cut = openai_response([REASONING], status="incomplete")
    with pytest.raises(SchemaError):
        turn_on(openai_provider(cut), ToolConversation("q"), FALLBACK_SPEC)


def test_openai_invalid_inputs_become_tool_errors():
    body = openai_response(
        [
            function_call("call_1", "search_filings", '{"query":'),  # not JSON
            function_call("call_2", "get_financials", '{"company":"x","years":"2025"}'),
            function_call("call_3", "search_filings", '{"query":"ok","company":null}'),
        ]
    )

    turn = turn_on(openai_provider(body), ToolConversation("q"), FALLBACK_SPEC).parsed

    assert turn.invalid == 2 and [c.valid for c in turn.calls] == [False, False, True]
    assert "JSON" in turn.calls[0].error and "years" in turn.calls[1].error


# ---------------------------------------------------------------- call_tools: retries, fallback, record


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class FakeToolProvider:
    """Plays a script of ToolTurn replies or exceptions; records what each try was sent."""

    def __init__(self, name: str, script: list[Any], before: Any = None):
        self.name = name
        self.script = list(script)
        self.calls: list[dict] = []
        self.before = before  # called inside each try, e.g. to block it

    def complete_tools(self, spec, system, tools, conversation, timeout):
        self.calls.append({"model": spec.model, "turns": conversation.turns, "timeout": timeout})
        if self.before:
            self.before()
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


PRICE = Price(input=1.0, output=2.0, cache_read=0.1, cache_write=1.25)
PRIMARY = ModelSpec("anthropic", "primary-model", "medium", 1000, PRICE)
FALLBACK = ModelSpec("openai", "fallback-model", "medium", 1000, PRICE)
ROLE = RoleSpec("research", PRIMARY, FALLBACK, deadline_s=20.0)
PROMPT = prompts.Prompt(name="research", path=Path("research.md"), text="fixed", sha256="0" * 64)


def tool_reply(calls: int = 1, invalid: int = 0, model: str = "served", **usage) -> Reply[ToolTurn]:
    from backend.llm.tools import ToolCall

    items = [ToolCall(f"c{i}", "search_filings", SearchInput(query="q", company=None)) for i in range(calls)]
    items += [ToolCall(f"bad{i}", "search_filings", None, error="query: string_type") for i in range(invalid)]
    turn = ToolTurn(calls=items, text="", ended=not items, history=[{"role": "assistant", "content": []}])
    return Reply(
        parsed=turn, usage=Usage(**({"input_tokens": 1000, "output_tokens": 500} | usage)), served_model=model
    )


def run_tools(primary, fallback=None, conversation=None, budgets=None, clock=None, role=ROLE):
    clock = clock or FakeClock()
    providers = {"anthropic": primary}
    if fallback:
        providers["openai"] = fallback
    return call_tools(
        role,
        prompt=PROMPT,
        tools=TOOLS,
        conversation=conversation if conversation is not None else ToolConversation("q"),
        providers=providers,
        budgets=budgets if budgets is not None else [Budget("q", max_usd=10.0)],
        clock=clock,
        sleep=getattr(clock, "sleep", time.sleep),
    )


def test_a_tool_turn_returns_its_calls_cost_and_binds_the_conversation():
    budget = Budget("question", max_usd=1.0)
    conversation = ToolConversation("q")

    result = run_tools(
        FakeToolProvider("anthropic", [tool_reply(calls=2)]), conversation=conversation, budgets=[budget]
    )

    assert [c.id for c in result.output.calls] == ["c0", "c1"]
    assert result.provider == "anthropic" and result.fallback_used is False and result.role == "research"
    assert result.cost_usd == pytest.approx((1000 + 500 * 2) / 1e6)
    assert budget.spent_usd == pytest.approx(result.cost_usd)
    assert conversation.provider == "anthropic" and conversation.turns == 1
    assert conversation.history == [{"role": "assistant", "content": []}]
    assert budget.summary()["calls"] == {"research": 1}


def test_invalid_tool_inputs_are_counted_per_role_in_every_budget():
    question, eval_run = Budget("question", max_usd=1.0), Budget("run", max_usd=5.0)

    run_tools(FakeToolProvider("anthropic", [tool_reply(calls=1, invalid=2)]), budgets=[question, eval_run])

    assert question.summary()["invalid_tool_inputs"] == {"research": 2}
    assert eval_run.summary()["invalid_tool_inputs"] == {"research": 2}


def test_a_passing_error_is_retried_within_the_role_deadline():
    clock = FakeClock()
    primary = FakeToolProvider("anthropic", [Transient("529"), tool_reply()])

    result = run_tools(primary, clock=clock)

    assert result.attempts == 2 and len(clock.sleeps) == 1
    assert primary.calls[0]["timeout"] == pytest.approx(20.0)


def test_a_fresh_loop_falls_back_and_stays_on_the_fallback():
    conversation = ToolConversation("q")
    fallback = FakeToolProvider("openai", [tool_reply(model="gpt"), tool_reply(model="gpt")])

    first = run_tools(FakeToolProvider("anthropic", [TimedOut("slow")]), fallback, conversation)
    conversation.add_results([ToolResult("c0", "passage")])
    primary = FakeToolProvider("anthropic", [tool_reply()])
    second = run_tools(primary, fallback, conversation)

    assert first.fallback_used is True and conversation.provider == "openai"
    assert second.provider == "openai" and second.fallback_used is True
    assert primary.calls == []  # a bound loop never goes back to the primary


def test_a_bound_loop_that_fails_does_not_switch_mid_loop_and_restarts_on_the_fallback():
    conversation = ToolConversation("opening question")
    run_tools(FakeToolProvider("anthropic", [tool_reply()]), conversation=conversation)
    conversation.add_results([ToolResult("c0", "passage")])
    fallback = FakeToolProvider("openai", [tool_reply()])

    with pytest.raises(LLMUnavailable):
        run_tools(FakeToolProvider("anthropic", [TimedOut("slow")]), fallback, conversation)
    assert fallback.calls == []  # tool histories don't move between providers (ADR 0061 decision 2)

    restarted = conversation.restart_on("openai")
    result = run_tools(FakeToolProvider("anthropic", []), fallback, restarted)

    assert restarted.user == "opening question" and restarted.provider == "openai"
    assert fallback.calls[0]["turns"] == 0
    assert result.fallback_used is True and restarted.turns == 1


def test_a_failed_turn_leaves_the_conversation_unchanged():
    conversation = ToolConversation("q")

    with pytest.raises(LLMUnavailable):
        run_tools(
            FakeToolProvider("anthropic", [Refusal("no")]),
            FakeToolProvider("openai", [SchemaError("x")]),
            conversation,
        )

    assert conversation.provider is None and conversation.turns == 0 and conversation.history == []


def test_a_turn_with_unanswered_calls_is_refused_before_any_try():
    conversation = ToolConversation("q")
    run_tools(FakeToolProvider("anthropic", [tool_reply()]), conversation=conversation)
    primary = FakeToolProvider("anthropic", [tool_reply()])

    with pytest.raises(ValueError, match="add_results"):
        run_tools(primary, conversation=conversation)
    assert primary.calls == []
    with pytest.raises(ValueError, match="exactly once"):
        conversation.add_results([ToolResult("c0", "a"), ToolResult("c0", "b")])


def test_a_loop_pinned_to_a_provider_the_role_lacks_is_refused():
    with pytest.raises(ValueError, match="no model on"):
        run_tools(FakeToolProvider("anthropic", []), conversation=ToolConversation("q", provider="mistral"))


def test_a_turn_from_another_provider_cannot_join_a_bound_loop():
    conversation = ToolConversation("q", provider="anthropic")

    with pytest.raises(ValueError, match="runs on anthropic"):
        conversation.record(tool_reply(calls=0).parsed, provider="openai")


def test_a_bug_inside_a_try_releases_its_reservation_and_propagates():
    budget = Budget("question", max_usd=1.0)

    def boom():
        raise KeyError("bug")

    with pytest.raises(KeyError):
        run_tools(FakeToolProvider("anthropic", [tool_reply()], before=boom), budgets=[budget])
    assert budget.reserved_usd == 0.0 and budget.in_flight == 0


def test_provider_errors_on_a_tool_turn_are_sorted_like_structured_calls():
    def failing(sdk, provider_cls, status, body):
        def handle(request):
            return httpx2.Response(status, json=body)

        transport = httpx2.MockTransport(handle)
        client_cls = sdk.Anthropic if sdk is anthropic else sdk.OpenAI
        client = client_cls(
            api_key="t", max_retries=0, http_client=sdk.DefaultHttpxClient(transport=transport)
        )
        return provider_cls(client)

    overloaded = {"type": "error", "error": {"type": "overloaded_error", "message": "m"}}
    with pytest.raises(Transient):
        turn_on(failing(anthropic, AnthropicProvider, 529, overloaded), ToolConversation("q"))
    no_credit = {
        "error": {
            "message": "m",
            "type": "insufficient_quota",
            "param": None,
            "code": "credit_balance_exhausted",
        }
    }
    with pytest.raises(llm.BillingOrAuth):
        turn_on(failing(openai, OpenAIProvider, 429, no_credit), ToolConversation("q"), FALLBACK_SPEC)


def test_results_before_any_turn_are_refused():
    with pytest.raises(ValueError, match="turn"):
        ToolConversation("q").add_results([ToolResult("c0", "x")])


def test_the_research_role_follows_adr_0061():
    role = settings.ROLES["research"]
    assert role.primary.model == settings.HAIKU and role.primary.effort == "medium"
    assert role.primary.max_tokens == 3000 and role.deadline_s == 20
    assert role.fallback is not None and role.fallback.model == settings.GPT5_MINI
    assert role.fallback.effort == "medium" and role.fallback.max_tokens == 3000


def test_tool_turns_are_traced_without_raw_provider_items():
    turn = tool_reply(calls=1, invalid=1).parsed

    trace = turn.trace()

    assert trace["calls"][0] == {
        "id": "c0",
        "name": "search_filings",
        "input": {"query": "q", "company": None},
    }
    assert trace["calls"][1]["error"] == "query: string_type" and trace["invalid"] == 1
    assert "history" not in trace


# ---------------------------------------------------------------- the budget: reserve, wait, cancel


def test_a_reservation_prices_the_whole_prompt_at_the_cache_write_rate_plus_max_output():
    assert llm.reserve_usd(PRIMARY, prompt_chars=4000) == pytest.approx((4000 * 1.25 + 1000 * 2.0) / 1e6)
    long_price = Price(input=5.0, output=10.0, cache_read=0.5, cache_write=6.25)
    spec = replace(PRIMARY, price=replace(PRICE, long_threshold=100_000, long=long_price))
    assert llm.reserve_usd(spec, prompt_chars=100_001) == pytest.approx((100_001 * 6.25 + 1000 * 10.0) / 1e6)


def test_a_try_reserves_before_it_starts_and_the_actual_cost_replaces_it():
    budget = Budget("question", max_usd=1.0)
    seen: list[float] = []
    primary = FakeToolProvider("anthropic", [tool_reply()], before=lambda: seen.append(budget.reserved_usd))

    result = run_tools(primary, budgets=[budget])

    assert seen[0] > (1000 * 2.0) / 1e6  # at least max_tokens at the output price was held
    assert budget.reserved_usd == 0.0 and budget.spent_usd == pytest.approx(result.cost_usd)


def test_structured_calls_reserve_too():
    budget = Budget("question", max_usd=0.0015)  # less than max_tokens alone could cost

    class Answer(StrictOutput):
        text: str

    class Never:
        name = "anthropic"
        calls = 0

        def complete(self, *args):
            Never.calls += 1
            raise AssertionError("must not start")

    with pytest.raises(BudgetExceeded, match="question"):
        llm.call(
            ROLE, prompt=PROMPT, user="u", schema=Answer, providers={"anthropic": Never()}, budgets=[budget]
        )
    assert Never.calls == 0 and budget.reserved_usd == 0.0


def test_a_reservation_that_cannot_fit_with_nothing_in_flight_stops_before_the_call():
    budget = Budget("question", max_usd=0.002)
    primary = FakeToolProvider("anthropic", [tool_reply()])

    with pytest.raises(BudgetExceeded):
        run_tools(primary, budgets=[budget])
    assert primary.calls == [] and budget.reserved_usd == 0.0


def test_a_try_that_fails_without_tokens_releases_its_reservation():
    budget = Budget("question", max_usd=1.0)

    run_tools(
        FakeToolProvider("anthropic", [TimedOut("slow")]),
        FakeToolProvider("openai", [tool_reply()]),
        budgets=[budget],
    )

    assert budget.reserved_usd == 0.0


def test_a_call_that_does_not_fit_waits_for_calls_in_flight_then_runs():
    # each reservation is ~$0.0023; the cap holds one at a time, and each actual cost is tiny
    budget = Budget("question", max_usd=0.004)
    started_a, release_a = threading.Event(), threading.Event()
    order: list[str] = []

    def block_a():
        order.append("a start")
        started_a.set()
        assert release_a.wait(5)

    a = FakeToolProvider("anthropic", [tool_reply(input_tokens=10, output_tokens=10)], before=block_a)
    b = FakeToolProvider(
        "anthropic", [tool_reply(input_tokens=10, output_tokens=10)], before=lambda: order.append("b start")
    )
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=2) as pool:
        fa = pool.submit(run_tools, a, budgets=[budget], clock=time.monotonic)
        assert started_a.wait(5)
        fb = pool.submit(run_tools, b, budgets=[budget], clock=time.monotonic)
        time.sleep(0.2)
        assert order == ["a start"]  # b is waiting for a's reservation to settle
        release_a.set()
        fa.result(timeout=5)
        fb.result(timeout=5)  # raises here if b failed

    assert order == ["a start", "b start"]
    assert budget.reserved_usd == 0.0 and budget.spent_usd < budget.max_usd


def test_parallel_branches_never_jointly_pass_the_cap():
    budget = Budget("question", max_usd=0.02)
    lock = threading.Lock()
    in_flight_peak: list[float] = []

    def each_try():
        with lock:
            in_flight_peak.append(budget.spent_usd + budget.reserved_usd)
        time.sleep(0.005)

    def one_branch(_):
        # each try reserves ~$0.0023 and costs its full reservation-sized amount
        provider = FakeToolProvider(
            "anthropic", [tool_reply(input_tokens=200, output_tokens=1000)], before=each_try
        )
        try:
            run_tools(provider, budgets=[budget], clock=time.monotonic)
            return "ran"
        except BudgetExceeded:
            return "stopped"

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(one_branch, range(30)))

    assert "ran" in outcomes and "stopped" in outcomes
    assert budget.spent_usd <= budget.max_usd
    assert max(in_flight_peak) <= budget.max_usd + 1e-12
    assert budget.reserved_usd == 0.0


def test_a_cancelled_question_starts_no_call():
    budget = Budget("question", max_usd=1.0)
    budget.cancel()
    primary = FakeToolProvider("anthropic", [tool_reply()])

    with pytest.raises(Cancelled):
        run_tools(primary, budgets=[budget])
    assert primary.calls == [] and issubclass(Cancelled, LLMStop)


def test_cancelling_during_a_try_stops_its_retry_and_its_fallback():
    budget = Budget("question", max_usd=1.0)
    primary = FakeToolProvider("anthropic", [Transient("529"), tool_reply()], before=budget.cancel)
    fallback = FakeToolProvider("openai", [tool_reply()])

    with pytest.raises(Cancelled):
        run_tools(primary, fallback, budgets=[budget])
    assert len(primary.calls) == 1 and fallback.calls == []
    assert budget.reserved_usd == 0.0


def test_cancelling_wakes_a_call_waiting_for_room():
    budget = Budget("question", max_usd=0.004)
    started, release = threading.Event(), threading.Event()

    def hold():
        started.set()
        assert release.wait(5)

    holder = FakeToolProvider("anthropic", [tool_reply(input_tokens=10, output_tokens=10)], before=hold)
    waiting = FakeToolProvider("anthropic", [tool_reply()])
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=2) as pool:
        held = pool.submit(run_tools, holder, budgets=[budget], clock=time.monotonic)
        assert started.wait(5)
        waiter = pool.submit(run_tools, waiting, budgets=[budget], clock=time.monotonic)
        time.sleep(0.1)
        budget.cancel()
        assert isinstance(waiter.exception(timeout=2), Cancelled)  # woken, not left waiting
        release.set()
        held.result(timeout=5)  # the try in flight runs to its end

    assert waiting.calls == []


def test_the_summary_shows_reservations_are_settled_and_the_cancel_flag():
    budget = Budget("question", max_usd=1.0)
    budget.cancel()

    summary = budget.summary()

    assert summary["cancelled"] is True and summary["invalid_tool_inputs"] == {}


# ---------------------------------------------------------------- replies recorded from the live API

RECORDED = Path(__file__).parent / "fixtures" / "llm_tools"


def test_a_recorded_haiku_loop_replays_parallel_calls_then_a_text_ending():
    """Two real Claude Haiku 5.5 turns (2026-12-03, a live smoke of this adapter): two parallel calls,
    then the answer; the second turn read the first one's prefix from the cache."""
    bodies = [json.loads((RECORDED / f"anthropic_turn{n}.json").read_text()) for n in (1, 2)]
    seen: list = []

    def handle(request):
        seen.append(json.loads(request.content))
        return httpx2.Response(200, json=bodies[len(seen) - 1])

    provider = AnthropicProvider(
        anthropic.Anthropic(
            api_key="test",
            max_retries=0,
            http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handle)),
        )
    )
    conversation = ToolConversation("question", provider="anthropic")

    first = turn_on(provider, conversation).parsed
    conversation.record(first, provider="anthropic")
    conversation.add_results([ToolResult(c.id, "result") for c in first.calls])
    second = turn_on(provider, conversation)

    assert [(c.name, c.valid) for c in first.calls] == [("get_financials", True), ("search_filings", True)]
    assert first.calls[0].input == FinancialsInput(company="005930", years=[2024, 2025])
    resent = seen[1]["messages"][1]["content"]
    assert resent[0]["type"] == "thinking" and resent[0]["signature"] == bodies[0]["content"][0]["signature"]
    assert second.parsed.ended is True and second.parsed.text.startswith("삼성전자")
    assert second.usage.cache_read_tokens == 739


def test_a_recorded_gpt5_mini_loop_replays_parallel_calls_then_a_text_ending():
    """Two real gpt-5-mini turns (2026-12-03, `call_tools` on the research role pinned to OpenAI): two
    parallel calls, then the answer; the encrypted reasoning item goes back with the tool outputs."""
    bodies = [json.loads((RECORDED / f"openai_turn{n}.json").read_text()) for n in (1, 2)]
    seen: list = []

    def handle(request):
        seen.append(json.loads(request.content))
        return httpx2.Response(200, json=bodies[len(seen) - 1])

    provider = OpenAIProvider(
        openai.OpenAI(
            api_key="test",
            max_retries=0,
            http_client=openai.DefaultHttpxClient(transport=httpx2.MockTransport(handle)),
        )
    )
    conversation = ToolConversation("question", provider="openai")

    first = turn_on(provider, conversation, FALLBACK_SPEC)
    conversation.record(first.parsed, provider="openai")
    conversation.add_results([ToolResult(c.id, "result") for c in first.parsed.calls])
    second = turn_on(provider, conversation, FALLBACK_SPEC)

    calls = first.parsed.calls
    assert [(c.name, c.valid) for c in calls] == [("get_financials", True), ("search_filings", True)]
    assert calls[0].input == FinancialsInput(company="005930", years=[2024, 2025])
    assert first.usage == Usage(input_tokens=222, output_tokens=336)
    assert first.served_model.startswith("gpt-5-mini")
    resent = seen[1]["input"]
    assert resent[1]["type"] == "reasoning"
    assert resent[1]["encrypted_content"] == bodies[0]["output"][0]["encrypted_content"]
    assert [i["call_id"] for i in resent if i.get("type") == "function_call_output"] == [c.id for c in calls]
    assert second.parsed.ended is True and second.parsed.text.startswith("삼성전자")


# ---- a note from code after an ended turn (task 6b.9's evidence retry) -------------------------------


def _ended(conversation, provider, history):
    from backend.llm.tools import ToolTurn

    conversation.record(ToolTurn([], "", True, history), provider=provider)


def test_a_note_follows_an_ended_turn_as_the_users_message():
    c = ToolConversation("q")
    _ended(c, "anthropic", [{"role": "assistant", "content": [{"type": "text", "text": "다 찾았습니다"}]}])

    c.add_note("check again")

    assert c.anthropic_messages()[-1] == {"role": "user", "content": "check again"}
    assert c.anthropic_messages()[-2]["content"] == [{"type": "text", "text": "다 찾았습니다"}]


def test_an_anthropic_ended_turn_without_text_gets_a_placeholder_before_the_note():
    c = ToolConversation("q")
    thinking = {"type": "thinking", "thinking": "…", "signature": "s"}
    _ended(c, "anthropic", [{"role": "assistant", "content": [thinking]}])

    c.add_note("check again")

    assert c.anthropic_messages()[-2]["content"] == [thinking, {"type": "text", "text": "(no reply)"}]


def test_an_openai_turn_ending_on_a_reasoning_item_gets_an_assistant_message_before_the_note():
    c = ToolConversation("q")
    _ended(c, "openai", [{"type": "reasoning", "id": "r1", "encrypted_content": "x"}])

    c.add_note("check again")

    assert c.openai_input()[-2:] == [
        {"role": "assistant", "content": "(no reply)"},
        {"role": "user", "content": "check again"},
    ]


def test_a_note_needs_an_ended_turn():
    with pytest.raises(ValueError):
        ToolConversation("q").add_note("x")
