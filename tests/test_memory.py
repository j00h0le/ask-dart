"""Conversation memory and ask-back (task 6a.10, ADR 0045): threads kept by LangGraph's checkpointer,
follow-ups made standalone by understand from the thread's earlier turns, and ask-back as an
`interrupt` that the visitor's next message resumes. Fake model calls, search and financials."""

from __future__ import annotations

import time
import tomllib
import uuid
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path

import pytest
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from backend.agent import __main__ as agent_cli
from backend.agent.graph import answer_question
from backend.agent.understand import MAX_TURNS, QueryForm, Turn
from backend.agent.verify import ClaimVerdict, Verdicts
from backend.ingest import store
from backend.lean import __main__ as lean_cli
from backend.llm.call import BadRequest, Reply, Usage
from backend.memory.checkpointer import (
    ALLOWED_TYPES,
    SCHEMA,
    forget_old_threads,
    new_checkpointer,
    open_checkpointer,
)
from evals.testset import load_testset
from tests.test_graph import DRAFT, deps
from tests.test_lean_agent import FILING_TEXT, FakeModel, FakeToolbox, call, run, text_reply, tools_reply
from tests.test_retrieve import Search
from tests.test_understand import form

TESTSET = Path(__file__).resolve().parents[1] / "evals" / "testset.jsonl"
DEVELOPMENT = [q for q in load_testset(TESTSET) if q.set == "development"]


class Scripted:
    """Understand answers with the next form in line (and records what it was sent); generate with
    `DRAFT`; verify supports every claim. `fail` makes the next understand call raise."""

    def __init__(self, *forms: QueryForm):
        self.forms = list(forms)
        self.sent: list[str] = []  # the user part of every understand call
        self.schemas: list[type] = []
        self.fail: Exception | None = None
        self.delay = 0.0

    def complete(self, spec, system, user, schema, timeout):
        self.schemas.append(schema)
        if schema is QueryForm:
            self.sent.append(user)
            time.sleep(self.delay)
            if self.fail:
                error, self.fail = self.fail, None
                raise error
            reply = self.forms.pop(0)
        elif schema is Verdicts:
            n = user.count("Claim ")
            reply = Verdicts(verdicts=[ClaimVerdict(claim=i, supported=True, unneeded=[], reason="ok")
                                       for i in range(1, n + 1)])  # fmt: skip
        else:
            reply = DRAFT
        return Reply(reply, Usage(input_tokens=2000, output_tokens=300), spec.model)


def memory_deps(provider):
    d = deps(provider)
    d.memory = new_checkpointer()
    return d


def stored(d, thread: str):
    return d.memory.get_tuple({"configurable": {"thread_id": f"v1:{thread}"}})


def saved(d, thread: str) -> dict:
    return stored(d, thread).checkpoint["channel_values"]


# ---- the store ------------------------------------------------------------------------------


def test_a_checkpoint_holds_only_the_conversation_and_reads_back_under_the_allowlist():
    d = memory_deps(Scripted(form()))
    result = answer_question("삼성전자의 2025년 매출액은?", deps=d, thread_id="t1")
    assert result.outcome == "answer"
    values = saved(d, "t1")
    # the turn's working objects (evidence with its registry and ledger, passages) are never saved
    assert set(values) <= {"question", "turns", "ask"}
    assert values["turns"] == [
        Turn("user", "삼성전자의 2025년 매출액은?"),
        Turn("assistant", result.answer.text),
    ]
    # a serializer that allows only plain values (no types at all) refuses the saved turns, so the
    # allowlist is what lets them back in, and nothing else needs it
    strict = JsonPlusSerializer(allowed_msgpack_modules=None)
    raw = d.memory.serde.dumps_typed(values["turns"])
    assert d.memory.serde.loads_typed(raw) == values["turns"]
    assert strict.loads_typed(raw) != values["turns"]
    assert ALLOWED_TYPES == (("backend.agent.understand", "Turn"),)


