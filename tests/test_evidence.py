"""The evidence check (task 6b.9, ADR 0055 decision 8, SPEC §10.3 step 4): rules first, the LLM grader only
between the floor and the cutoff or on a reranker fallback, every drop logged with its stage. Fake
provider; no database, no network."""

from __future__ import annotations

from dataclasses import replace

import pytest

from backend.agent import evidence as ev
from backend.agent.evidence import Grade, Grades, check, rules
from backend.agent.retrieve import Passage, SearchResult
from backend.llm.call import Budget, Reply, TimedOut, Usage
from tests.test_retrieve import hit

CUTOFF, FLOOR = 0.6666, 0.6089


def passage(n: int, score: float | None, rank: int = 1) -> Passage:
    h = replace(hit(n), content=f"본문 {n}", header=f"[머리 {n}]")
    return Passage(f"{h.rcept_no}#{h.chunk_index}", h, score, rank, rank, 0.01, (rank,))


def result(kept=(), dropped=(), fallback=False) -> SearchResult:
    return SearchResult(
        queries=("q",),
        passages=tuple(kept),
        dropped=tuple(dropped),
        pool=10,
        fallback=fallback,
        error="timeout" if fallback else None,
        retried=False,
        model=None if fallback else "fake-1",
        total_tokens=None,
        search_ms=1.0,
        rerank_ms=1.0,
        cutoff=None if fallback else CUTOFF,
    )


class Grader:
    """Answers the grade call: every id in `yes` answers, the rest don't (or raises `error`)."""

    def __init__(self, yes=(), error=None, extra=()):
        self.yes, self.error, self.extra = set(yes), error, list(extra)
        self.users: list[str] = []
        self.systems: list[str] = []

    def complete(self, spec, system, user, schema, timeout):
        assert schema is Grades
        self.users.append(user)
        self.systems.append(system)
        if self.error:
            raise self.error
        ids = [line[1:].split("]", 1)[0] for line in user.splitlines() if line.startswith("[")]
        grades = [Grade(source_id=i, answers=i in self.yes) for i in ids] + self.extra
        return Reply(Grades(grades=grades), Usage(input_tokens=500, output_tokens=50), spec.model)


def budget() -> Budget:
    return Budget("question", 1.0, None)


def run_check(results, figures=0, grader=None, fallback=None):
    providers = {"anthropic": grader or Grader()}
    if fallback is not None:
        providers["openai"] = fallback
    return check(
        "삼성전자 2025년 연구개발비는?",
        "companies: 삼성전자 (005930)",
        results,
        figures=figures,
        floor=FLOOR,
        providers=providers,
        budgets=[budget()],
    )


# ---- the rules: no model call ----------------------------------------------------------------------


def test_a_passage_at_or_above_the_cutoff_passes_without_a_call():
    r = rules([result(kept=[passage(1, CUTOFF)])], figures=0, floor=FLOOR)

    assert (r.verdict, r.reason, r.candidates) == ("pass", "cutoff", ())


def test_a_figure_from_get_financials_passes_without_a_call():
    r = rules([result(dropped=[passage(1, 0.1)])], figures=1, floor=FLOOR)

    assert (r.verdict, r.reason) == ("pass", "figure")


def read_result(*ns) -> SearchResult:
    """A `read_section` result (task 6b.12): unscored chunks the model chose to read."""
    return replace(
        result(kept=[passage(n, None, rank=i) for i, n in enumerate(ns, 1)]),
        read=("II. 사업의 내용",),
        cutoff=None,
        model=None,
        queries=(),
    )


def test_a_section_the_loop_read_goes_to_the_grader_not_straight_through():
    r = rules([read_result(1, 2)], figures=0, floor=FLOOR)

    assert (r.verdict, r.reason) == ("grade", "read")
    assert [p.source_id for p in r.candidates] == [
        read_result(1, 2).passages[0].source_id,
        read_result(1, 2).passages[1].source_id,
    ]


def test_a_read_never_hides_band_passages_from_the_grader():
    band = result(dropped=[passage(3, 0.63)])

    r = rules([read_result(1), band], figures=0, floor=FLOOR)

    assert (r.verdict, r.reason) == ("grade", "band")
    assert [p.hit.chunk_index for p in r.candidates] == [3, 1]  # the band passage first


