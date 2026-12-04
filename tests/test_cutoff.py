"""The final score cutoff rule (task 6a.13, ADR 0055): the answerable side sets it at a fixed
percentile less a noise margin, bounded by how many answerable questions it alone would leave with
nothing; English follows the Korean value, a paired offset or its own value, whichever is lowest,
chosen by the language of the reranked text; the refusal side is read, never tuned on; the judging
half and the held-out set are refused; and the eval searches probes the understand node proceeded on."""

from __future__ import annotations

import json

import pytest

from backend.search.rerank import text_language
from evals import rerank_eval, resolved
from evals.run import score_questions
from tests.test_evals import FILING, SPLIT_SNAPSHOT, ScoreByContent, _chunk, _src
from tests.test_resolved_eval import question
from tests.test_resolved_eval import record as understood


def search(ranks=(), expected=(), top5=(0.9, 0.5, 0.4, 0.3, 0.2), fallback=False):
    return {"ranks": list(ranks), "expected": list(expected), "top5": list(top5), "fallback": fallback}


def record(id, language="ko", *searches, sources=1, outcome="answer", duplicate_of=None, split=None):
    return {
        "id": id,
        "language": language,
        "set": "probe" if split else "development",
        "split": split,
        "outcome": outcome,
        "duplicate_of": duplicate_of,
        "sources": sources,
        "rerank_scores": list(searches),
    }


def answerable(id, score, language="ko", rank=1, top=0.9, **kw):
    return record(id, language, search([rank], [score], top5=(max(top, score), 0.5, 0.4, 0.3, 0.2)), **kw)


def korean_units(*scores):
    return [answerable(f"k{i}", s) for i, s in enumerate(scores)]


def pairs(n, ko_score, en_score):
    """n Korean questions and their English duplicates, each with its source at rank 1."""
    out = []
    for i in range(n):
        out.append(answerable(f"p{i}", ko_score))
        out.append(answerable(f"p{i}-en", en_score, "en", duplicate_of=f"p{i}"))
    return out


def refusal(id, top, outcome="refuse", split="tuning", language="ko"):
    return record(
        id, language, search(top5=(top, 0.4, 0.3, 0.2, 0.1)), sources=0, outcome=outcome, split=split
    )


# ---- the Korean value ----------------------------------------------------------------------------


def test_the_korean_cutoff_is_the_95_percent_value_less_the_margin_rounded_down():
    records = korean_units(*[0.70 + i / 1000 for i in range(20)])  # 0.700 … 0.719

    ko = rerank_eval.final_cutoff(records)["ko"]

    assert ko["units"] == 20
    assert ko["percentile_value"] == 0.701  # 19 of 20 kept: the lowest may fall below
    assert ko["cutoff"] == 0.7  # 0.701 − 0.001
    assert ko["kept"] == 20
    assert ko["lost"] == []


def test_units_lost_under_the_cutoff_are_named():
    records = korean_units(0.5, *[0.8] * 19)

    assert rerank_eval.final_cutoff(records)["ko"]["lost"] == [{"id": "k0", "score": 0.5}]


def test_searches_whose_source_is_past_the_top_5_or_unreranked_are_counted_apart():
    records = [
        *korean_units(*[0.8] * 19),
        record("past", "ko", search([7], [0.95])),
        record("missed", "ko", search([None], [None])),
        record("fell back", "ko", search([2], [None], top5=[None] * 5, fallback=True)),
    ]

    ko = rerank_eval.final_cutoff(records)["ko"]

    assert (ko["units"], ko["past_top_k"], ko["outside_depth"], ko["fallbacks_left_out"]) == (19, 1, 1, 1)
    assert ko["cutoff"] == 0.799


def test_tuning_probes_with_sources_join_the_answerable_side():
    records = [*korean_units(*[0.8] * 19), answerable("pr-c1-t", 0.6, split="tuning")]

    assert rerank_eval.final_cutoff(records)["ko"]["units"] == 20


