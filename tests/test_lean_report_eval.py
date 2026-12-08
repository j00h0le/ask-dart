"""The report set and its scoring (task L.10): gold figures found in the report and in its table, cited
chunks stored, parts the check removed, Ragas on the report's own sentences. Fakes only, besides the
integration check of the gold figures against the stored statements."""

from __future__ import annotations

import contextlib
import json

import pytest

from backend.ingest import store
from backend.lean.agent import Result
from backend.lean.report import Cell, Report, Section, Sentence, Table, TableRow
from backend.lean.tools import Registry, Source
from evals import lean_reports, ragas_scores
from evals.lean_reports import load_requests, ragas_inputs, record, summarise
from evals.snapshot import load_snapshot

REQUESTS = {r.id: r for r in load_requests()}
REV, OP = "20260312001230#40:r0c0", "20260312001230#40:r4c0"


def registry():
    reg = Registry()
    for sid, account, value in ((REV, "매출액", "5,766.8억원"), (OP, "영업이익", "2,513.9억원")):
        text = f"[{sid}] 2025FY · {account} (연결) · 누적 · {value}"
        reg.add(Source(sid, "figure", "한미반도체", "20260312001230", "", account, text, "2025FY", "연결"))
    reg.add(
        Source("calc:1", "calc", "한미반도체", "", "", "영업이익률", f"[calc:1] = 43.59%\ninputs:\n[{OP}] x")
    )
    reg.add(Source("r#div4:thstrm", "fact", "한미반도체", "r", "사업보고서", "배당", "배당 | 760억원"))
    return reg


def report(
    sentences=(("매출액은 5,766.8억원입니다.", [REV]),), table=True, missing=("목표는 없습니다.",), removed=0
):
    row = TableRow(label="영업이익", basis="연결", measure="누적", cells=[Cell(id=OP, value="2,513.9억원")])
    return Report(
        title="한미반도체",
        table=Table(columns=["2025FY"], rows=[row]) if table else None,
        sections=[Section(heading="실적", sentences=[Sentence(text=t, ids=i) for t, i in sentences])],
        missing=list(missing),
        removed=removed,
    )


def result(rep=None, outcome="partial", **kw):
    return Result(
        answer="보고서" if rep else "",
        stop=None,
        trace=(),
        registry=registry(),
        usd=0.1,
        outcome=outcome,
        report=rep,
        **kw,
    )


def scored(rep, rid="rep-008", stored=lambda keys: keys, **kw):
    return record(REQUESTS[rid], result(rep, **kw), None, stored=stored)


def test_the_set_is_a_handful_of_requests_with_gold_figures_and_none_l9_was_tuned_on():
    assert len(REQUESTS) == 8 and all(r.figures for r in REQUESTS.values())
    assert {r.outcome for r in REQUESTS.values()} == {"answer", "partial"}
    assert not any(
        name in r.question for r in REQUESTS.values() for name in ("삼성전자", "SK하이닉스", "NAVER")
    )


def test_gold_figures_count_in_the_sentences_or_the_table():
    rec = scored(report())
    assert rec["figures"] == {"gold": 2, "found": 2, "in_table": 1, "missed": []}
    assert rec["outcome_ok"] is True


def test_a_figure_the_report_does_not_state_is_missed_by_name():
    rec = scored(report(table=False))
    assert rec["figures"]["found"] == 1 and rec["figures"]["missed"] == ["한미반도체 2025FY 영업이익"]


def test_a_report_in_the_other_language_is_marked():
    assert scored(report())["language_ok"] is True
    assert scored(report(), rid="rep-007")["language_ok"] is False
    english = report((("Revenue of 한미반도체 (매출액) was KRW 576.68 billion in 2025.", [REV]),))
    assert scored(english, rid="rep-007")["language_ok"] is True
    assert scored(None, outcome="error")["language_ok"] is None
    assert summarise([scored(report()), scored(report(), rid="rep-007")])["language"] == 1