def test_without_a_thread_each_question_stands_alone():
    p = Scripted(form(), form())
    d = deps(p)
    answer_question("삼성전자의 2025년 매출액은?", deps=d)
    answer_question("삼성전자의 2025년 매출액은?", deps=d)
    assert all("<history>" not in sent for sent in p.sent)


def test_the_thread_keeps_only_the_latest_turns():
    p = Scripted(*[form() for _ in range(MAX_TURNS)])
    d = memory_deps(p)
    for _ in range(MAX_TURNS):
        answer_question("삼성전자의 2025년 매출액은?", deps=d, thread_id="t")
    assert len(saved(d, "t")["turns"]) == MAX_TURNS


# ---- follow-ups -----------------------------------------------------------------------------

# What the understand model would write for each development follow-up: its standalone rewrite and
# the names it lists. The first turn is asked in the thread, so the rewrite's company and the
# resolvers' reading of it rely on the thread's history.
REWRITES = {
    "fu-001": ("LG화학의 2024년 매출은?", ["LG화학"], "flow"),
    "fu-002": ("LG에너지솔루션의 2025년 연구개발비는?", ["LG에너지솔루션"], "flow"),
    "fu-003": ("세아베스틸지주의 최대주주 지분율은 몇 %야?", ["세아베스틸지주"], "text"),
    "fu-004": ("에이피알의 올해 3분기 영업이익을 작년 같은 분기와 비교하면?", ["에이피알"], "flow"),
    "fu-005": ("클래시스의 감사인은 누구야?", ["클래시스"], "text"),
    "fu-001-en": ("What was LG Chem's revenue in 2024?", ["LG Chem"], "flow"),
    "fu-002-en": ("What was LG Energy Solution's R&D spending in 2025?", ["LG Energy Solution"], "flow"),
}
FOLLOW_UPS = [q for q in DEVELOPMENT if q.id in REWRITES]


def test_every_development_follow_up_is_replayed():
    follow_ups = {q.id for q in DEVELOPMENT if q.turns}
    assert follow_ups == set(REWRITES) | {"fu-006", "fu-006-en"}  # fu-006: the ask-back tests


def _first_form(question, english: bool) -> QueryForm:
    return form(standalone_question=question, companies=[], language="en" if english else "ko")


@pytest.mark.parametrize("q", FOLLOW_UPS, ids=lambda q: q.id)
def test_a_follow_up_in_a_thread_is_made_standalone_from_its_history(q):
    first = q.turns[0].text
    rewrite, names, measure = REWRITES[q.id]
    english = q.language == "en"
    follow = form(
        standalone_question=rewrite, companies=names, measure=measure, language="en" if english else "ko"
    )
    p = Scripted(_first_form(first, english), follow)
    d = memory_deps(p)
    answer_question(first, deps=d, thread_id=q.id)
    result = answer_question(q.question, deps=d, thread_id=q.id)
    assert first in p.sent[1] and "<history>" in p.sent[1]  # the thread's first turn went to the model
    u = result.understanding
    assert u.decision == "proceed"
    assert [c.stock_code for c in u.companies] == list(q.query.companies)
    assert set(u.periods.periods) >= set(q.query.periods)


def test_the_same_follow_up_without_the_thread_has_no_company_to_go_on():
    q = next(q for q in FOLLOW_UPS if q.id == "fu-001")
    rewrite, names, measure = REWRITES[q.id]
    p = Scripted(form(standalone_question=rewrite, companies=names, measure=measure))
    result = answer_question(q.question, deps=memory_deps(p), thread_id="new")
    # with no history, LG화학 was never written by the visitor, so it is not taken from the model
    assert result.outcome == "clarify"


@pytest.mark.parametrize("q", FOLLOW_UPS[:2], ids=lambda q: q.id)
def test_turns_given_by_the_caller_seed_a_new_thread(q):
    rewrite, names, measure = REWRITES[q.id]
    p = Scripted(form(standalone_question=rewrite, companies=names, measure=measure))
    result = answer_question(q.question, q.turns, deps=memory_deps(p), thread_id=q.id)
    assert q.turns[1].text in p.sent[0]
    assert [c.stock_code for c in result.understanding.companies] == list(q.query.companies)