def test_a_judging_half_record_is_refused():
    records = [*korean_units(*[0.8] * 20), answerable("pr-c1-j", 0.6, split="judging")]

    with pytest.raises(ValueError, match="judging"):
        rerank_eval.final_cutoff(records)


def test_a_held_out_record_is_refused():
    held = answerable("h1", 0.7) | {"set": "held_out"}

    with pytest.raises(ValueError, match="held_out"):
        rerank_eval.final_cutoff([*korean_units(*[0.8] * 20), held])


def test_no_korean_units_is_an_error():
    with pytest.raises(ValueError, match="Korean"):
        rerank_eval.final_cutoff([answerable("e", 0.7, "en")])


# ---- the bound on refusals by the cutoff alone ---------------------------------------------------


def test_the_cutoff_is_lowered_until_at_most_5_percent_of_answerable_questions_keep_nothing():
    # 20 units at 0.8 set 0.799; 3 more answerable questions have their source below the top 5 and
    # a best passage of 0.6, 0.62, 0.64: 5% of 23 questions allows 1 to keep nothing
    low = [
        record(f"low{i}", "ko", search([7], [0.95], top5=(s, 0.5, 0.4, 0.3, 0.2)))
        for i, s in enumerate((0.6, 0.62, 0.64))
    ]

    ko = rerank_eval.final_cutoff([*korean_units(*[0.8] * 20), *low])["ko"]

    assert ko["lowered_for_refusals"] is True
    assert ko["cutoff"] == 0.619  # the second-lowest question's best passage, less the margin
    assert ko["cutoff_refusals"] == ["low0"]
    assert ko["questions"] == 23


def test_the_bound_leaves_the_cutoff_alone_when_few_questions_keep_nothing():
    ko = rerank_eval.final_cutoff(korean_units(*[0.8] * 20))["ko"]

    assert (ko["lowered_for_refusals"], ko["cutoff_refusals"]) == (False, [])


def test_a_question_with_a_fallback_search_is_never_a_cutoff_refusal():
    fell_back = record("fb", "ko", search([1], [0.1], top5=[0.1] * 5), search([1], [None], [None] * 5, True))

    ko = rerank_eval.final_cutoff([*korean_units(*[0.8] * 20), fell_back])["ko"]

    assert ko["cutoff_refusals"] == []


# ---- English -------------------------------------------------------------------------------------


def test_one_value_when_the_korean_cutoff_keeps_95_percent_of_english_units():
    english = [answerable(f"e{i}", 0.75, "en") for i in range(20)]

    out = rerank_eval.final_cutoff([*korean_units(*[0.7] * 20), *english])

    assert out["one_value"] is True
    assert out["en"]["cutoff"] == out["ko"]["cutoff"] == 0.699
    assert out["en"]["by"] == "one value"


def test_english_takes_the_paired_offset_value_when_it_is_the_lower():
    english = [answerable(f"e{i}", 0.76, "en") for i in range(12)]
    records = [*korean_units(*[0.8] * 20), *pairs(10, 0.9, 0.75), *english]

    en = rerank_eval.final_cutoff(records)["en"]

    assert en["pairs"] == 10
    assert en["offset"] == pytest.approx(0.15)
    assert en["own_value"] == 0.749
    assert en["by"] == "paired offset"
    assert en["cutoff"] == 0.649  # 0.799 − 0.15, under English's own 0.749


def test_english_takes_its_own_value_when_the_offset_would_drop_more_than_5_percent():
    english = [answerable(f"e{i}", 0.55, "en") for i in range(3)]
    records = [*korean_units(*[0.8] * 20), *pairs(10, 0.8, 0.7), *english]

    en = rerank_eval.final_cutoff(records)["en"]

    assert en["by"] == "own value"
    assert en["cutoff"] == 0.549
    assert en["lost"] == []


