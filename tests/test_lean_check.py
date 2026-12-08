"""The lean agent's number check (task L.4): every [id] was returned by a tool, every number is in a
source its sentence cites or in a calculation result (display rounding allowed); one repair turn, then
the failing sentences are cut and the answer says so. And the CLI, `python -m backend.lean`."""

from __future__ import annotations

from contextlib import nullcontext
from typing import Literal

import pytest

from backend.lean import __main__ as cli
from backend.lean.check import check, cut, repair_note, sentences
from backend.lean.tools import Registry, Source
from tests.test_lean_agent import FakeModel, FakeToolbox, call, run, text_reply, tools_reply

Kind = Literal["passage", "figure", "fact", "calc"]
FIG = "[r1#fin3:flow] 2025FY · 매출액 (연결) · 연간 · 300.87조원"
TABLE = "매출 현황 (단위 : 백만원)\n\n| 구분 | 2025년 |\n| --- | --- |\n| 매출액 | 300,870,903 |"
CALC = "[calc:1] 삼성전자 2025FY 영업이익률 (연결) = 10.88%\nformula: 영업이익 / 매출액 × 100"


def registry(*sources: Source) -> Registry:
    reg = Registry()
    for s in sources:
        reg.add(s)
    return reg


def src(sid: str, text: str, kind: Kind = "passage") -> Source:
    return Source(sid, kind, "삼성전자", "r1", "사업보고서", "s", text)


REG = registry(
    src("r1#fin3:flow", FIG, "figure"),
    src("r1#12", TABLE),
    src("calc:1", CALC, "calc"),
    src("r1#20", "직원 수는 125,000명이다."),
)


# ---------------------------------------------------------------- ids


def test_known_ids_and_sourced_numbers_pass():
    assert check("2025년 매출액은 300.87조원이다 [r1#fin3:flow].", REG) == []


def test_an_id_no_tool_returned_fails():
    (p,) = check("매출액은 300.87조원이다 [r9#1].", REG)
    assert p.unknown_ids == ("r9#1",)


def test_several_ids_in_one_bracket_are_each_checked():
    (p,) = check("매출액은 300.87조원이다 [r1#fin3:flow, calc:9].", REG)
    assert p.unknown_ids == ("calc:9",)


def test_bracketed_words_and_links_are_not_ids():
    assert check("[참고] 회사는 반도체를 만든다. 자세히는 [DART](https://dart.fss.or.kr) 참조.", REG) == []


# ---------------------------------------------------------------- numbers


def test_display_rounding_of_a_figure_passes():
    assert check("매출액은 약 301조원이다 [r1#fin3:flow].", REG) == []


def test_a_number_its_cited_source_lacks_fails():
    (p,) = check("매출액은 250조원이다 [r1#fin3:flow].", REG)
    assert p.unsupported == ("250조원",) and p.unknown_ids == ()


ASKED = "삼성전자의 2025년 매출이 400조원을 넘었는데 이유는?"


def test_a_correction_may_repeat_the_questions_number_beside_a_cited_figure_that_holds():
    answer = "매출액은 300.87조원으로, 질문하신 400조원에 못 미쳤습니다 [r1#fin3:flow]."
    assert check(answer, REG, question=ASKED) == []
    (p,) = check(answer, REG)
    assert p.unsupported == ("400조원",)


@pytest.mark.parametrize(
    "answer",
    [
        "매출액은 400조원이다 [r1#fin3:flow].",  # no other figure
        "매출액은 400조원이고 이익률은 10.88%이다.",  # the other figure holds, but nothing is cited
        "매출액은 400조원이고 작년은 250조원이다 [r1#fin3:flow].",  # the other figure doesn't hold
        "매출액은 300.87조원으로, 500조원에 못 미쳤다 [r1#fin3:flow].",  # not the question's number
        "이익률은 300.87조원의 400%이다 [r1#fin3:flow].",  # the same digits in another unit
    ],
)
def test_the_questions_number_passes_in_no_other_sentence(answer):
    assert check(answer, REG, question=ASKED)


def test_a_number_with_no_citation_fails():
    (p,) = check("매출액은 300.87조원이다.", REG)
    assert p.unsupported == ("300.87조원",)


def test_a_number_from_an_uncited_source_fails():
    (p,) = check("직원은 125,000명이다 [r1#fin3:flow].", REG)
    assert p.unsupported == ("125,000명",)


def test_a_table_number_under_its_unit_line_passes():
    assert check("매출액은 300조 8,709억원이다 [r1#12].", REG) == []
    assert check("매출액은 300.9조원이다 [r1#12].", REG) == []


def test_a_calculation_result_passes_even_uncited():
    assert check("영업이익률은 10.9%다.", REG) == []


def test_people_counts_are_checked():
    assert check("직원은 125,000명이다 [r1#20].", REG) == []
    assert check("직원은 130,000명이다 [r1#20].", REG)[0].unsupported == ("130,000명",)