def test_a_refusal_after_an_answer_does_not_bring_back_the_earlier_answer():
    out = form(standalone_question="삼성전자 주가 전망은?", intent="out_of_scope", out_of_scope_reason="전망")
    d = memory_deps(Scripted(form(), out))
    answer_question("삼성전자의 2025년 매출액은?", deps=d, thread_id="t")
    result = answer_question("주가 전망은?", deps=d, thread_id="t")
    assert result.outcome == "refuse" and result.answer is None
    assert saved(d, "t")["turns"][-1] == Turn("assistant", result.text)


def test_a_failed_turn_is_not_remembered_and_the_thread_goes_on():
    p = Scripted(form(), form())
    d = memory_deps(p)
    answer_question("삼성전자의 2025년 매출액은?", deps=d, thread_id="t")
    p.fail = BadRequest("bad request")
    failed = answer_question("그럼 2024년은?", deps=d, thread_id="t")
    assert failed.outcome == "error"
    assert len(saved(d, "t")["turns"]) == 2
    again = answer_question("삼성전자의 2025년 매출액은?", deps=d, thread_id="t")
    assert again.outcome == "answer"
    assert len(saved(d, "t")["turns"]) == 4


def test_turns_given_by_the_caller_never_replace_a_threads_own_history():
    p = Scripted(form(), form())
    d = memory_deps(p)
    first = answer_question("삼성전자의 2025년 매출액은?", deps=d, thread_id="t")
    stale = [Turn("user", "SK하이닉스 매출은?"), Turn("assistant", "SK하이닉스의 매출은 66조원입니다.")]
    answer_question("그럼 영업이익은?", stale, deps=d, thread_id="t")
    assert first.answer.text in p.sent[1] and "SK하이닉스" not in p.sent[1]
    assert saved(d, "t")["turns"][:2] == [
        Turn("user", "삼성전자의 2025년 매출액은?"),
        Turn("assistant", first.answer.text),
    ]


# ---- ask-back -------------------------------------------------------------------------------

CLARIFY = next(q for q in DEVELOPMENT if q.id == "qu-005")  # LG 매출 알려줘
CHOICE = next(q for q in DEVELOPMENT if q.id == "fu-006")  # 화학 쪽


def _ask_form() -> QueryForm:
    return form(standalone_question=CLARIFY.question, companies=["LG"], period_words=[])


def test_an_ask_back_pauses_the_thread_with_the_development_sets_options():
    p = Scripted(_ask_form())
    d = memory_deps(p)
    result = answer_question(CLARIFY.question, deps=d, thread_id="t")
    assert result.outcome == "clarify"
    assert set(result.options) == set(CLARIFY.clarify_options)
    pending = stored(d, "t").pending_writes
    assert any(channel == "__interrupt__" for _, channel, _ in pending)
    assert p.schemas == [QueryForm]  # nothing ran past the pause: no generate, no verify


def test_the_next_message_resumes_the_paused_thread_with_the_visitors_choice():
    resumed = form(standalone_question="LG화학 매출 알려줘", companies=["LG화학"], period_words=[])
    p = Scripted(_ask_form(), resumed)
    d = memory_deps(p)
    asked = answer_question(CLARIFY.question, deps=d, thread_id="t")
    result = answer_question(CHOICE.question, deps=d, thread_id="t")
    # understand ran once more, for the choice, with the question and the ask-back (its options) as history
    assert len(p.sent) == 2
    assert CLARIFY.question in p.sent[1] and "LG화학" in p.sent[1] and CHOICE.question in p.sent[1]
    assert result.answer is not None  # the fake draft is about 삼성전자, so LG화학's is partial
    assert [c.stock_code for c in result.understanding.companies] == list(CHOICE.query.companies)
    assert saved(d, "t")["turns"] == [
        Turn("user", CLARIFY.question),
        Turn("assistant", asked.text),
        Turn("user", CHOICE.question),
        Turn("assistant", result.answer.text),
    ]
    assert not stored(d, "t").pending_writes