def test_a_pair_is_search_by_search_and_counts_only_when_both_have_a_source_in_the_top_5():
    records = [
        *korean_units(*[0.8] * 20),
        *pairs(8, 0.8, 0.7),
        answerable("x", 0.8),
        answerable("x-en", 0.2, "en", rank=9, duplicate_of="x"),  # past the top 5: no pair
        record("y", "ko", search([1], [0.8]), search([1], [0.8])),
        answerable("y-en", 0.7, "en", duplicate_of="y"),  # another number of searches: no pair
    ]

    assert rerank_eval.final_cutoff(records)["en"]["pairs"] == 8


def test_with_fewer_than_8_pairs_the_offset_is_not_used():
    english = [answerable(f"e{i}", 0.6 + i / 100, "en") for i in range(5)]

    en = rerank_eval.final_cutoff([*korean_units(*[0.8] * 20), *pairs(3, 0.8, 0.7), *english])["en"]

    assert en["by"] == "own value"
    assert en["cutoff"] == 0.599  # 8 English units, 95% keeps all: the lowest, less the margin


def test_the_english_value_is_never_above_the_korean_one():
    records = [*korean_units(*[0.8] * 20), *pairs(10, 0.7, 0.9)]  # English scoring higher

    out = rerank_eval.final_cutoff(records)

    assert out["en"]["cutoff"] <= out["ko"]["cutoff"]


def test_the_language_is_the_reranked_texts():
    korean_text = answerable("en-q", 0.5, "en") | {"rerank_language": "ko"}

    out = rerank_eval.final_cutoff([*korean_units(*[0.8] * 20), korean_text])

    assert out["ko"]["units"] == 21
    assert out["en"]["units"] == 0


@pytest.mark.parametrize(
    "text, language",
    [("삼성전자 EBITDA는?", "ko"), ("What was Samsung's revenue?", "en"), ("", "en")],
)
def test_text_language_is_korean_when_the_text_holds_hangul(text, language):
    assert text_language(text) == language


# ---- the floor and the refusal side --------------------------------------------------------------


def test_the_floor_is_the_lowest_korean_unit_less_the_margin_english_shifted_by_the_cutoff_gap():
    english = [answerable(f"e{i}", 0.72, "en") for i in range(12)]
    records = [*korean_units(0.62, *[0.8] * 19), *pairs(10, 0.8, 0.7), *english]

    out = rerank_eval.final_cutoff(records)

    assert out["ko"]["floor"] == 0.619
    gap = out["ko"]["cutoff"] - out["en"]["cutoff"]
    assert out["en"]["floor"] == pytest.approx(0.619 - gap)


def test_the_refusal_side_is_read_per_search_and_never_moves_the_cutoff():
    base = korean_units(*[0.8] * 20)
    partial = record(
        "par-001", "ko", search([1], [0.9]), search(top5=(0.3, 0.2, 0.1, 0.1, 0.1)), outcome="partial"
    )
    refused = [refusal("pr-f2-t", 0.9), refusal("pr-d3-t", 0.5), partial]

    out = rerank_eval.final_cutoff([*base, *refused])

    assert out["ko"]["cutoff"] == rerank_eval.final_cutoff(base)["ko"]["cutoff"]
    assert out["refusal_side"] == [
        {"id": "pr-f2-t", "language": "ko", "top": 0.9, "clears": True},
        {"id": "pr-d3-t", "language": "ko", "top": 0.5, "clears": False},
        {"id": "par-001", "language": "ko", "top": 0.3, "clears": False},
    ]
    assert out["refusal_cleared"] == 1


def test_an_unsearched_refusal_probe_is_not_on_the_refusal_side():
    unsearched = record("pr-a1-t", "en", sources=0, outcome="refuse", split="tuning")

    assert rerank_eval.final_cutoff([*korean_units(*[0.8] * 20), unsearched])["refusal_side"] == []


