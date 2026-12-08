"""v2's report mode (task L.9): the research runs on the same agent, then a separate structured-output call
with no tools writes the report; code fills the key-figures table and checks every part. Fakes only."""

from __future__ import annotations

from contextlib import nullcontext
from typing import Any

import anthropic
import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableLambda

from backend.lean import __main__ as cli
from backend.lean import agent
from backend.lean.agent import REPORT_CAPS, Caps, Label
from backend.lean.report import Draft, markdown, settle
from backend.lean.tools import Registry, Source
from backend.memory.checkpointer import new_checkpointer
from tests.test_lean_agent import FakeModel, FakeToolbox, call, run, text_reply, tools_reply, usage
from tests.test_lean_figures import toolbox

NOTES = "매출과 영업이익은 찾았습니다."


def figure(sid, period, value, account="매출액", basis="연결", measure="누적", company="삼성전자", en=None):
    text = f"[{sid}] {period} · {account} ({basis}) · {measure} · {value}"
    return Source(
        sid,
        "figure",
        company,
        "20260310002820",
        "",
        account,
        text,
        period,
        basis,
        value=value,
        value_en=en,
        measure=measure,
    )


def registry(*sources):
    reg = Registry()
    for s in sources or (figure("a#1", "2024FY", "300.87조원"), figure("b#1", "2025FY", "333.61조원")):
        reg.add(s)
    return reg


def draft(**kw) -> dict[str, Any]:
    base = {
        "title": "삼성전자 2025년 실적",
        "figures": [{"label": "매출액", "ids": ["b#1", "a#1"]}],
        "sections": [
            {"heading": "실적", "sentences": [{"text": "2025년 매출액은 333.61조원입니다.", "ids": ["b#1"]}]}
        ],
        "missing": [],
    }
    return {**base, **kw}


def gap(text, asked="실적"):
    return {"asked": asked, "text": text}


def settled(reg=None, **kw):
    return settle(Draft(**draft(**kw)), reg or registry(), question="보고서", english=False)


def one(text, *ids):
    return [{"heading": "실적", "sentences": [{"text": text, "ids": list(ids)}]}]


# ---------------------------------------------------------------- the table


def test_code_fills_the_table_from_the_sources_in_period_order():
    report, notes, cut = settled()
    assert report.table.columns == ["2024FY", "2025FY"]
    row = report.table.rows[0]
    assert (row.label, row.basis, row.measure) == ("매출액", "연결", "누적")
    assert [(c.id, c.value) for c in row.cells] == [("a#1", "300.87조원"), ("b#1", "333.61조원")]
    assert notes == [] and cut == [] and report.removed == 0


@pytest.mark.parametrize(
    "label",
    [
        "매출액 (연결, 누적)",
        "매출액(별도)",
        "매출액 (3개월)",
        "매출액, consolidated, cumulative",
        "매출액 (연결, period-end)",
        "매출액 (consolidated, period end)",
    ],
)
def test_the_basis_and_kind_beside_a_row_name_are_the_sources_not_the_models(label):
    report, _, _ = settled(figures=[{"label": label, "ids": ["a#1", "b#1"]}])
    row = report.table.rows[0]
    assert (row.label, row.basis, row.measure) == ("매출액", "연결", "누적")


def test_a_row_name_keeps_its_other_parentheses():
    label = "Revenue (영업수익, consolidated, cumulative)"
    report, _, _ = settled(figures=[{"label": label, "ids": ["a#1", "b#1"]}])
    assert report.table.rows[0].label == "Revenue (영업수익)"
    report, _, _ = settled(figures=[{"label": "순이익 (지배기업)", "ids": ["a#1", "b#1"]}])
    assert report.table.rows[0].label == "순이익 (지배기업)"


def test_a_period_a_row_has_no_figure_for_is_an_empty_cell():
    reg = registry(
        figure("a#1", "2024FY", "300.87조원"),
        figure("b#1", "2025FY", "333.61조원"),
        figure("b#2", "2025FY", "43.6조원", "영업이익"),
    )
    rows = [{"label": "매출액", "ids": ["a#1", "b#1"]}, {"label": "영업이익", "ids": ["b#2"]}]
    report, _, _ = settled(reg, figures=rows)
    assert report.table.rows[1].cells[0] is None and report.table.rows[1].cells[1].id == "b#2"


def test_two_companies_get_their_own_columns():
    reg = registry(
        figure("a#1", "2025FY", "97.15조원", company="SK하이닉스"), figure("b#1", "2025FY", "333.61조원")
    )
    report, _, _ = settled(reg)
    assert report.table.columns == ["삼성전자 2025FY", "SK하이닉스 2025FY"]