def test_a_choice_that_is_still_unclear_asks_again_and_waits():
    p = Scripted(_ask_form(), _ask_form())
    d = memory_deps(p)
    answer_question(CLARIFY.question, deps=d, thread_id="t")
    again = answer_question("LG 거", deps=d, thread_id="t")
    assert again.outcome == "clarify"
    assert len(saved(d, "t")["turns"]) == 2  # the first ask-back and its question; the second waits


def test_the_english_ask_back_resumes_the_same_way():
    q = next(q for q in DEVELOPMENT if q.id == "fu-006-en")
    ask = form(standalone_question=q.turns[0].text, companies=["LG"], period_words=[], language="en")
    resumed = form(
        standalone_question="Tell me LG Chem's revenue", companies=["LG Chem"], period_words=[], language="en"
    )
    d = memory_deps(Scripted(ask, resumed))
    asked = answer_question(q.turns[0].text, deps=d, thread_id="t")
    assert asked.outcome == "clarify"
    # the English names go with the Korean ones, so "LG Chem" is written in the thread's history
    assert set(asked.options) == {"LG에너지솔루션 (LG ENERGY SOLUTION)", "LG화학 (LG CHEM)"}
    result = answer_question(q.question, deps=d, thread_id="t")
    assert [c.stock_code for c in result.understanding.companies] == list(q.query.companies)


def test_a_turn_past_the_time_cap_is_not_remembered_when_its_worker_finishes_later():
    p = Scripted(form(), form())
    d = memory_deps(p)
    answer_question("삼성전자의 2025년 매출액은?", deps=d, thread_id="t")
    p.delay = 0.3
    late = answer_question("삼성전자의 2025년 매출액은?", deps=d, thread_id="t", max_seconds=0.1)
    assert late.outcome == "error" and late.reason == "time_cap"
    time.sleep(0.5)  # the abandoned worker wakes, finds the cancel flag and stops
    assert len(saved(d, "t")["turns"]) == 2


# ---- a turn that doesn't finish (task L.15) -------------------------------------------------


@pytest.mark.parametrize("how", ["model error", "time cap", "spend cap", "stopped"])
def test_an_unfinished_reply_to_an_ask_back_leaves_it_waiting_as_it_was(how):
    resumed = form(standalone_question="LG화학 매출 알려줘", companies=["LG화학"], period_words=[])
    p = Scripted(_ask_form(), resumed, resumed)
    d = memory_deps(p)
    answer_question(CLARIFY.question, deps=d, thread_id="t")
    before = stored(d, "t")
    caps = {}
    if how == "model error":
        p.fail = BadRequest("bad request")
    elif how == "time cap":
        p.delay, caps = 0.3, {"max_seconds": 0.1}
    elif how == "spend cap":
        caps = {"max_usd": 0.0}

    def stop(node, summary):
        raise KeyboardInterrupt

    if how == "stopped":
        with pytest.raises(KeyboardInterrupt):
            answer_question(CHOICE.question, deps=d, thread_id="t", on_step=stop)
    else:
        assert answer_question(CHOICE.question, deps=d, thread_id="t", **caps).outcome == "error"
    time.sleep(0.5 if how == "time cap" else 0)  # the abandoned worker ends without saving
    assert stored(d, "t") == before
    p.delay, p.forms = 0.0, [resumed]
    again = answer_question(CHOICE.question, deps=d, thread_id="t")
    assert again.answer is not None
    assert [t.text for t in saved(d, "t")["turns"]][::2] == [CLARIFY.question, CHOICE.question]


def test_a_first_turn_that_fails_leaves_no_thread():
    p = Scripted(form())
    p.fail = BadRequest("bad request")
    d = memory_deps(p)
    answer_question("삼성전자의 2025년 매출액은?", deps=d, thread_id="t")
    assert stored(d, "t") is None


# ---- one store for both pipelines (tasks L.11, L.15) ----------------------------------------