def test_a_search_covering_no_source_in_an_answer_question_is_not_on_the_refusal_side():
    stray = record("num-1", "ko", search([1], [0.8]), search(top5=(0.3, 0.2, 0.1, 0.1, 0.1)))

    assert rerank_eval.final_cutoff([*korean_units(*[0.8] * 20), stray])["refusal_side"] == []


# ---- the probes' searches (evals.run --resolved on the probe set) --------------------------------


def test_a_no_source_question_the_node_proceeded_on_is_searched_and_its_top_5_scored():
    q = question([], id="pr-f1-t", outcome="refuse", type="unanswerable")
    groups = resolved.grouper(SPLIT_SNAPSHOT, {"pr-f1-t": understood(id="pr-f1-t")})

    [rec] = score_questions(
        [q],
        SPLIT_SNAPSHOT,
        lambda t, f, k: [_chunk(i) for i in range(6)],
        groups=groups,
        reorder=rerank_eval.Reorder(ScoreByContent(), 50),
    )

    assert rec["searches"] == 1
    assert rec["rerank_scores"][0]["ranks"] == []
    assert len(rec["rerank_scores"][0]["top5"]) == 5
    assert rec["outcome"] == "refuse"


def test_a_no_source_question_without_an_understand_record_is_not_searched():
    q = question([], id="un-001", outcome="refuse", type="unanswerable")

    [rec] = score_questions(
        [q], SPLIT_SNAPSHOT, lambda t, f, k: [_chunk(0)], groups=resolved.grouper(SPLIT_SNAPSHOT, {})
    )

    assert rec["searches"] == 0


def test_records_carry_what_the_rule_reads():
    q = question([_src(FILING)], id="text-001-en", language="en", duplicate_of="text-001")

    [rec] = score_questions([q], SPLIT_SNAPSHOT, lambda t, f, k: [], groups=lambda q: ("", []))

    assert (rec["set"], rec["split"], rec["outcome"], rec["duplicate_of"]) == (
        "development",
        None,
        q.outcome,
        "text-001",
    )


def test_load_reads_the_records_of_the_questions_sets_including_probes(tmp_path):
    path = tmp_path / "u.json"
    probe = understood(id="pr-f1-t", set="probe")
    path.write_text(json.dumps({"kind": "understand", "questions": [understood(), probe]}))
    q = question([], id="pr-f1-t", set="probe", split="tuning", outcome="refuse", type="unanswerable")

    run = resolved.load(path, [q])

    assert set(run.records) == {"pr-f1-t"}
    assert resolved.queries_by_text([q], run.records) == {
        "삼성전자 2025년 매출액은?": ("삼성전자 2025년 매출액은?", "매출액", "수익의 구성")
    }


def test_the_provisional_report_reads_only_questions_with_sources():
    searched_refusal = {"id": "r", "language": "ko", "sources": 0, "rerank_scores": [search(top5=[0.1] * 5)]}
    base = [answerable(f"k{i}", 0.8) for i in range(5)]

    with_refusal = rerank_eval.cutoff_report([*base, searched_refusal], keep=1.0)["ko"]

    assert with_refusal == rerank_eval.cutoff_report(base, keep=1.0)["ko"]


# ---- python -m evals.rerank_eval: the rule over two saved runs -------------------------------------


def run_file(tmp_path, name, records, set="development", half=None, resolved=True, reranked=True):
    path = tmp_path / name
    settings = {
        "resolved": {"file": rerank_eval.UNDERSTAND_RUN, "sha256": rerank_eval.UNDERSTAND_SHA256}
        if resolved
        else None,
        "reranker": {"id": "voyage/rerank-3", "instruction": "abc"} if reranked else None,
    }
    path.write_text(json.dumps({"set": set, "half": half, "settings": settings, "questions": records}))
    return path