def test_numbers_without_a_unit_are_not_checked():
    # years, list numbers and plain counts carry no unit: a known limit of the check
    assert check("1. 2025년에 3개 사업부가 있었다 [r1#20].", REG) == []


def test_english_amounts_are_checked():
    reg = registry(src("r1#fin3:flow", "[r1#fin3:flow] 2025FY · revenue · KRW 300.87 trillion", "figure"))
    assert check("Revenue was KRW 300.87 trillion [r1#fin3:flow].", reg) == []
    assert check("Revenue was KRW 250 trillion [r1#fin3:flow].", reg)[0].unsupported


def test_each_sentence_is_checked_on_its_own():
    text = "매출액은 300.87조원이다 [r1#fin3:flow]. 직원은 125,000명이다."
    (p,) = check(text, REG)
    assert p.sentence == "직원은 125,000명이다."


def test_ids_after_the_full_stop_belong_to_that_sentence():
    assert check("매출액은 300.87조원이다. [r1#fin3:flow]", REG) == []


def test_ids_that_start_the_next_piece_belong_to_the_sentence_before():
    text = "매출액은 300.87조원이다. [r1#fin3:flow] 직원은 125,000명이다. [r1#20]"
    assert sentences(text) == ["매출액은 300.87조원이다. [r1#fin3:flow]", "직원은 125,000명이다. [r1#20]"]
    assert check(text, REG) == []


def test_a_run_of_ids_moves_whole_and_the_next_sentence_gets_none_of_it():
    text = "매출액은 300.87조원이다. [r1#fin3:flow][r1#12, calc:1] 직원은 125,000명이다."
    assert sentences(text)[0] == "매출액은 300.87조원이다. [r1#fin3:flow][r1#12, calc:1]"
    (p,) = check(text, REG)
    assert p.sentence == "직원은 125,000명이다."


def test_a_bracketed_word_a_link_or_a_lines_first_id_stays_with_its_own_sentence():
    assert sentences("반도체를 만든다. [참고] 본사는 수원이다.")[1] == "[참고] 본사는 수원이다."
    assert sentences("만든다. [a:b](https://x.kr) 참조.")[1] == "[a:b](https://x.kr) 참조."
    assert sentences("[r1#20] 직원은 125,000명이다.") == ["[r1#20] 직원은 125,000명이다."]


# ---------------------------------------------------------------- repair and cut


def test_repair_note_names_each_problem():
    note = repair_note(check("매출액은 250조원이다 [r9#1].", REG))
    assert "250조원" in note and "r9#1" in note


def test_repair_note_names_the_results_that_show_an_uncited_number():
    problems = check("매출액은 300.87조원이다. 직원은 125,000명이고 이익은 99조원이다.", REG)
    first, second = [line for line in repair_note(problems).splitlines() if line.startswith('- "')]
    assert "300.87조원 (shown in [r1#fin3:flow] [r1#12])" in first
    assert "125,000명 (shown in [r1#20])" in second
    assert "99조원 (in no tool result)" in second


def test_the_results_the_answer_already_cites_are_named_first_and_at_most_three():
    reg = registry(*(src(f"r{i}#1", "직원 수는 125,000명이다.") for i in range(6)))
    (p,) = check("직원은 125,000명이다. 기준일은 연말이다 [r5#1].", reg)
    assert p.unsupported == ("125,000명",)  # a later sentence's citation still doesn't cover it
    assert p.shown_in == (("r5#1", "r0#1", "r1#1"),)


def test_cut_drops_failing_sentences_and_says_so_in_korean():
    text = "매출액은 300.87조원이다 [r1#fin3:flow]. 직원은 130,000명이다 [r1#20].\n- 이익은 99조원 [r1#12]."
    out = cut(text, check(text, REG))
    assert out.startswith("매출액은 300.87조원이다 [r1#fin3:flow].")
    assert "130,000명" not in out and "99조원" not in out
    assert "2개" in out and "뺐" in out


def test_cut_says_so_in_english_for_an_english_answer():
    text = "Revenue was KRW 300.87 trillion [r9#1]."
    out = cut(text, check(text, REG))
    assert "300.87" not in out and "removed" in out


def test_an_english_answer_that_quotes_a_korean_term_is_still_read_as_english():
    text = "The dividend (주당배당금) was 995 won."
    assert check(text, REG) == []  # by the answer alone it passes for Korean, and "995 won" isn't read
    (p,) = check(text, REG, english=True)
    assert p.unsupported == ("995 won",)
    assert "removed" in cut(text, [p], english=True)


def test_the_agent_checks_an_english_questions_answer_as_english():
    bad = "Sales are on a 연결 basis. The dividend was 995 won."
    result = run(FakeModel([text_reply(bad), text_reply(bad)]), question="What was the dividend?")
    assert result.cut_sentences == ("The dividend was 995 won.",)
    assert "removed" in result.answer


def test_cut_with_nothing_wrong_keeps_the_answer():
    assert cut("답 [r1#20].", []) == "답 [r1#20]."