def test_the_same_id_is_a_different_conversation_in_each_pipeline():
    p = Scripted(form(), form())
    d = memory_deps(p)
    lean = FakeModel([text_reply("v2's answer")])
    run(lean, question="v2's question", memory=d.memory, thread_id="t")
    answer_question("삼성전자의 2025년 매출액은?", deps=d, thread_id="t")
    assert "<history>" not in p.sent[0]
    second = FakeModel([text_reply("B")])
    run(second, question="q2", memory=d.memory, thread_id="t")
    assert [m.content for m in second.calls[0][0][1:]] == ["v2's question", "v2's answer", "q2"]
    answer_question("그럼 영업이익은?", deps=d, thread_id="t")
    assert "삼성전자의 2025년 매출액은?" in p.sent[1] and "v2's" not in p.sent[1]


def test_v1s_command_joins_the_thread_it_is_given(monkeypatch, capsys):
    monkeypatch.setattr(store, "open_pool", lambda: nullcontext(None))
    memory = new_checkpointer()
    p = Scripted(form(), form())
    for question in ("삼성전자의 2025년 매출액은?", "그럼 영업이익은?"):
        agent_cli.main(
            [question, "--thread", "t"], deps=lambda db: deps(p), open_memory=lambda: nullcontext(memory)
        )
    assert "삼성전자의 2025년 매출액은?" in p.sent[1] and "<history>" in p.sent[1]


def test_the_memory_schema_is_not_one_the_api_exposes():
    config = tomllib.loads((TESTSET.parents[1] / "supabase" / "config.toml").read_text())
    assert SCHEMA not in config["api"]["schemas"] + config["api"]["extra_search_path"]


def test_the_command_joins_the_thread_it_is_given(capsys):
    memory = new_checkpointer()
    first, second = FakeModel([text_reply("A")]), FakeModel([text_reply("B")])
    for question, model in (("q1", first), ("q2", second)):
        lean_cli.main(
            [question, "--thread", "t"],
            setup=lambda model=model: nullcontext((model, FakeToolbox())),
            open_memory=lambda: nullcontext(memory),
        )
    assert [m.content for m in second.calls[0][0][1:]] == ["q1", "A", "q2"]


@pytest.fixture
def schema():
    """A schema of the test's own, so the real threads are never touched."""
    name = f"memory_test_{uuid.uuid4().hex[:8]}"
    yield name
    with store.connect() as conn:
        conn.execute(f"drop schema if exists {name} cascade")


@pytest.mark.integration
def test_a_follow_up_resumes_its_thread_after_a_restart(schema):
    first = FakeModel([tools_reply(call("search_filings", 1, query="매출")), text_reply("300조원 [p1]")])
    with open_checkpointer(schema=schema) as memory:
        run(first, question="삼성전자 매출은?", memory=memory, thread_id="t")
    # a new pool and a new saver share nothing with the first but the database
    second, other = FakeModel([text_reply("B")]), FakeModel([text_reply("C")])
    with open_checkpointer(schema=schema) as memory:
        run(second, question="작년은?", memory=memory, thread_id="t")
        run(other, question="작년은?", memory=memory, thread_id="another")
    assert [m.content for m in second.calls[0][0][1:]] == ["삼성전자 매출은?", "300조원 [p1]", "작년은?"]
    assert [m.content for m in other.calls[0][0][1:]] == ["작년은?"]


@pytest.mark.integration
@pytest.mark.parametrize("crash", [False, True])
def test_no_filing_text_is_stored_in_any_memory_table(schema, crash):
    end = RuntimeError("boom") if crash else text_reply("300조원 [p1]")
    model = FakeModel([tools_reply(call("search_filings", 1, query="매출")), end])
    with open_checkpointer(schema=schema) as memory:
        run(FakeModel([text_reply("A")]), question="q1", memory=memory, thread_id="t")
        with pytest.raises(RuntimeError) if crash else nullcontext():
            run(model, question="q2", memory=memory, thread_id="t")
    with store.connect() as conn:
        blobs = conn.execute(f"select blob from {schema}.checkpoint_blobs").fetchall()
        writes = conn.execute(f"select blob from {schema}.checkpoint_writes").fetchall()
        rows = conn.execute(f"select checkpoint::text, metadata::text from {schema}.checkpoints").fetchall()
    assert any(b"q1" in bytes(b) for (b,) in blobs if b)  # the conversation itself is there
    assert not any(FILING_TEXT.encode() in bytes(b) for (b,) in blobs + writes if b)
    assert FILING_TEXT not in repr(rows)