@pytest.mark.parametrize(
    "other",
    [
        figure("a#1", "2024FY", "300.87조원", basis="별도"),
        figure("a#1", "2024FY", "75.79조원", measure="3개월"),
        figure("a#1", "2025FY", "1조원"),  # two figures for one cell
        Source(
            "a#1", "passage", "삼성전자", "r", "사업보고서", "s", "매출 300조원", "2024FY"
        ),  # not one figure
    ],
)
def test_a_row_that_mixes_figures_or_has_none_is_left_out_and_reported(other):
    report, notes, cut = settled(registry(other, figure("b#1", "2025FY", "333.61조원")))
    assert report.table is None and report.removed == 1
    assert len(notes) == 1 and "매출액" in notes[0] and cut == ["매출액"]


def test_an_id_no_tool_returned_never_fills_a_cell():
    report, notes, _ = settled(figures=[{"label": "매출액", "ids": ["zz#9"]}])
    assert report.table is None and "zz#9" in notes[0]


def test_one_account_written_as_a_row_per_company_becomes_one_row():
    reg = registry(
        figure("a#1", "2025FY", "97.15조원", company="SK하이닉스"), figure("b#1", "2025FY", "333.61조원")
    )
    rows = [{"label": "SK하이닉스 매출액", "ids": ["a#1"]}, {"label": "삼성전자 매출액", "ids": ["b#1"]}]
    report, _, _ = settled(reg, figures=rows)
    assert [(r.label, [c.id for c in r.cells]) for r in report.table.rows] == [("매출액", ["a#1", "b#1"])]


def test_rows_of_different_kinds_are_not_merged():
    reg = registry(
        figure("a#1", "2025FY", "97.15조원", company="SK하이닉스", basis="별도"),
        figure("b#1", "2025FY", "333.61조원"),
    )
    rows = [{"label": "매출액", "ids": ["a#1"]}, {"label": "매출액", "ids": ["b#1"]}]
    report, _, _ = settled(reg, figures=rows)
    assert len(report.table.rows) == 2


def test_an_english_report_shows_its_figures_in_english():
    reg = registry(figure("b#1", "2025FY", "333.61조원", en="KRW 333.61 trillion"))
    d = draft(title="Results", figures=[{"label": "Revenue", "ids": ["b#1"]}], sections=[])
    report, _, _ = settle(Draft(**d), reg, question="Report", english=True)
    assert "| Revenue (consolidated, cumulative) | KRW 333.61 trillion [b#1] |" in markdown(
        report, english=True
    )


def test_the_tools_give_the_table_each_figures_value_and_kind():
    box = toolbox()
    box.get_financials("삼성전자", ["매출액"], ["2025FY"])
    box.calculate_metric(metric="operating_margin", company="삼성전자", period="2025FY")
    found = [box.registry.get(i) for i in box.registry.ids()]
    assert {s.kind for s in found} == {"figure", "calc"}
    for s in found:
        assert s.value in s.text and s.value_en and (s.period, s.measure) == ("2025FY", "누적")


# ---------------------------------------------------------------- the sections


@pytest.mark.parametrize(
    ("text", "ids"),
    [
        ("2025년 매출액은 350조원입니다.", ["b#1"]),  # not in its source
        ("2025년 매출액은 333.61조원입니다.", ["a#1"]),  # another source's number
        ("2025년 매출액은 333.61조원입니다.", ["zz#9"]),  # no tool returned the id
        ("매출이 늘었습니다.", []),  # no citation
    ],
)
def test_a_sentence_that_does_not_trace_to_its_sources_is_cut(text, ids):
    report, notes, cut = settled(sections=one(text, *ids))
    assert report.sections == [] and report.removed == 1
    assert len(notes) == 1 and cut == [text]


def test_every_section_is_checked_and_only_the_failing_sentence_goes():
    good = {"text": "2025년 매출액은 333.61조원입니다.", "ids": ["b#1"]}
    bad = {"text": "2024년 매출액은 1조원입니다.", "ids": ["a#1"]}
    report, _, cut = settled(
        sections=[{"heading": "하나", "sentences": [good]}, {"heading": "둘", "sentences": [good, bad]}]
    )
    assert [[s.text for s in x.sentences] for x in report.sections] == [[good["text"]], [good["text"]]]
    assert cut == [bad["text"]]


def test_ids_written_in_the_text_move_to_the_citations():
    report, notes, _ = settled(sections=one("2025년 매출액은 333.61조원입니다 [b#1]."))
    sentence = report.sections[0].sentences[0]
    assert (sentence.text, sentence.ids) == ("2025년 매출액은 333.61조원입니다.", ["b#1"])
    assert notes == []


