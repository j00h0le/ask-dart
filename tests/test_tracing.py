"""Langfuse traces (task 6a.16, ADR 0045): one trace per question with every node, model call, cost,
latency and the run record, and nothing the ADR excludes. Spans go to an in-memory exporter; nothing is
sent anywhere."""

from __future__ import annotations

import json
import logging
import os
import uuid

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from backend import tracing
from backend.agent.graph import answer_question
from backend.llm.call import BadRequest, Reply, Usage
from backend.memory.checkpointer import new_checkpointer
from tests.test_graph import DRAFT, QUESTION, Provider, deps
from tests.test_understand import form

SECRET = "sk-ant-test-not-a-real-key-123456"


@pytest.fixture
def spans(monkeypatch):
    """A Langfuse client writing to memory; `spans()` flushes and returns the finished spans, and
    `spans.provider` is its tracer provider (for spans another library would emit)."""

    def finished():
        client.flush()
        return exporter.get_finished_spans()

    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "true")  # the SDK reads it too
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    client = tracing.make_client(
        public_key=f"pk-lf-test-{uuid.uuid4().hex}",  # one client per key in the SDK: a fresh one each test
        secret_key="sk-lf-test",
        base_url="http://127.0.0.1:9",  # never reached: the exporter is in memory
        span_exporter=exporter,
        tracer_provider=provider,
    )
    finished.provider = provider
    monkeypatch.setattr(tracing, "client", lambda: client)
    monkeypatch.setattr(tracing, "_run_record", lambda: {"git": {"commit": "abc123", "dirty": False}})

    yield finished
    client.shutdown()


def by_name(spans, name):
    found = [s for s in spans if s.name == name]
    assert found, f"no span {name!r} among {[s.name for s in spans]}"
    return found


def attr(span, key):
    value = span.attributes.get(f"langfuse.observation.{key}")
    return json.loads(value) if isinstance(value, str) and value[:1] in '{["' else value


def metadata(span):
    """The observation's metadata: v5 writes one JSON-encoded attribute per top-level key."""
    prefix = "langfuse.observation.metadata."
    return {k.removeprefix(prefix): json.loads(v) for k, v in span.attributes.items() if k.startswith(prefix)}


# ---------------------------------------------------------------- the switch


def test_the_suite_runs_with_tracing_forced_off():
    assert os.environ["LANGFUSE_TRACING_ENABLED"] == "false"
    assert tracing.enabled() is False


@pytest.mark.parametrize("flag", ["", "false", "0", "yes", "True "])
def test_only_an_explicit_true_turns_tracing_on(monkeypatch, flag):
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", flag)
    assert tracing.enabled() is (flag.strip().lower() == "true")


def test_no_client_while_the_flag_is_off_even_with_keys(monkeypatch):
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "false")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-x")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-x")
    tracing.client.cache_clear()
    assert tracing.client() is None


def test_the_flag_on_without_keys_warns_and_traces_nothing(monkeypatch, caplog):
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "true")
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "")
    tracing.client.cache_clear()
    try:
        with caplog.at_level(logging.WARNING):
            assert tracing.client() is None
        (record,) = [r for r in caplog.records if r.getMessage() == "tracing_disabled"]
        assert record.fields["missing"] == ["LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"]
    finally:
        tracing.client.cache_clear()


def test_a_question_answers_the_same_with_tracing_off():
    r = answer_question(QUESTION, deps=deps(Provider(form(), DRAFT)))
    assert r.outcome == "answer"


# ---------------------------------------------------------------- what a trace holds


def test_a_question_is_one_trace_with_a_root_its_nodes_and_its_model_calls(spans):
    r = answer_question(QUESTION, deps=deps(Provider(form(), DRAFT)))
    assert r.outcome == "answer"
    got = spans()
    assert len({s.context.trace_id for s in got}) == 1
    (root,) = by_name(got, "answer-question")
    assert root.parent is None
    assert attr(root, "input") == {"question": QUESTION}
    assert attr(root, "output") == r.text
    meta = metadata(root)
    assert meta["outcome"] == "answer"
    assert meta["run"] == {"git": {"commit": "abc123", "dirty": False}}
    assert meta["spend"]["calls"] == {"generate": 1, "understand": 1, "verify": 1}
    assert meta["seconds"] >= 0
    assert root.attributes["langfuse.trace.name"] == "answer-question"

    nodes = ["understand-question", "search-filings", "generate-answer", "verify-answer"]
    for name in nodes:
        (node,) = by_name(got, name)
        assert node.parent is not None and node.parent.span_id == root.context.span_id, name
    assert attr(by_name(got, "search-filings")[0], "type") == "retriever"
    for node, role in zip(nodes[:1] + nodes[2:], ["understand", "generate", "verify"], strict=True):
        (gen,) = by_name(got, f"call-{role}")
        assert gen.parent.span_id == by_name(got, node)[0].context.span_id, role
        assert attr(gen, "type") == "generation"