def test_main_writes_the_rule_result_from_a_development_and_a_tuning_probe_run(tmp_path, capsys):
    dev = run_file(tmp_path, "dev.json", korean_units(*[0.8] * 20))
    probes = run_file(tmp_path, "pr.json", [answerable("pr-c1-t", 0.9, split="tuning")], "probe", "tuning")

    assert rerank_eval.main([str(dev), str(probes), "--out", str(tmp_path / "out")]) == 0

    [saved] = (tmp_path / "out").glob("*_cutoff.json")
    result = json.loads(saved.read_text())
    assert result["ko"]["cutoff"] == 0.799
    assert result["ko"]["units"] == 21
    assert [r["path"] for r in result["runs"]] == [str(dev), str(probes)]
    assert "cutoff" in capsys.readouterr().out.lower()


@pytest.mark.parametrize(
    "dev_kw, probe_kw",
    [
        ({"set": "probe", "half": "tuning"}, {"set": "probe", "half": "tuning"}),  # no development run
        ({}, {"set": "probe", "half": None}),  # the whole probe set, judging half included
        ({}, {"set": "probe", "half": "judging"}),
        ({"resolved": False}, {"set": "probe", "half": "tuning"}),  # gold filters, not the node's
        ({}, {"set": "probe", "half": "tuning", "reranked": False}),
    ],
)
def test_main_refuses_runs_the_rule_does_not_read(tmp_path, capsys, dev_kw, probe_kw):
    dev = run_file(tmp_path, "dev.json", korean_units(*[0.8] * 20), **dev_kw)
    probes = run_file(tmp_path, "pr.json", [], **probe_kw)

    assert rerank_eval.main([str(dev), str(probes), "--out", str(tmp_path)]) == 1
    assert capsys.readouterr().err


def test_main_refuses_runs_reranked_with_different_instructions(tmp_path, capsys):
    dev = run_file(tmp_path, "dev.json", korean_units(*[0.8] * 20))
    probes = run_file(tmp_path, "pr.json", [], "probe", "tuning")
    data = json.loads(probes.read_text())
    data["settings"]["reranker"]["instruction"] = "other"
    probes.write_text(json.dumps(data))

    assert rerank_eval.main([str(dev), str(probes), "--out", str(tmp_path)]) == 1
    assert "instruction" in capsys.readouterr().err


def test_main_refuses_another_understand_run_a_company_slice_and_mismatched_snapshots(tmp_path, capsys):
    dev = run_file(tmp_path, "dev.json", korean_units(*[0.8] * 20))
    probes = run_file(tmp_path, "pr.json", [], "probe", "tuning")
    original = json.loads(probes.read_text())
    for change in (
        lambda d: d["settings"]["resolved"].update(sha256="other"),
        lambda d: d["settings"].update(companies=["005930"]),
        lambda d: d.update(snapshot={"sha256": "other"}),
    ):
        data = json.loads(json.dumps(original))
        change(data)
        probes.write_text(json.dumps(data))

        assert rerank_eval.main([str(dev), str(probes), "--out", str(tmp_path)]) == 1
        assert capsys.readouterr().err


# ---- second doubt cycle -------------------------------------------------------------------------


def test_under_20_questions_the_refusal_bound_is_reported_not_applied():
    english = [answerable(f"e{i}", 0.75, "en") for i in range(15)]
    weak = record("weak-en", "en", search([7], [0.9], top5=(0.31, 0.2, 0.1, 0.1, 0.1)))

    en = rerank_eval.final_cutoff([*korean_units(*[0.7] * 20), *english, weak])["en"]

    assert en["bound_applies"] is False
    assert en["cutoff"] == 0.699
    assert en["cutoff_refusals"] == ["weak-en"]


def test_a_question_whose_searches_found_no_passage_is_listed_apart_from_the_bound():
    nothing = record("nothing", "ko", search([None], [None], top5=()))

    ko = rerank_eval.final_cutoff([*korean_units(*[0.8] * 20), nothing])["ko"]

    assert ko["no_passages"] == ["nothing"]
    assert ko["cutoff_refusals"] == []
    assert ko["cutoff"] == 0.799