def test_an_untraced_number_never_stays_in_a_title_heading_label_or_missing_line():
    sections = [{**one("2025년 매출액은 333.61조원입니다.", "b#1")[0], "heading": "매출 900조원"}]
    report, notes, _ = settled(
        title="매출 999조원 보고서",
        sections=sections,
        figures=[{"label": "매출 888조원", "ids": ["b#1"]}],
        missing=[{"asked": "보고서", "text": "목표 777조원은 찾지 못했습니다."}],
    )
    assert report.title == "보고서" and report.sections[0].heading == ""
    assert report.table is None and report.missing == []
    assert len(notes) == 4


def gaps(question, *items, earlier=()):
    d = Draft(**draft(missing=[gap(text, asked) for asked, text in items]))
    return settle(d, registry(), question=question, earlier=earlier, english=False)


def test_a_gap_must_quote_the_request():
    question = "하이브의 2025년 매출액과 2027년 매출\n목표를 알려줘"
    report, notes, cut = gaps(
        question, ("2027년 매출 목표", "목표는 없습니다."), ("실적 차이의 원인", "원인은 없습니다.")
    )
    assert report.missing == ["목표는 없습니다."]  # line breaks and spacing don't matter
    assert len(notes) == 1 and "실적 차이의 원인" in notes[0]
    assert cut == ["원인은 없습니다."] and report.removed == 1


@pytest.mark.parametrize("asked", ["", " ", "의"])
def test_an_empty_or_one_letter_quote_is_no_quote(asked):
    report, notes, _ = gaps("하이브의 실적", (asked, "원인은 없습니다."))
    assert report.missing == [] and len(notes) == 1


def test_a_follow_ups_gap_may_quote_an_earlier_question():
    report, notes, _ = gaps(
        "그걸 보고서로 써줘", ("매출 목표", "목표는 없습니다."), earlier=["하이브의 매출 목표는?"]
    )
    assert report.missing == ["목표는 없습니다."] and notes == []


# ---------------------------------------------------------------- the run


class Box(FakeToolbox):
    """The fake tools, whose get_financials returns the two revenue figures."""

    def get_financials(self, company, accounts, periods, basis=None):
        self.calls.append(("get_financials", {}))
        for s in (figure("a#1", "2024FY", "300.87조원"), figure("b#1", "2025FY", "333.61조원")):
            self.registry.add(s)
        return "<figures>\n[b#1] 2025FY 333.61조원\n</figures>"


class ReportModel(FakeModel):
    """FakeModel that also writes `drafts`, in order, when asked for a Draft."""

    drafts: list[Any] = []
    written: list[list] = []

    def __init__(self, replies, drafts, **kw):
        super().__init__(replies, **kw)
        self.drafts, self.written = list(drafts), []

    def with_structured_output(self, schema, *, include_raw=False, **kwargs):
        if schema is Label:
            return super().with_structured_output(schema, include_raw=include_raw, **kwargs)
        assert schema is Draft and include_raw and kwargs == {"method": "json_schema"}

        def write(messages):
            self.written.append(list(messages))
            d = self.drafts.pop(0)
            if isinstance(d, anthropic.APIError):
                raise d
            if isinstance(d, str):  # a stop reason: the reply was cut off or refused
                raw = AIMessage("", usage_metadata=usage(), response_metadata={"stop_reason": d})
                return {"raw": raw, "parsed": None, "parsing_error": ValueError("cut")}
            return {
                "raw": AIMessage("{}", usage_metadata=usage()),
                "parsed": Draft(**d),
                "parsing_error": None,
            }

        return RunnableLambda(write)


FETCH = call("get_financials", company="삼성전자", accounts=["매출액"], periods=["2024FY", "2025FY"])


def report_run(drafts, notes=None, **kw):
    model = ReportModel([tools_reply(FETCH), notes or text_reply(NOTES)], drafts)
    return model, run(model, "삼성전자 실적 보고서", toolbox=Box(), mode="report", **kw)


def api_error():
    return anthropic.APIConnectionError(request=httpx.Request("POST", "https://x"))


def test_a_report_is_written_after_the_research_from_the_tool_results():
    model, result = report_run([draft()])
    assert result.outcome == "answer" and result.stop is None
    assert result.report.title == "삼성전자 2025년 실적"
    assert "333.61조원" in result.answer and "[b#1]" in result.answer and NOTES not in result.answer
    prompt = "\n".join(str(m.content) for m in model.written[0])
    assert "<figures>" in prompt and "삼성전자 실적 보고서" in prompt and NOTES in prompt


def test_the_writing_call_carries_no_tool_messages_and_the_research_no_reply_format():
    model, _ = report_run([draft()])
    assert not any(isinstance(m, ToolMessage) or getattr(m, "tool_calls", None) for m in model.written[0])
    assert all("output_config" not in options for _, options in model.calls)


def test_a_failing_draft_gets_one_repair_and_then_the_cut():
    bad = draft(sections=one("2025년 매출액은 350조원입니다.", "b#1"))
    model, result = report_run([bad, draft()])
    assert len(model.written) == 2 and "350조원" in str(model.written[1][-1].content)
    assert result.outcome == "answer" and result.cut == 0

    model, result = report_run([bad, bad])
    assert len(model.written) == 2
    assert result.outcome == "partial" and result.cut == 1 and "350조원" not in result.answer