def test_a_model_call_carries_model_tokens_cache_hits_cost_and_latency(spans):
    class Cached(Provider):
        def complete(self, spec, system, user, schema, timeout):
            reply = super().complete(spec, system, user, schema, timeout)
            return Reply(reply.parsed, Usage(400, 300, cache_read_tokens=1600, cache_write_tokens=0),
                         reply.served_model)  # fmt: skip

    answer_question(QUESTION, deps=deps(Cached(form(), DRAFT)))
    (gen,) = by_name(spans(), "call-understand")
    assert gen.attributes["langfuse.observation.model.name"]
    assert attr(gen, "usage_details") == {
        "input": 400, "output": 300, "cache_read_input_tokens": 1600, "cache_creation_input_tokens": 0,
    }  # fmt: skip
    assert attr(gen, "cost_details")["total"] > 0
    meta = metadata(gen)
    assert meta["role"] == "understand" and meta["prompt"] == "understand"
    assert meta["fallback_used"] is False and meta["attempts"] == 1
    assert meta["latency_s"] >= 0 and len(meta["prompt_sha256"]) == 64
    messages = attr(gen, "input")
    assert [m["role"] for m in messages] == ["system", "user"]
    assert attr(gen, "output")  # the validated structured reply


def test_a_thread_is_a_session(spans):
    memory = new_checkpointer()
    d = deps(Provider(form(), DRAFT))
    d.memory = memory
    answer_question(QUESTION, deps=d, thread_id="thread-1")
    (root,) = by_name(spans(), "answer-question")
    assert root.attributes["session.id"] == "thread-1"


def test_no_api_key_reaches_a_trace(spans, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    answer_question(QUESTION, deps=deps(Provider(form(), DRAFT)))
    for span in spans():
        assert SECRET not in json.dumps(dict(span.attributes), ensure_ascii=False), span.name
        assert not any(SECRET in str(e.attributes) for e in span.events), span.name


def test_a_failed_model_call_is_marked_with_its_error_type_only(spans):
    error = BadRequest(f"provider said: invalid request for key {SECRET}")
    r = answer_question(QUESTION, deps=deps(Provider(form(), DRAFT, error=error)))
    assert r.outcome == "error"
    got = spans()
    (gen,) = by_name(got, "call-understand")
    assert attr(gen, "level") == "ERROR"
    assert SECRET not in str(attr(gen, "status_message"))
    assert attr(gen, "status_message")  # an error type name
    for span in got:
        assert SECRET not in json.dumps(dict(span.attributes), ensure_ascii=False), span.name
        assert not span.events, f"{span.name} recorded an exception event"
    (root,) = by_name(got, "answer-question")
    assert attr(root, "level") == "ERROR"
    meta = metadata(root)
    assert meta["outcome"] == "error" and meta["reason"] == "model_error"


def test_an_ask_back_pause_is_not_an_error(spans):
    memory = new_checkpointer()
    d = deps(Provider(form(companies=["LG"], standalone_question="LG 매출은?")))
    d.memory = memory
    r = answer_question("LG의 2025년 매출은?", deps=d, thread_id="t-ask")
    assert r.outcome == "clarify"
    for span in spans():
        assert attr(span, "level") != "ERROR", span.name


def test_a_broken_trace_client_never_blocks_a_question(monkeypatch):
    class Broken:
        def start_as_current_observation(self, **kwargs):
            raise RuntimeError("exporter down")

    monkeypatch.setattr(tracing, "client", lambda: Broken())
    r = answer_question(QUESTION, deps=deps(Provider(form(), DRAFT)))
    assert r.outcome == "answer"


def test_spans_other_libraries_emit_stay_out_of_the_trace(spans):
    """The Anthropic SDK emits its own GenAI span per request; exported, it would count each call's
    cost twice and add account ids. Only our observations leave."""

    class Instrumented(Provider):
        def complete(self, spec, system, user, schema, timeout):
            tracer = spans.provider.get_tracer("com.anthropic.sdk.python")
            with tracer.start_as_current_span(
                "anthropic.messages.create", attributes={"gen_ai.request.model": spec.model}
            ):
                return super().complete(spec, system, user, schema, timeout)

    answer_question(QUESTION, deps=deps(Instrumented(form(), DRAFT)))
    got = spans()
    assert by_name(got, "call-understand")
    assert not [s for s in got if s.name == "anthropic.messages.create"]


# ---------------------------------------------------------------- never in the way


@pytest.fixture
def flag_on(monkeypatch):
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "true")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-x")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-x")
    tracing.client.cache_clear()
    yield
    tracing.client.cache_clear()


def test_the_flag_on_with_keys_starts_one_client(flag_on, monkeypatch):
    made = []
    monkeypatch.setattr(tracing, "make_client", lambda: made.append(1) or object())
    assert tracing.client() is tracing.client() and made == [1]


def test_a_client_that_fails_to_start_leaves_tracing_off(flag_on, monkeypatch, caplog):
    def broken():
        raise ValueError("bad base url")

    monkeypatch.setattr(tracing, "make_client", broken)
    assert tracing.client() is None
    (record,) = [r for r in caplog.records if r.getMessage() == "tracing_disabled"]
    assert record.fields == {"reason": "ValueError"}


def test_failing_updates_run_records_and_flushes_are_logged_not_raised(monkeypatch, caplog):
    class Broken:
        def update(self, **fields):
            raise RuntimeError("closed")

        def flush(self):
            raise RuntimeError("network down")

    tracing.Observation(Broken()).update(output="x")
    monkeypatch.setattr(tracing, "client", lambda: Broken())
    tracing.flush()

    def no_git():
        raise OSError("no checkout")

    monkeypatch.setattr(tracing, "_run_record", no_git)
    assert tracing.run_record() == {}
    steps = [r.fields["step"] for r in caplog.records if r.getMessage() == "trace_failed"]
    assert steps == ["update", "flush", "run_record"]


def test_flush_without_a_client_does_nothing(monkeypatch):
    monkeypatch.setattr(tracing, "client", lambda: None)
    tracing.flush()