def test_an_empty_read_passes_nothing():
    read = replace(result(), read=("II. 사업의 내용",), cutoff=None)

    assert rules([read], figures=0, floor=FLOOR).verdict == "fail"


def test_read_chunks_graded_out_leave_the_evidence_and_are_logged():
    read = read_result(1, 2)
    keep = read.passages[0].source_id

    out = run_check([read], grader=Grader(yes=[keep]))

    assert out.verdict == "pass"
    assert [p.source_id for p in out.results[0].passages] == [keep]
    assert [(d.reason, d.detail, d.stage) for d in out.drops] == [("graded_out", "section read", "evidence")]


def test_a_best_passage_between_the_floor_and_the_cutoff_goes_to_the_grader():
    band, low = passage(1, FLOOR, rank=2), passage(2, FLOOR - 0.0001, rank=3)
    r = rules([result(dropped=[band, low])], figures=0, floor=FLOOR)

    assert (r.verdict, r.reason) == ("grade", "band")
    assert [p.source_id for p in r.candidates] == [band.source_id]  # under the floor: never graded


def test_a_reranker_fallback_goes_to_the_grader_unscored():
    p = passage(1, None)
    r = rules([result(kept=[p], fallback=True)], figures=0, floor=FLOOR)

    assert (r.verdict, r.reason, r.candidates) == ("grade", "fallback", (p,))


def test_everything_under_the_floor_fails_without_a_call():
    r = rules([result(dropped=[passage(1, FLOOR - 0.01)])], figures=0, floor=FLOOR)

    assert (r.verdict, r.reason) == ("fail", "under_floor")


def test_no_passage_at_all_fails_without_a_call():
    assert rules([], figures=0, floor=FLOOR).reason == "no_passage"
    assert rules([result()], figures=0, floor=FLOOR).reason == "no_passage"


def test_candidates_are_each_passage_once_best_first_and_capped(monkeypatch):
    monkeypatch.setattr(ev, "MAX_GRADED", 3)
    a, b, c, d = (passage(n, s) for n, s in ((1, 0.62), (2, 0.65), (3, 0.63), (4, 0.61)))
    r = rules([result(dropped=[a, b]), result(dropped=[c, b, d])], figures=0, floor=FLOOR)

    assert [p.source_id for p in r.candidates] == [b.source_id, c.source_id, a.source_id]


# ---- the grader -------------------------------------------------------------------------------------


def test_a_rule_pass_makes_no_call_and_changes_nothing():
    grader = Grader()
    results = [result(kept=[passage(1, 0.9)])]

    out = run_check(results, grader=grader)

    assert out.verdict == "pass" and out.reason == "cutoff"
    assert grader.users == [] and out.results == tuple(results) and out.drops == ()


def test_a_band_passage_the_grader_accepts_joins_the_evidence():
    yes, no = passage(1, 0.65, rank=1), passage(2, 0.63, rank=2)
    grader = Grader(yes={yes.source_id})

    out = run_check([result(dropped=[yes, no])], grader=grader)

    assert (out.verdict, out.reason, len(out.grades)) == ("pass", "graded", 2)
    (r,) = out.results
    assert [p.source_id for p in r.passages] == [yes.source_id]
    assert [p.source_id for p in r.dropped] == [no.source_id]  # still a cutoff drop
    assert [(d.what, d.stage, d.detail) for d in out.drops] == [(no.source_id, "evidence", "band")]


def test_a_band_the_grader_rejects_fails_and_keeps_the_cutoff_drops():
    p = passage(1, 0.65)
    out = run_check([result(dropped=[p])], grader=Grader())

    assert (out.verdict, out.reason) == ("fail", "graded")
    assert out.results[0].passages == () and out.results[0].dropped == (p,)