# ---------------------------------------------------------------- in the agent


def test_a_failing_answer_gets_one_repair_turn():
    model = FakeModel(
        [
            tools_reply(call("search_filings", query="매출")),
            text_reply("매출은 250조원이다 [p1]."),
            text_reply("매출은 300조원이다 [p1]."),
        ]
    )
    result = run(model)
    assert result.answer == "매출은 300조원이다 [p1]." and result.cut == 0
    assert result.steps == 3
    note = model.calls[2][0][-1]
    assert "250조원" in note.content


def test_a_corrected_premise_needs_no_repair_and_is_not_cut():
    corrected = "매출은 300조원으로, 질문하신 400조원에 못 미쳤다 [p1]."
    model = FakeModel([tools_reply(call("search_filings", query="매출")), text_reply(corrected)])
    result = run(model, question="삼성전자 2025년 매출이 400조원을 넘은 이유는?")
    assert (result.answer, result.cut, result.steps, result.outcome) == (corrected, 0, 2, "answer")


def test_the_repair_turn_may_call_tools_again():
    model = FakeModel(
        [
            text_reply("매출은 300조원이다."),
            tools_reply(call("search_filings", 2, query="매출")),
            text_reply("매출은 300조원이다 [p1]."),
        ]
    )
    result = run(model)
    assert result.answer == "매출은 300조원이다 [p1]." and result.cut == 0


def test_a_failed_repair_cuts_the_sentence():
    model = FakeModel(
        [
            tools_reply(call("search_filings", query="매출")),
            text_reply("매출은 300조원이다 [p1]. 이익은 50조원이다 [p1]."),
            text_reply("매출은 300조원이다 [p1]. 이익은 40조원이다 [p1]."),
        ]
    )
    result = run(model)
    assert result.answer.startswith("매출은 300조원이다 [p1].")
    assert "40조원" not in result.answer and result.cut == 1
    assert result.cut_sentences == ("이익은 40조원이다 [p1].",)
    assert result.steps == 3


@pytest.mark.parametrize(
    ("label", "after"), [("answer", "partial"), ("partial", "partial"), ("refuse", "refuse")]
)
def test_an_answer_with_a_cut_sentence_is_at_most_partial(label, after):
    bad = "매출은 확인했다. 이익은 50조원이다."
    result = run(FakeModel([text_reply(bad, outcome=label), text_reply(bad, outcome=label)]))
    assert result.cut == 1 and result.outcome == after


def test_an_answer_the_repair_fixed_stays_an_answer():
    result = run(
        FakeModel(
            [
                tools_reply(call("search_filings", query="매출")),
                text_reply("매출은 250조원이다 [p1]."),
                text_reply("매출은 300조원이다 [p1]."),
            ]
        )
    )
    assert (result.outcome, result.cut_sentences) == ("answer", ())


def test_no_repair_after_a_limit_only_the_cut():
    from backend.lean.agent import Caps

    model = FakeModel([tools_reply(call("search_filings", query="q")), text_reply("이익은 50조원이다 [p1].")])
    result = run(model, caps=Caps(max_steps=2))
    assert result.stop == "steps" and result.cut == 1 and result.steps == 2
    assert "50조원" not in result.answer


def test_memory_keeps_the_checked_answer():
    from backend.memory.checkpointer import new_checkpointer

    memory = new_checkpointer()
    first = FakeModel([text_reply("이익은 50조원이다."), text_reply("이익은 50조원이다.")])
    run(first, question="q1", memory=memory, thread_id="t")
    second = FakeModel([text_reply("네")])
    run(second, question="q2", memory=memory, thread_id="t")
    remembered = [m.content for m in second.calls[0][0][1:-1]]
    assert remembered[0] == "q1" and "50조원" not in remembered[1]


# ---------------------------------------------------------------- the CLI


def test_cli_prints_answer_sources_and_trace(capsys):
    box = FakeToolbox()
    model = FakeModel(
        [tools_reply(call("search_filings", query="매출")), text_reply("매출은 300조원이다 [p1].")]
    )
    code = cli.main(["삼성전자 매출은?"], setup=lambda: nullcontext((model, box)))
    out = capsys.readouterr().out
    assert code == 0
    assert "매출은 300조원이다 [p1]." in out
    assert "[p1]" in out.split("Sources", 1)[1] and "사업보고서" in out
    assert "search_filings" in out and "query='매출'" in out


def test_cli_shows_the_outcome_and_an_ask_backs_candidates(capsys):
    reply = text_reply("어느 회사인가요?", outcome="clarify", candidates=["현대자동차", "현대위아"])
    cli.main(["현대 매출은?"], setup=lambda: nullcontext((FakeModel([reply]), FakeToolbox())))
    out = capsys.readouterr().out
    assert "clarify" in out and "현대자동차, 현대위아" in out


def test_cli_fails_with_no_answer(capsys):
    code = cli.main(["q"], setup=lambda: nullcontext((FakeModel([text_reply("")]), FakeToolbox())))
    assert code == 1