@pytest.mark.integration
def test_v1_resumes_an_ask_back_and_a_follow_up_after_a_restart_with_no_filing_text_stored(schema):
    resumed = form(standalone_question="LG화학 매출 알려줘", companies=["LG화학"], period_words=[])
    p = Scripted(_ask_form(), resumed, resumed)

    def filing_search(query, filters, k):
        return [replace(h, header=f"[{FILING_TEXT}]") for h in Search()(query, filters, k)]

    results = []
    for question in (CLARIFY.question, CHOICE.question, "그럼 영업이익은?"):
        with open_checkpointer(schema=schema) as memory:  # a new pool and saver for every question
            d = deps(p, search=filing_search)
            d.memory = memory
            results.append(answer_question(question, deps=d, thread_id="t"))
    asked, chosen, _ = results
    assert asked.outcome == "clarify" and chosen.answer is not None
    assert asked.options[0] in p.sent[1] and CHOICE.question in p.sent[1]  # the reply to the ask-back
    assert chosen.answer.text in p.sent[2]  # the follow-up's history
    assert FILING_TEXT in repr(chosen.retrieval)  # the turn did read it
    with store.connect() as conn:
        blobs = conn.execute(f"select blob from {schema}.checkpoint_blobs").fetchall()
        writes = conn.execute(f"select blob from {schema}.checkpoint_writes").fetchall()
        rows = conn.execute(f"select checkpoint::text, metadata::text from {schema}.checkpoints").fetchall()
    assert any(CLARIFY.question.encode() in bytes(b) for (b,) in blobs if b)  # the conversation is there
    assert not any(FILING_TEXT.encode() in bytes(b) for (b,) in blobs + writes if b)
    assert FILING_TEXT not in repr(rows)


@pytest.mark.integration
def test_a_conversation_is_deleted_30_days_after_its_last_question(schema):
    def age(thread, days, only_first=False):
        with store.connect() as conn:
            conn.execute(
                f"update {schema}.checkpoints set checkpoint = jsonb_set(checkpoint, '{{ts}}',"
                " to_jsonb((now() - make_interval(days => %s))::text)) where thread_id = %s"
                f" and (not %s or checkpoint_id = (select min(checkpoint_id) from {schema}.checkpoints"
                " where thread_id = %s))",
                (days, thread, only_first, thread),
            )

    with open_checkpointer(schema=schema) as memory:
        for thread in ("old", "recent", "returned", "returned"):
            run(FakeModel([text_reply("A")]), question="q", memory=memory, thread_id=thread)
        age("old", 31), age("recent", 29), age("returned", 31, only_first=True)
        assert forget_old_threads(memory) == 1
        assert forget_old_threads(memory) == 0
    with store.connect() as conn:
        for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
            left = {t for (t,) in conn.execute(f"select distinct thread_id from {schema}.{table}")}
            assert "old" not in left
            assert left == {"recent", "returned"} or table == "checkpoint_writes"


@pytest.mark.integration
def test_the_tables_are_in_their_own_schema_closed_to_the_api_roles(schema):
    with open_checkpointer(schema=schema), open_checkpointer(schema=schema):  # setup runs again safely
        pass
    with store.connect() as conn:
        tables = conn.execute(
            "select tablename from pg_tables where schemaname = %s order by 1", (schema,)
        ).fetchall()
        in_public = conn.execute("select to_regclass('public.checkpoints')").fetchone()
        usage = conn.execute(
            "select r, has_schema_privilege(r, %s, 'usage') from unnest(array['anon', 'authenticated']) r",
            (schema,),
        ).fetchall()
    assert [t for (t,) in tables] == [
        "checkpoint_blobs",
        "checkpoint_migrations",
        "checkpoint_writes",
        "checkpoints",
    ]
    assert in_public == (None,)
    assert usage == [("anon", False), ("authenticated", False)]