def test_no_report_finds_nothing_and_is_not_right():
    rec = scored(None, outcome="error")
    assert rec["figures"]["found"] == 0 and rec["outcome_ok"] is False and rec["citations"] is None
    assert rec["error"] == "no_reply"


def test_cited_chunks_are_looked_up_a_calculations_inputs_too_and_dart_facts_counted_apart():
    rep = report(
        (("매출.", [REV]), ("이익률은 43.59%입니다.", ["calc:1"]), ("배당.", ["r#div4:thstrm"])), table=False
    )
    seen = []

    def stored(keys):
        seen.append(keys)
        return {("20260312001230", 40)}

    rec = scored(rep, stored=stored)
    assert rec["citations"] == {"chunks": 2, "stored": 2, "not_stored": [], "report_facts": 1}
    assert seen == [{("20260312001230", 40)}]
    assert scored(rep, stored=lambda keys: set())["citations"]["not_stored"] == [REV, OP]


def test_ragas_reads_the_sentences_without_ids_and_not_the_table_or_the_gaps():
    inputs = ragas_inputs(REQUESTS["rep-008"], result(report()))
    assert inputs["response"] == "매출액은 5,766.8억원입니다."
    assert inputs["user_input"] == REQUESTS["rep-008"].question
    assert len(inputs["retrieved_contexts"]) == 4
    assert ragas_inputs(REQUESTS["rep-008"], result(None, outcome="refuse")) is None


def test_the_summary_adds_up_figures_citations_and_removed_parts():
    good, bad = scored(report()), scored(report(table=False, removed=2))
    good["ragas"], bad["ragas"] = {"faithfulness": 1.0}, {"faithfulness": None}
    s = summarise([good, bad])
    assert s["figures"] == {"gold": 4, "found": 3, "in_table": 1, "rate": 0.75}
    assert s["removed_parts"] == 2 and s["n"] == 2 and s["errors"] == 0
    assert s["citations"]["rate"] == 1.0
    assert s["ragas"]["faithfulness"] == {"mean": 1.0, "n": 1}


def test_main_saves_the_run_with_the_reports_themselves(monkeypatch, tmp_path):
    modes = []

    @contextlib.contextmanager
    def fake_ask(mode="answer"):
        modes.append(mode)
        yield lambda q: result(report())

    monkeypatch.setattr(lean_reports, "real_ask", fake_ask)
    monkeypatch.setattr(lean_reports, "real_stored", lambda: contextlib.nullcontext(lambda keys: keys))
    code = lean_reports.main(["--ids", "rep-008", "--no-ragas", "--out", str(tmp_path)])
    saved = json.loads(next(tmp_path.glob("*_report_lean.json")).read_text(encoding="utf-8"))
    assert code == 0 and modes == ["report"] and saved["kind"] == "report" and saved["complete"] is True
    assert saved["reports"][0]["report"]["title"] == "한미반도체"
    assert saved["report_set"]["sha256"] and saved["record"]["prompts"]["files"]["backend/lean/report.md"]
    assert saved["record"]["caps"]["max_steps"] == lean_reports.REPORT_CAPS.max_steps


def test_the_report_metrics_are_two_of_the_lean_evals():
    assert set(lean_reports.METRICS) == {"faithfulness", "answer_relevancy"} <= set(ragas_scores.METRICS)


@pytest.mark.integration
def test_every_gold_figure_is_the_stored_statements_value():
    allowed = set(load_snapshot().rcept_nos)
    with store.connect() as conn:
        for r in REQUESTS.values():
            for f in r.gold:
                assert f["rcept_no"] in allowed
                rows = conn.execute(
                    "select distinct coalesce(ytd_amount, balance) from public.financials"
                    " where rcept_no = %s and account_id = %s and basis = '연결'"
                    " and statement in ('BS', 'IS', 'CIS') and coalesce(account_detail, '-') in ('-', '')",
                    (f["rcept_no"], f["account_id"]),
                ).fetchall()
                assert [int(x[0]) for x in rows] == [f["value"]], f["label"]
