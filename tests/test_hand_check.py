"""The owner's check of Ragas answer accuracy (task 9.4): the draw, what the sheet hides, the count."""

from collections import Counter

import pytest

from evals import hand_check as hc
from evals.testset import parse_question

SCORES = (0.0, 0.25, 0.5, 0.75, 1.0)


def question(qid, **extra):
    return parse_question(
        {
            "id": qid,
            "question": f"질문 {qid}?",
            "language": "ko",
            "type": "text",
            "set": "development",
            "outcome": "answer",
            "answer": f"정답 {qid}",
            "sources": [{"rcept_no": "20250101000001", "section": ["I"], "page": 1, "quote": "q"}],
            "query": {"companies": ["003230"], "periods": ["2025FY"], "date_range": None, "basis": None},
            "title_overlap": "low",
            "figures": [],
            "tags": [],
            **extra,
        },
        qid,
    )


def record(qid, score, text):
    ragas = None if score is None else {"answer_accuracy": score}
    return {"id": qid, "text": text, "ragas": ragas, "missing": [], "caveats": []}


@pytest.fixture
def saved():
    ids = [f"q-{n:03d}" for n in range(60)]
    questions = {i: question(i) for i in ids}
    v1 = [record(i, SCORES[n % 5], f"답 {i}입니다.[1][2]\n\n출처:\n[1] 보고서") for n, i in enumerate(ids)]
    v2 = [record(i, SCORES[n % 5], f"답 {i}입니다. [20250101000001#7, calc:1]") for n, i in enumerate(ids)]
    return {"v1": v1, "v2": v2}, questions


def marked(sheet, marks):
    for mark in marks:
        sheet = sheet.replace("**Mark:**\n", f"**Mark:** {mark}\n", 1)
    return sheet


@pytest.mark.parametrize(
    ("score", "mark"), [(0, "wrong"), (0.25, "wrong"), (0.5, "partly"), (0.75, "right"), (1, "right")]
)
def test_the_judges_score_maps_to_a_mark(score, mark):
    assert hc.judge_mark(score) == mark


def test_the_draw_is_fixed_and_spread_over_pipelines_and_scores(saved):
    items = hc.draw(*saved)
    assert items == hc.draw(*saved)
    assert Counter((i.pipeline, hc.judge_mark(i.score)) for i in items) == {
        (p, m): n for p in ("v1", "v2") for m, n in hc.PER_MARK.items()
    }
    assert len(items) == 20
    assert [i.pipeline for i in items] != sorted(i.pipeline for i in items)


def test_no_question_is_drawn_twice_its_english_copy_included(saved):
    runs, questions = saved
    for n in range(30):  # half the questions are copies of the other half
        questions[f"q-{n + 30:03d}"] = question(f"q-{n + 30:03d}", language="en", duplicate_of=f"q-{n:03d}")
    originals = [questions[i.id].duplicate_of or i.id for i in hc.draw(runs, questions)]
    assert len(set(originals)) == 20


def test_an_unscored_answer_is_never_drawn(saved):
    runs, questions = saved
    runs["v1"].append(record("q-none", None, "x"))
    questions["q-none"] = question("q-none")
    assert "q-none" not in {i.id for i in hc.draw(runs, questions)}


def test_the_sheet_shows_question_gold_and_reply_and_hides_the_rest(saved):
    items = hc.draw(*saved)
    sheet = hc.render(items)
    for i in items:
        assert i.question in sheet and i.gold in sheet and f"답 {i.id}입니다." in sheet
    for hidden in ("v1", "v2", "[1]", "calc:", "#7", "출처", "0.25", "0.75"):
        assert hidden not in sheet


def test_a_bracketed_word_or_link_is_not_a_citation():
    assert hc.without_citations("[참고] [2024] 값 5.[2], [표](x) 끝 [20250101000001#7:r1c2]") == (
        "[참고] [2024] 값 5., [표](x) 끝"
    )


def test_a_follow_up_shows_its_earlier_user_turns(saved):
    runs, questions = saved
    turns = [{"role": "user", "text": "앞 질문"}, {"role": "assistant", "text": "앞 답"}]
    first = hc.draw(runs, questions)[0].id
    questions[first] = question(first, type="follow_up", turns=turns)
    assert "앞 질문" in hc.render(hc.draw(runs, questions))


def test_agreement_counts_each_pipeline_and_lists_every_disagreement(saved):
    items = hc.draw(*saved)
    marks = [hc.judge_mark(i.score) for i in items]
    marks[0] = "wrong" if marks[0] != "wrong" else "right"
    result = hc.agreement(items, hc.read_marks(marked(hc.render(items), marks), items))
    assert (result["all"], result[items[0].pipeline]) == ((19, 20), (9, 10))
    assert [(n, i.id, mark) for n, i, mark in result["disagreements"]] == [(1, items[0].id, marks[0])]


@pytest.mark.parametrize("mark", ["", "maybe"])
def test_nothing_is_scored_until_every_mark_is_filled_in(saved, mark):
    items = hc.draw(*saved)
    sheet = marked(hc.render(items), ["right"] * 19 + ([mark] if mark else []))
    with pytest.raises(ValueError, match="20"):
        hc.read_marks(sheet, items)


def test_a_sheet_whose_text_changed_is_refused(saved):
    items = hc.draw(*saved)
    sheet = marked(hc.render(items), ["right"] * 20).replace(items[3].gold, "다른 정답")
    with pytest.raises(ValueError, match="changed"):
        hc.read_marks(sheet, items)


def test_a_note_is_allowed_and_marks_ignore_case(saved):
    items = hc.draw(*saved)
    sheet = marked(hc.render(items), ["Right "] * 20).replace("**Note:**\n", "**Note:** 단위가 다름\n", 1)
    assert hc.read_marks(sheet, items) == ["right"] * 20


def test_the_sheet_is_never_overwritten(tmp_path, saved, monkeypatch):
    monkeypatch.setattr(hc, "load", lambda: saved)
    path = tmp_path / "sheet.md"
    assert hc.main(["sheet", "--path", str(path)]) == 0
    before = path.read_text(encoding="utf-8")
    with pytest.raises(SystemExit):
        hc.main(["sheet", "--path", str(path)])
    assert path.read_text(encoding="utf-8") == before


def test_score_prints_no_judge_score_before_the_sheet_is_done(tmp_path, saved, monkeypatch, capsys):
    monkeypatch.setattr(hc, "load", lambda: saved)
    path = tmp_path / "sheet.md"
    hc.main(["sheet", "--path", str(path)])
    capsys.readouterr()
    assert hc.main(["score", "--path", str(path)]) == 1
    assert capsys.readouterr().out == ""
    path.write_text(marked(path.read_text(encoding="utf-8"), ["right"] * 20), encoding="utf-8")
    assert hc.main(["score", "--path", str(path)]) == 0
    assert "8 of 20" in capsys.readouterr().out