def test_the_floor_never_sits_above_the_cutoff():
    low = [
        record(f"low{i}", "ko", search([7], [0.95], top5=(s, 0.2, 0.1, 0.1, 0.1)))
        for i, s in enumerate((0.3, 0.32, 0.34))  # their best passages: under every unit
    ]

    ko = rerank_eval.final_cutoff([*korean_units(*[0.8] * 20), *low])["ko"]

    assert ko["cutoff"] == 0.319
    assert ko["floor"] <= ko["cutoff"]


def test_pairs_match_on_the_searchs_target_when_recorded():
    def targeted(id, score, language, target, **kw):
        return record(id, language, search([1], [score]) | {"target": target}, **kw)

    records = [*korean_units(*[0.8] * 20)]
    for i in range(8):
        records.append(targeted(f"p{i}", 0.8, "ko", "A|2025FY"))
        records.append(targeted(f"p{i}-en", 0.7, "en", "A|2025FY", duplicate_of=f"p{i}"))
    records.append(targeted("q", 0.8, "ko", "A|2025FY"))
    records.append(targeted("q-en", 0.2, "en", "A|2024FY", duplicate_of="q"))  # another period: no pair

    en = rerank_eval.final_cutoff(records)["en"]

    assert en["pairs"] == 8
    assert en["offset"] == pytest.approx(0.1)
    assert en["unpaired_duplicates"] == ["q-en"]


def test_a_resolved_search_records_its_target():
    q = question([_src(FILING)])
    groups = resolved.grouper(SPLIT_SNAPSHOT, {"num-001": understood()})

    [rec] = score_questions(
        [q],
        SPLIT_SNAPSHOT,
        lambda t, f, k: [_chunk(i) for i in range(6)],
        groups=groups,
        reorder=rerank_eval.Reorder(ScoreByContent(), 50),
    )

    assert rec["rerank_scores"][0]["target"].endswith("|2025:FY|..|")


# ---- the agent's own searches (task 6b.9, ADR 0055 decision 8) ------------------------------------


def agent_search(target_company, period, kept=(), dropped=(), fallback=False, cutoff=0.6666):
    """One agent search: (chunk index, score) pairs kept and dropped, ranks in that order."""
    from backend.agent.retrieve import Passage, SearchResult, Target

    pairs = [*kept, *dropped]
    passages = [
        Passage(f"{FILING}#{i}", _chunk(i, "총 계 | 3,336,059" if i == 3 else "x"), s, n, n, 0.0, (n,))
        for n, (i, s) in enumerate(pairs, 1)
    ]
    return SearchResult(
        queries=("q",),
        passages=tuple(passages[: len(kept)]),
        dropped=tuple(passages[len(kept) :]),
        pool=10,
        fallback=fallback,
        error=None,
        retried=False,
        model="m",
        total_tokens=1,
        search_ms=1.0,
        rerank_ms=1.0,
        target=Target(target_company, period=period),
        cutoff=None if fallback else cutoff,
    )


def test_an_agent_search_scores_its_top_5_and_the_gold_sources_its_target_covers():
    from backend.agent.resolve import Company

    samsung = Company("005930", "00126380", "삼성전자")
    q = question([_src(FILING)])
    s = agent_search(samsung, "2025FY", kept=[(1, 0.9)], dropped=[(3, 0.65), (4, 0.2)])

    [rec] = rerank_eval.agent_scores(q, [s], SPLIT_SNAPSHOT)

    assert rec["ranks"] == [2] and rec["expected"] == [0.65]
    assert rec["top5"] == [0.9, 0.65, 0.2] and rec["fallback"] is False
    assert rec["target"].endswith("|2025:FY|..|")