def test_a_failed_repair_keeps_the_first_draft_without_its_failing_parts():
    both = draft(sections=one("매출은 350조원입니다.", "b#1") + draft()["sections"])
    _, result = report_run([both, api_error()])
    assert result.outcome == "partial" and len(result.report.sections) == 1


def test_what_is_missing_makes_the_report_partial_and_nothing_found_a_refusal():
    _, result = report_run([draft(missing=[gap("2026년 목표는 찾지 못했습니다.")])])
    assert result.outcome == "partial" and "2026년 목표는 찾지 못했습니다." in result.answer
    _, result = report_run([draft(figures=[], sections=[], missing=[gap("실적을 찾지 못했습니다.")])])
    assert result.outcome == "refuse"


def test_a_gap_nobody_asked_about_is_repaired_away_or_keeps_the_report_partial():
    extra = draft(missing=[gap("원인은 없습니다.", "차이의 원인")])
    _, result = report_run([extra, draft()])
    assert result.outcome == "answer" and result.report.missing == []
    _, result = report_run([extra, extra])
    assert result.outcome == "partial" and result.report.missing == [] and result.cut == 1


def test_an_english_request_with_a_korean_name_gets_an_english_report():
    model = ReportModel([tools_reply(FETCH), text_reply(NOTES)], [draft(missing=[])])
    result = run(model, "Write a report on APR (에이피알): revenue in 2025", toolbox=Box(), mode="report")
    assert agent.ENGLISH_NOTE in model.calls[0][0][0].content
    assert agent.ENGLISH_NOTE in model.written[0][0].content and "## Key figures" in result.answer


@pytest.mark.parametrize("outcome", ["clarify", "refuse"])
def test_an_ask_back_or_refusal_is_the_reply_and_no_report_is_written(outcome):
    model, result = report_run([], notes=text_reply("어느 LG인가요?", outcome=outcome))
    assert model.written == [] and result.report is None
    assert (result.answer, result.outcome) == ("어느 LG인가요?", outcome)


@pytest.mark.parametrize(
    ("failure", "stop"), [(api_error(), "model_error"), ("max_tokens", "max_tokens"), ("refusal", "refusal")]
)
def test_a_report_that_could_not_be_written_is_an_error(failure, stop):
    _, result = report_run([failure])
    assert (result.answer, result.report, result.outcome, result.stop) == ("", None, "error", stop)


def test_a_run_that_reaches_its_limit_still_writes_the_report():
    model, result = report_run([draft()], caps=Caps(max_steps=2))
    assert result.stop == "steps" and result.report is not None
    assert "tool_choice" in model.calls[-1][1]


def test_the_writing_calls_are_charged():
    _, once = report_run([draft()])
    _, twice = report_run([draft(sections=one("350조원입니다.", "b#1")), draft()])
    assert twice.usd > once.usd > 0


def test_report_limits_are_larger_and_answer_mode_keeps_its_own():
    d = Caps()
    assert REPORT_CAPS.max_steps > d.max_steps and REPORT_CAPS.max_usd > d.max_usd
    assert REPORT_CAPS.max_seconds > d.max_seconds and REPORT_CAPS.max_tool_calls > d.max_tool_calls


def test_answer_mode_writes_no_report_and_keeps_its_prompt():
    model = ReportModel([text_reply("모릅니다")], [])
    result = run(model)
    assert result.report is None and model.written == []
    assert model.calls[0][0][0].content == agent.PROMPT


def test_a_thread_remembers_the_report_and_the_next_answer_has_none():
    memory = new_checkpointer()
    report_run([draft()], memory=memory, thread_id="t")
    model = ReportModel([text_reply("네")], [])
    result = run(model, "그럼 요약은?", memory=memory, thread_id="t")
    seen = [m.content for m in model.calls[0][0][1:]]
    assert seen[0] == "삼성전자 실적 보고서" and "333.61조원" in seen[1] and "<figures>" not in seen[1]
    assert result.report is None


# ---------------------------------------------------------------- the command


def test_the_command_prints_the_report_with_numbered_sources_and_the_trace(capsys):
    model = ReportModel([tools_reply(FETCH), text_reply(NOTES)], [draft()])
    code = cli.main(["--report", "삼성전자 실적 보고서"], setup=lambda **kw: nullcontext((model, Box())))
    out = capsys.readouterr().out
    assert code == 0
    assert "# 삼성전자 2025년 실적" in out and "| 매출액 (연결, 누적) |" in out
    assert "333.61조원입니다 [2]." in out and "[2] 삼성전자" in out
    assert "get_financials(" in out