def test_fallback_passages_the_grader_rejects_are_dropped_at_the_evidence_stage():
    yes, no = passage(1, None, rank=1), passage(2, None, rank=2)

    out = run_check([result(kept=[yes, no], fallback=True)], grader=Grader(yes={yes.source_id}))

    assert out.verdict == "pass"
    assert [p.source_id for p in out.results[0].passages] == [yes.source_id]
    (drop,) = out.drops
    assert (drop.what, drop.stage, drop.reason, drop.target) == (
        no.source_id,
        "evidence",
        "graded_out",
        "passage",
    )


def test_the_grader_sees_the_question_scope_and_passages_as_data_with_the_fixed_prompt():
    grader = Grader()
    run_check([result(dropped=[passage(1, 0.65)])], grader=grader)

    (user,) = grader.users
    assert "<question>" in user and "<scope>" in user and "<passages>" in user
    assert "본문 1" in user
    assert grader.systems[0].startswith("# Grade passages")


def test_a_grade_naming_an_id_it_was_not_shown_is_ignored():
    p = passage(1, 0.65)
    out = run_check([result(dropped=[p])], grader=Grader(extra=[Grade(source_id="x#1", answers=True)]))

    assert out.verdict == "fail" and out.results[0].passages == ()


def test_a_grader_that_fails_on_both_models_leaves_the_evidence_as_it_was(caplog):
    p, f = passage(1, 0.65), passage(2, None)
    results = [result(dropped=[p]), result(kept=[f], fallback=True)]

    out = run_check(results, grader=Grader(error=TimedOut("slow")), fallback=Grader(error=TimedOut("slow")))

    assert out.verdict == "ungraded" and out.results == tuple(results) and out.drops == ()
    assert "evidence_grade_failed" in caplog.text


@pytest.mark.parametrize("n", [1, 3])
def test_each_graded_passage_is_cut_short_for_the_grader(monkeypatch, n):
    monkeypatch.setattr(ev, "GRADE_PASSAGE_CHARS", 2)
    grader = Grader()
    run_check([result(dropped=[passage(i, 0.65, rank=i) for i in range(1, n + 1)])], grader=grader)

    assert "본문 1" not in grader.users[0] and "본문" in grader.users[0]


def test_fallback_passages_past_the_graders_cap_leave_the_evidence_as_not_graded(monkeypatch):
    monkeypatch.setattr(ev, "MAX_GRADED", 2)
    ps = [passage(i, None, rank=i) for i in range(1, 5)]

    out = run_check([result(kept=ps, fallback=True)], grader=Grader(yes={ps[0].source_id}))

    assert out.verdict == "pass" and [p.source_id for p in out.results[0].passages] == [ps[0].source_id]
    assert sorted(d.reason for d in out.drops) == ["graded_out", "not_graded", "not_graded"]


def checked_with(results, grader, graded):
    return check(
        "q",
        "s",
        results,
        figures=0,
        floor=FLOOR,
        providers={"anthropic": grader},
        budgets=[budget()],
        graded=graded,
    )


def test_passages_graded_by_an_earlier_check_are_not_graded_again():
    old, new = passage(1, 0.65, rank=1), passage(2, 0.64, rank=2)
    grader = Grader(yes={new.source_id})

    out = checked_with([result(dropped=[old, new])], grader, {old.source_id: False})

    assert "본문 1" not in grader.users[0] and "본문 2" in grader.users[0]
    assert out.verdict == "pass" and out.grades == {new.source_id: True}


def test_a_rejected_fallback_passage_found_again_leaves_without_a_call():
    p = passage(1, None)
    grader = Grader()

    out = checked_with([result(kept=[p], fallback=True)], grader, {p.source_id: False})

    assert grader.users == [] and out.verdict == "fail" and out.results[0].passages == ()


def test_a_passage_found_twice_is_graded_once_where_it_first_appears(monkeypatch):
    monkeypatch.setattr(ev, "MAX_GRADED", 2)
    best, fb1, fb2 = passage(1, 0.66), passage(2, None, rank=1), passage(3, None, rank=2)
    fb_best = replace(best, rerank_score=None, rank=3)
    searches = [result(kept=[fb1, fb2, fb_best], fallback=True), result(dropped=[best])]

    r = rules(searches, figures=0, floor=FLOOR)

    assert [p.source_id for p in r.candidates] == [best.source_id, fb1.source_id]