def test_a_section_the_agent_read_whole_is_no_search_to_set_a_cutoff_on():
    from dataclasses import replace

    from backend.agent.resolve import Company

    samsung = Company("005930", "00126380", "삼성전자")
    read = replace(agent_search(samsung, "2025FY", kept=[(1, 0.9)]), read=("II. 사업의 내용",))

    assert rerank_eval.agent_scores(question([_src(FILING)]), [read], SPLIT_SNAPSHOT) == []


def test_a_source_the_agent_searchs_target_does_not_cover_is_not_expected_there():
    from backend.agent.resolve import Company

    samsung = Company("005930", "00126380", "삼성전자")
    q = question([_src(FILING)])
    [rec] = rerank_eval.agent_scores(q, [agent_search(samsung, "2026Q3", kept=[(3, 0.9)])], SPLIT_SNAPSHOT)

    assert rec["ranks"] == [] and rec["expected"] == []


def test_a_fallback_agent_search_is_unscored():
    from backend.agent.resolve import Company

    samsung = Company("005930", "00126380", "삼성전자")
    s = agent_search(samsung, "2025FY", kept=[(3, None), (1, None)], fallback=True)

    [rec] = rerank_eval.agent_scores(question([_src(FILING)]), [s], SPLIT_SNAPSHOT)

    assert rec["fallback"] is True and rec["ranks"] == [1] and rec["expected"] == [None]


def answer_run(tmp_path, name, records, sets=("development",), mode="agent", half=None, **extra):
    path = tmp_path / name
    data = {
        "kind": "answer",
        "mode": mode,
        "sets": list(sets),
        "half": half,
        "oracle": False,
        "complete": True,
        "snapshot": {"sha256": "s"},
        "ids": None,
        "limit": None,
        "record": {"git": {"commit": "c1"}},
        "questions": [{"id": r["id"], "rerank": r} for r in records],
    } | extra
    path.write_text(json.dumps(data))
    return path


def test_main_applies_the_rule_to_two_agent_answer_runs(tmp_path, capsys):
    dev = answer_run(tmp_path, "dev.json", korean_units(*[0.8] * 20))
    probes = answer_run(
        tmp_path, "pr.json", [answerable("pr-c1-t", 0.9, split="tuning")], ("probe",), half="tuning"
    )

    assert rerank_eval.main(["--agent", str(dev), str(probes), "--out", str(tmp_path / "out")]) == 0

    [saved] = (tmp_path / "out").glob("*_cutoff_agent.json")
    result = json.loads(saved.read_text())
    assert result["mode"] == "agent" and result["ko"]["cutoff"] == 0.799 and "floor" in result["ko"]
    assert "cutoff" in capsys.readouterr().out.lower()


@pytest.mark.parametrize(
    "dev_kw, probe_kw",
    [
        ({"mode": "pipeline"}, {}),
        ({}, {"half": None}),  # the whole probe set, judging half included
        ({}, {"half": "judging"}),
        ({"oracle": True}, {}),
        ({"complete": False}, {}),
        ({"snapshot": {"sha256": "other"}}, {}),
        ({"sets": ["development", "probe"]}, {}),
        ({"ids": ["num-001"]}, {}),  # a subset is "complete" over what it selected
        ({"limit": 10}, {}),
        ({}, {"ids": ["pr-c1-t"]}),
        ({"record": {"git": {"commit": "c2"}}}, {}),  # different code searched each half
    ],
)
def test_main_refuses_agent_runs_the_rule_does_not_read(tmp_path, capsys, dev_kw, probe_kw):
    dev = answer_run(tmp_path, "dev.json", korean_units(*[0.8] * 20), **dev_kw)
    probe = {"sets": ("probe",), "half": "tuning"} | probe_kw
    probes = answer_run(tmp_path, "pr.json", [], **probe)

    assert rerank_eval.main(["--agent", str(dev), str(probes), "--out", str(tmp_path)]) == 1
    assert capsys.readouterr().err
