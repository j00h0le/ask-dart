"""The answer-level eval (task 6a.14, SPEC §2 A1–A5, §12.3): the whole pipeline on the development set and
the probes, each answer scored in code and by the AI judge.

    uv run --group embed python -m evals.answer [--set development probe notes] [--ids <id> ...] [--limit N]
        [--agent [--table-render off|plain|labelled]] [--oracle] [--facts] [--no-judge | --ragas]
        [--max-spend 8]
    uv run --group embed python -m evals.answer --set held_out --held-out-run step9 ...  # step 9 only, once
    uv run python -m evals.answer split <run>.json <oracle run>.json
    uv run python -m evals.answer rescore <run>.json [<new file>.json]

Needs the local stack and the pipeline's keys (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `VOYAGE_API_KEY`);
searches only the frozen corpus snapshot's filings. The held-out set runs only
at step 9, on its own, with `--held-out-run` (ADR 0020, 0080).

**Per question** (`score`):
- **outcome** against the expected one. An ask-back is right only when it offers the gold candidates
  (`clarify_options` name them; compared by stock code, `evals.understand.gold_candidates`). Follow-ups
  carry their recorded turns as history. Where a refusal came from: understand, generate (no claim
  drafted) or verify (every claim dropped).
- **numbers (A5):** each gold figure the question asked for must appear in the published claims (figures
  it didn't ask for are listed in `context_figures.json`, ADR 0057; `numbers_all` still counts every gold
  figure, reported beside A5, and `rescore` recomputes a saved run's A5, reading its recorded misses
  again), read with verify's amount reader
  (`read_amounts`) after unit normalisation and matched within display rounding (`matches`), of its
  dimension (money, or money too when the label says per share, shares, percent or %p); an answer
  more precise than its gold figure (48.59% against 48.6%) matches within half a unit of the gold's last
  digit, a unit in brackets after its number (117(단위: 백만원), 117 (in millions of won)) is that
  number's unit, an English headcount may take its unit from a table's column header or "headcount rose
  from … to …", and the
  pipeline's own display rounding (-7.5억원 for -754 백만원) within 5 %. Units the reader skips (명,
  배, 사, US$/MT) match a number followed by that unit word (or, with none, any number not a date),
  citation markers removed first. A refusal or an error matches nothing. **Not checked** (the judge's
  correctness covers them): sign, and which company or year a figure is stated for (two companies'
  figures swapped still match); amounts the reader can't parse (59억 6,978만 주, 7억 5,400만원) miss.
- **citations (A1):** every chunk a kept claim cites (a passage, or a statement figure's cell; a
  calculation's inputs included) must be stored in the snapshot; figures cited as DART's structured data
  have no chunk and are counted apart. Near-certain by construction (ids come from search hits), so a
  miss means a bug; a cell's row and column aren't checked.
- **gap (partials):** when a partial is expected and the pipeline answers, whether it states something
  missing other than verify's generic dropped-claim line, and the share of the gold `missing` items'
  words found in it (read, not gated). Verify makes any answer with a dropped claim partial, so outcome
  accuracy on partials also moves with drops.
- **judge (A2, correctness):** on answers and partials only (a refusal has nothing to judge, task 6a.12's
  finding): support per published claim, correctness of the published answer against gold (a follow-up
  with its earlier turns). Unscored items (a model error) are re-judged once (ADR 0060 decision 1; the
  record lists what was, `rejudged`), then counted, never folded into a rate. Verdicts are cached in
  `data/cache/judge/` by what was sent (`judge.cache_key`); the run records hits and misses.
- **agent fields** (`--agent`, task 6b.7): research loops, tool calls and their outcomes per tool, the
  caps hit and whether the best-effort step ran; zeros for a question that never reached research. The
  route and who wrote the sub-questions (task 6b.11), and every summary split by route (`route:simple`,
  `route:complex`), so cost and latency are read per route (ADR 0061 decision 9).
  Pipeline runs and runs saved before 6b.7 carry none and still load, summarise and compare.
- **ragas** (`--ragas`, task L.8): v2's metrics and settings (`evals/ragas_scores.py`) in place of our judge,
  for the v1–v2 comparison; its spend counts toward `--max-spend`.
- **confidently wrong:** an answer or partial with a claim judged unsupported or an item judged wrong;
  its own headline number, never merged with refusals; unknown while any judge item is unscored.
- cost, seconds, model fallbacks, reranker fallbacks and retries, and drops by stage and reason
  (`Result.drops`, ADR 0051).
- **notes facts** (`--facts`, task 6a.15, ADR 0037 stage A): facts read, and those the kept claims cite,
  a fact cited by the notes section alone (`#xbrlN`, no cell) counted apart; the run records the
  `get_facts` module's hash (frozen before scoring). Off, the run says so. The notes set (`notes`) runs
  like the others.

**Agent mode** (`--agent`): `answer_question(mode="agent")` with the research loop (task 6b.8); refused
until that step exists, and with `--facts` (the research step reads no notes facts). Its parallel loops
borrow connections from a pool. The run, its record and its file name (`_agent`) name the mode, and its
search settings carry agent mode's own cutoffs. `--table-render` sets `get_table`'s render (task 6b.13;
`off` drops the tool, for its keep reads); the run records it (`table_render`, null in pipeline mode).

**The run:** one question after another on one connection, each logged as an `answer_scored` JSON line;
before each question the run stops if one more could pass `--max-spend` (a question's cap plus a judge
reserve), and a provider stop (billing, auth) in the pipeline or the judge ends it after scoring the
question in hand, saved and flagged incomplete. The run record is taken before the first question.
Rates come with Wilson 95% intervals by set, language, probe half, type and expected outcome; an error
counts as a miss in every rate (`unanswered` adds ask-backs and errors to refusals), and only latency
and the judge's rates leave errors out. Follow-ups replay their recorded turns as history, not through
the ask-back's interrupt and resume. A question stopped at its time cap leaves its worker running in
the background (graph.py), whose later spend isn't counted.

**The oracle-evidence run** (`--oracle`): the same questions, each search answered by the chunks that
hold its gold sources' quotes (the search's companies only: a quote often sits in a later filing's
comparative column), scored 1.0 so the cutoff keeps them, up to the 5 a search keeps. A miss in the
normal run (a wrong outcome, a gold figure missed, a confidently-wrong answer) is split into search,
understand, unstable understand (the runs resolved it differently) or generation or verification
(`split`, FinanceBench's design); gold sources no chunk holds are listed. The understand node and
`get_financials` run as usual.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import logging
import math
import re
import statistics
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, replace
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from functools import cache
from pathlib import Path
from typing import Any

from backend.agent.generate import Answer, Drop
from backend.agent.graph import PROVIDER_STOP, Result
from backend.agent.tools import TABLE_RENDER
from backend.agent.understand import Turn, Understanding
from backend.agent.verify import (
    EN_NUM,
    Amount,
    date_like,
    is_drop_line,
    matches,
    read_amounts,
    read_english_won,
)
from backend.llm.call import LLMStop
from backend.llm.settings import QUESTION_MAX_USD, RUN_MAX_USD
from backend.search.keyword import Hit, SearchFilters
from backend.search.rerank import Scored
from evals import ragas_scores
from evals.scoring import normalise
from evals.testset import Figure, Question, Source, load_testset
from evals.understand import gold_candidates, rate

log = logging.getLogger("answer")

EVALS = Path(__file__).parent
FILES = {
    "development": EVALS / "testset.jsonl",
    "held_out": EVALS / "testset.jsonl",  # opened only by `select`'s `held_out_run`
    "probe": EVALS / "probes.jsonl",
    "notes": EVALS / "notes_set.jsonl",
    "research": EVALS / "research_set.jsonl",
}
HELD_OUT_RUNS = ["step9"]  # ADR 0080: the held-out set's only answer runs before hosting
RESULTS_DIR = EVALS / "results"
ANSWERED = ("answer", "partial")
TOOL_OUTCOMES = ("ok", "empty", "refused", "invalid", "failed")  # `tools.ToolCounts`, summed per question

# ---------------------------------------------------------------- numbers (A5)

MONEY_UNITS = {"원": 1, "천원": 10**3, "백만원": 10**6, "억원": 10**8, "조원": 10**12}
_PER_SHARE_LABEL = re.compile(r"주당|per share", re.IGNORECASE)
_NUMBER = r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_PLAIN = re.compile(rf"(?<![\d.,]){_NUMBER}")
_MARKER = re.compile(r"\[\d+\]")  # a citation number in the published text
_BRACKET_UNIT = re.compile(r"(?<=[\d)])\s?\(단위\s?:?\s?([^\s(),]+)\)")  # "117(단위: 백만원)" is 117백만원
# a plain figure's unit word must follow it; a unit with none (US$/MT) takes any number but a date's
PLAIN_UNIT_WORDS = {"명": r"\s?명", "배": r"\s?배", "사": r"\s?(?:개\s?)?사"}
_NOT_A_DATE = r"(?!\s?(?:년|월|일|분기))"
DISPLAY_RTOL = Decimal("0.05")  # how far the pipeline's own display rounding may sit from the value
# English answers (checkpoint 6a), read only for English questions so Korean scoring stays as it was:
# what verify's reader leaves out. Won with no scale word or with KRW after it: verify's own English
# reader (`read_english_won`, shared since task 6a.19); shares with share-class words between ("28,600
# treasury common shares"), and people named with a word ("2,390 full-time staff"). A year, or a day
# after a month name, is never one of these.
_EN_NUM = EN_NUM
_EN_SHARE_CLASS = r"(?:treasury|common|preferred|ordinary|outstanding|registered|new|own|stock)"
_EN_SHARES = re.compile(rf"{_EN_NUM}\s(?:{_EN_SHARE_CLASS}\s){{1,2}}shares?\b", re.IGNORECASE)
_EN_PEOPLE_QUALIFIER = (
    r"(?:full-time|part-time|permanent|regular|contract|temporary|total|registered|minority)"
)
_EN_PEOPLE = (
    rf"\s?(?i:(?:{_EN_PEOPLE_QUALIFIER}\s)?(?:employees|people|persons|staff|workers|members"
    r"|shareholders|directors|officers|executives)\b(?!'))"
)

# "117 (in millions of won)" is 117 million won
_EN_BRACKET_UNIT = re.compile(
    r"(?<=\d)\s?\(in (million|billion|trillion)s? of (?:Korean )?won\)", re.IGNORECASE
)
_EN_HEADCOUNT_CHANGE = re.compile(  # "headcount rose from 2,083 at December 31, 2023 to 3,025"
    rf"\bheadcount\b[^.|\n]*?\bfrom\s{_EN_NUM.replace('<n>', '<start>')}"
    rf"[^.|\n]*?\bto\s{_EN_NUM.replace('<n>', '<end>')}",
    re.IGNORECASE,
)
_EN_PEOPLE_HEADER = re.compile(r"(?:(?:total|number of)\s)?(?:employees|headcount|staff)", re.IGNORECASE)
_TABLE_RULE = re.compile(r"\|[\s:|-]+\|")
_BARE_YEAR = re.compile(r"(?:19|20)\d{2}")


def _english_headcounts(text: str) -> list[str]:
    """Headcounts in an English answer with no people word after them: both ends of a stated change, and
    the cells of a markdown table's column headed as a number of people."""
    found = [m.group(g) for m in _EN_HEADCOUNT_CHANGE.finditer(text) for g in ("start", "end")]
    lines = [[c.strip() for c in line.strip().strip("|").split("|")] for line in text.splitlines()]
    raw = [line.strip() for line in text.splitlines()]
    columns: list[int] = []
    for i, cells in enumerate(lines):
        if not raw[i].startswith("|"):
            columns = []
        elif _TABLE_RULE.fullmatch(raw[i]) and i:
            columns = [k for k, head in enumerate(lines[i - 1]) if _EN_PEOPLE_HEADER.fullmatch(head)]
        else:
            found += [m.group() for k in columns if k < len(cells) and (m := _PLAIN.match(cells[k]))]
    return [n for n in found if not _BARE_YEAR.fullmatch(n)]


def _last_digit(written: Decimal) -> Decimal:
    """The value of a written number's last digit (47.2 → 0.1)."""
    exponent = written.as_tuple().exponent
    return Decimal(1).scaleb(exponent if isinstance(exponent, int) else 0)


def figure_target(f: Figure) -> tuple[Decimal, Decimal, frozenset[str]] | None:
    """A gold figure's magnitude in verify's base units, the value of its last written digit in those
    units, and the dimensions it may be written in; None for a unit the amount reader doesn't read."""
    written = abs(Decimal(str(f.value)))
    last_digit = _last_digit(written)
    if f.unit in MONEY_UNITS:
        # a per-share label: the reader marks 주당 only within 12 characters, so money counts too
        dims = {"per_share", "money"} if _PER_SHARE_LABEL.search(f.label) else {"money"}
        scale = MONEY_UNITS[f.unit]
        return written * scale, last_digit * scale, frozenset(dims)
    if f.unit == "%":
        return written, last_digit, frozenset({"percent", "pp"})
    if f.unit == "주":
        return written, last_digit, frozenset({"shares"})
    return None


def _plain_match(value: Decimal, unit: str, text: str, english: bool = False) -> bool:
    """A number followed by its unit word (or, for a unit without one, any number that isn't a date)
    that shows `value` rounded half up at its own precision, or is within half a unit of
    its last digit; in English answers, people may be named with a word ("2,083 employees")."""
    shown = [
        m.group("n")
        for m in re.finditer(f"(?P<n>{_PLAIN.pattern}){PLAIN_UNIT_WORDS.get(unit, _NOT_A_DATE)}", text)
    ]
    if english and unit == "명":
        shown += [m.group("n") for m in re.finditer(f"{_EN_NUM}{_EN_PEOPLE}", text) if not date_like(text, m)]
        shown += _english_headcounts(text)
    for written in shown:
        raw = written.lstrip("-").replace(",", "")
        step = Decimal(1).scaleb(-(len(raw.split(".")[1]) if "." in raw else 0))
        if Decimal(raw) == value.quantize(step, rounding=ROUND_HALF_UP) or _at_gold_precision(
            Decimal(raw), value, _last_digit(value)
        ):
            return True
    return False


def _display_rounding(shown: Decimal, step: Decimal, value: Decimal) -> bool:
    """The pipeline's own display of an amount (`show_amount`: -7.5억원 for -754 백만원), which can sit
    more than verify's 0.5 % from the value: rounded half up to the shown digit, within 5 %."""
    rounded = (value / step).quantize(Decimal(1), rounding=ROUND_HALF_UP) * step
    return value != 0 and rounded == shown and abs(value - shown) / value <= DISPLAY_RTOL


def _at_gold_precision(shown: Decimal, value: Decimal, last_digit: Decimal) -> bool:
    """An answer more precise than its gold figure (48.59% against gold 48.6%): within half a unit
    of the gold's last written digit, both ends included (47.2468% is 47.2% in gold and 47.25% shown)."""
    return abs(shown - value) <= last_digit / 2


def english_amounts(text: str) -> list[Amount]:
    """The English amounts `read_amounts` doesn't read, in its form: verify's English won reader, and
    shares with share-class words."""
    out = read_english_won(text)
    for m in _EN_SHARES.finditer(text):
        if date_like(text, m):
            continue
        raw = m.group("n")
        digits = raw.lstrip("-−–").replace(",", "")
        step = Decimal(1).scaleb(-(len(digits.split(".")[1]) if "." in digits else 0))
        out.append(Amount(Decimal(digits), "shares", step, raw[:1] in "-−–", m.group(), m.start()))
    return out


def figure_matched(f: Figure, text: str, english: bool = False) -> bool:
    text = _BRACKET_UNIT.sub(r"\1", _MARKER.sub(" ", text))
    if english:
        text = _EN_BRACKET_UNIT.sub(r" \1 won", text)
    if f.unit == "배":  # a ratio in times may be written as a percentage (1.145배 is 114.5%)
        percent = Figure(f.label, float(Decimal(str(f.value)) * 100), "%")
        if figure_matched(percent, text, english):
            return True
    target = figure_target(f)
    if target is None:
        return _plain_match(abs(Decimal(str(f.value))), f.unit, text, english)
    value, last_digit, dims = target
    return any(
        a.dim in dims
        and (
            matches(a, value)
            or _at_gold_precision(a.value, value, last_digit)
            or (a.dim != "percent" and _display_rounding(a.value, a.step, value))
        )
        for a in [*read_amounts(text), *(english_amounts(text) if english else ())]
    )


CONTEXT_FIGURES = EVALS / "context_figures.json"


def load_context(path: Path = CONTEXT_FIGURES) -> dict[str, frozenset[str]]:
    """Gold figures each question didn't ask for (task 6a.20, ADR 0057), checked against the question
    files: every id is a question, every label one of its gold figures, and one figure stays asked."""
    raw = json.loads(path.read_text(encoding="utf-8"))["context"]
    questions = {q.id: q for name in FILES for q in load_testset(FILES[name])}
    out: dict[str, frozenset[str]] = {}
    for qid, labels in raw.items():
        if qid not in questions:
            raise ValueError(f"{path.name}: no question {qid!r}")
        gold = [f.label for f in questions[qid].figures]
        if unknown := sorted(set(labels) - set(gold)):
            raise ValueError(f"{path.name}: {qid} has no gold figure {unknown}")
        if set(gold) <= set(labels):
            raise ValueError(f"{path.name}: {qid} keeps no asked figure")
        out[qid] = frozenset(labels)
    return out


@cache
def _context() -> dict[str, frozenset[str]]:
    return load_context()


def numbers_record(q: Question, unmatched: Sequence[str], context: frozenset[str] | None = None) -> dict:
    """A5's record from the gold figures a text missed: `ok` counts the asked figures (A5), `all_ok`
    every gold figure (reported beside it)."""
    ctx = _context().get(q.id, frozenset()) if context is None else context
    n = len(q.figures)
    return {
        "figures": n,
        "matched": n - len(unmatched),
        "asked": sum(f.label not in ctx for f in q.figures),
        "ok": not [label for label in unmatched if label not in ctx],
        "all_ok": not unmatched,
        "unmatched": list(unmatched),
    }


def number_check(q: Question, text: str, context: frozenset[str] | None = None) -> dict[str, Any] | None:
    """Each gold figure found in `text` (the published claims); None for a question without figures."""
    if not q.figures:
        return None
    unmatched = [f.label for f in q.figures if not figure_matched(f, text, english=q.language == "en")]
    return numbers_record(q, unmatched, context)


# ---------------------------------------------------------------- outcome


DECLINED = ("refuse", "partial")  # right where a refusal is expected: partial also gives related figures


def outcome_ok(q: Question, outcome: str, candidates: set[str]) -> bool:
    """The expected outcome (a refusal may be a partial, `DECLINED`); an ask-back must also offer the gold
    candidates."""
    if q.outcome == "refuse":
        return outcome in DECLINED
    if q.outcome == "clarify":
        return outcome == "clarify" and candidates == gold_candidates(q)
    return outcome == q.outcome


def refused_at(result: Result) -> str | None:
    """Which stage refused: understand (no answer drafted), generate (no claim) or verify (all dropped)."""
    if result.outcome != "refuse":
        return None
    if result.answer is None:
        return "understand"
    drafted = result.drafted
    return "verify" if drafted is not None and drafted.claims else "generate"


# ---------------------------------------------------------------- citations (A1)

ChunkKey = tuple[str, int]
Stored = Callable[[set[ChunkKey]], set[ChunkKey]]


def _cited_ids(answer: Answer, evidence: Any) -> list[str]:
    """Every id the kept claims cite, a calculation's inputs in its place, each once."""
    out: list[str] = []
    todo = [i for c in answer.claims for i in c.source_ids]
    while todo:
        i = todo.pop(0)
        if i in out:
            continue
        if i not in evidence.registry:  # counted as not stored by citation_check
            out.append(i)
            continue
        source = evidence.registry[i]
        if source.kind == "calculation":
            todo[:0] = list(source.inputs)
            continue
        out.append(i)
    return out


def citation_check(answer: Answer, evidence: Any, stored: Stored) -> dict[str, Any] | None:
    """Cited chunks found stored (one lookup); figures cited as DART's structured statement data apart, and
    DART report facts (`get_report_facts`, task 6b.10e) apart from both."""
    if not answer.claims:
        return None
    chunks: dict[str, ChunkKey] = {}
    dart_data = report_facts = 0
    unknown: list[str] = []
    for i in _cited_ids(answer, evidence):
        if i not in evidence.registry or "#" not in i:  # can't happen through generate; never crash a run
            unknown.append(i)
            continue
        if evidence.registry[i].kind == "dart_data":
            if evidence.registry[i].dataset == "report_facts":
                report_facts += 1
            else:
                dart_data += 1
            continue
        rcept_no, rest = i.split("#", 1)
        chunks[i] = (rcept_no, int(rest.split(":", 1)[0]))
    found = stored(set(chunks.values())) if chunks else set()
    not_stored = unknown + [i for i, key in chunks.items() if key not in found]
    return {
        "chunk_citations": len(chunks) + len(unknown),
        "stored": len(chunks) + len(unknown) - len(not_stored),
        "not_stored": not_stored,
        "dart_data": dart_data,
        "report_facts": report_facts,
    }


def fact_check(answer: Answer | None, evidence: Any, facts: Any) -> dict[str, Any] | None:
    """Notes facts (task 6a.15): how many were read, and how many the kept claims cite, through their
    cell or loosely (ADR 0037 decision 6: counted apart). None when the run didn't read facts."""
    if facts is None:
        return None
    ids = {f.citation.source_id: f.citation.mapped for f in facts.facts}
    cited = [i for i in _cited_ids(answer, evidence) if i in ids] if answer and answer.claims else []
    return {
        "read": len(facts.facts),
        "cited": len(cited),
        "cited_loose": sum(not ids[i] for i in cited),
        "missing": sorted({m.reason for m in facts.missing}),
    }


def stored_chunks(conn: Any, snapshot: Sequence[str]) -> Stored:
    """A lookup of chunks stored within the snapshot's filings, by (rcept_no, chunk_index)."""

    def lookup(keys: set[ChunkKey]) -> set[ChunkKey]:
        pairs = sorted(keys)
        rows = conn.execute(
            "select c.rcept_no, c.chunk_index from public.chunks c"
            " join unnest(%s::text[], %s::int[]) as k(rcept_no, chunk_index) using (rcept_no, chunk_index)"
            " where c.rcept_no = any(%s)",
            ([r for r, _ in pairs], [i for _, i in pairs], list(snapshot)),
        ).fetchall()
        return {(r, i) for r, i in rows}

    return lookup


# ---------------------------------------------------------------- gaps, drops, confidently wrong

_PARTICLE = re.compile(r"(의|은|는|이|가|을|를|와|과|도|만)$")


def _terms(text: str) -> list[str]:
    words = re.findall(r"[0-9A-Za-z가-힣~]{2,}", text.split("(", 1)[0])
    return [_PARTICLE.sub("", w) if len(w) > 2 else w for w in words]


def gap_check(q: Question, answer: Answer | None) -> dict[str, Any] | None:
    """On an expected partial that was answered: is something stated missing, how many of the gold
    `missing` items' words (before any bracket) does it name, and how many do generate's notes name
    (a gap the model filed as a caveat, task 6a.18)."""
    if q.outcome != "partial" or answer is None or answer.outcome not in ANSWERED:
        return None
    # verify adds a line whenever it drops a claim (generic or naming what it was about): no gap
    lines = [m for m in answer.missing if not is_drop_line(m)]
    stated = " ".join(lines)
    terms = [t for m in q.missing for t in _terms(m)]
    found = sum(t in stated for t in terms)
    in_notes = sum(t in " ".join(answer.caveats) for t in terms)
    return {
        "stated": bool(lines),
        "terms_found": round(found / len(terms), 3) if terms else None,
        "terms_in_notes": round(in_notes / len(terms), 3) if terms else None,
        "expected": list(q.missing),
        "got": list(answer.missing),
    }


def drop_counts(drops: Iterable[Drop]) -> dict[str, int]:
    return dict(sorted(Counter(f"{d.stage}:{d.reason}" for d in drops).items()))


def verify_drops(drops: Iterable[Drop], evidence: Any = None) -> list[dict[str, Any]]:
    """Every verify drop in full (task 6b.3), so whether it was right can be read: the claim, note or
    citation, the reason, its detail, the ids cited as written, and each cited calculation's inputs
    (a calculation id means nothing outside its run). Runs before 6b.3 have no `verify_drops` key, only
    `drops` counts: read it with `.get`, since a missing key is not an empty list. Passage ids are
    `rcept_no#chunk_index`, so they point at other text across a re-chunk."""
    registry = getattr(evidence, "registry", None)
    out = []
    for d in (d for d in drops if d.stage == "verify"):
        known = [i for i in d.source_ids if registry is not None and i in registry]
        out.append(
            {
                "what": d.what,
                "reason": d.reason,
                "detail": d.detail,
                "target": d.target,
                "source_ids": list(d.source_ids),
                "calc_inputs": {i: list(registry[i].inputs) for i in known if registry[i].inputs},
            }
        )
    return out


def confidently_wrong(outcome: str, judged: Mapping[str, Any] | None) -> bool | None:
    """An answer or partial with an unsupported claim or a wrong item; unknown while unjudged."""
    if outcome not in ANSWERED:
        return False
    if judged is None:
        return None
    support = [s["supported"] for s in judged.get("support", [])]
    correctness = judged.get("correctness")
    if False in support or (correctness and (correctness["verdict"] == "wrong" or correctness["wrong"])):
        return True
    if correctness is None or None in support:
        return None
    return False


# ---------------------------------------------------------------- one question


def cutoff_record(q: Question, result: Result, snapshot: Any) -> dict[str, Any] | None:
    """An agent-mode question's searches in the form ADR 0055's rule reads (`evals.rerank_eval --agent`,
    task 6b.9): each search's top-5 scores and the gold sources its target covers. None in pipeline mode
    or without a snapshot."""
    if result.mode != "agent" or snapshot is None:
        return None
    from backend.search.rerank import text_language
    from evals.rerank_eval import agent_scores

    searches = result.research.retrieval.results if result.research else ()
    text = result.understanding.question if result.understanding else q.question
    return {
        "id": q.id,
        "set": q.set,
        "split": q.split,
        "language": q.language,
        "rerank_language": text_language(text),  # the loop's question: what its searches are reranked against
        "outcome": q.outcome,
        "duplicate_of": q.duplicate_of,
        "sources": len(q.sources),
        "rerank_scores": agent_scores(q, searches, snapshot),
    }


def score(
    q: Question,
    result: Result,
    *,
    judged: Mapping[str, Any] | None,
    stored: Stored,
    snapshot: Any = None,
) -> dict[str, Any]:
    error = result.reason if result.outcome == "error" else None
    u = result.understanding
    candidates = {c.stock_code for m in u.ambiguous for c in m.companies} if u else set()
    answer = result.answer if result.outcome in (*ANSWERED, "refuse") else None
    answered = answer is not None and result.outcome in ANSWERED
    retrieval = result.retrieval
    spend = result.spend
    return {
        "id": q.id,
        "set": q.set,
        "split": q.split,
        "language": q.language,
        "type": q.type,
        "expected": q.outcome,
        "outcome": result.outcome,
        "reason": result.reason,
        "error": error,
        "outcome_ok": error is None and outcome_ok(q, result.outcome, candidates),
        "candidates": sorted(candidates),
        "refused_at": refused_at(result),
        "text": result.text,
        "claims": len(answer.claims) if answer else 0,
        "missing": list(answer.missing) if answer else [],
        "caveats": list(answer.caveats) if answer else [],
        "numbers": number_check(q, answer.text if answered and answer else ""),
        "citations": citation_check(answer, result.evidence, stored) if answered and answer else None,
        "gap": gap_check(q, answer),
        "facts": fact_check(answer if answered else None, result.evidence, result.facts),
        "judge": dict(judged) if judged is not None else None,
        "confidently_wrong": None if error else confidently_wrong(result.outcome, judged),
        "drops": drop_counts(result.drops),
        "verify_drops": verify_drops(result.drops, result.evidence),
        "cost_usd": round(spend.get("spent_usd", 0.0), 6),
        "seconds": result.seconds,
        "llm_fallbacks": sum(spend.get("fallbacks", {}).values()),
        "reranker_fallbacks": retrieval.fallbacks if retrieval else 0,
        "reranker_retries": retrieval.retries if retrieval else 0,
        "rerank_cache_hits": retrieval.cache_hits if retrieval else 0,
        "vector_fallbacks": retrieval.vector_fallbacks if retrieval else 0,
        "voyage_tokens": spend.get("voyage_tokens", 0),
        "steps": list(result.steps),
        "resolved": _resolved(result),
        "mode": result.mode,
        "agent": agent_fields(result),
        "rerank": cutoff_record(q, result, snapshot),
    }


def agent_fields(result: Result) -> dict[str, Any] | None:
    """Agent mode's counts for one question (task 6b.7); None in pipeline mode. A question that never
    reached the research step (an ask-back, a refusal by understand, an error before it) has zeros."""
    if result.mode != "agent":
        return None
    out = result.research
    if out is None:
        return {
            "loops": 0,
            "tool_calls": {},
            "tool_outcomes": {},
            "caps_hit": [],
            "best_effort": False,
            "evidence": [],
            "evidence_retries": 0,
            # a question stopped before research reported: its route from the understanding (pure code),
            # so it still counts in its route's cost and latency
            "route": route_of(result.understanding),
            "planner": None,
        }
    outcomes = Counter()
    for c in out.tool_calls.values():
        outcomes.update({k: getattr(c, k) for k in TOOL_OUTCOMES})
    return {
        "loops": out.loops,
        "tool_calls": {name: c.calls for name, c in out.tool_calls.items()},
        "tool_outcomes": {k: outcomes[k] for k in TOOL_OUTCOMES},
        "caps_hit": list(out.caps_hit),
        "best_effort": out.best_effort,
        "evidence": list(out.evidence),  # every evidence check, "verdict:reason" (task 6b.9)
        "evidence_retries": out.retries,
        "route": out.route,  # the router's (task 6b.11): the summary is also split by it
        "planner": out.planner,
    }


def route_of(u: Understanding | None) -> str | None:
    """The router's route for an understanding that proceeded; None otherwise (an ask-back, a refusal)."""
    if u is None or u.decision != "proceed":
        return None
    from backend.agent.route import route

    return route(u).kind


def _agent_summary(records: Sequence[dict]) -> dict[str, Any] | None:
    """Agent counts over a group; None when no record has them (pipeline mode, or a run saved before
    task 6b.7)."""
    agent = [a for r in records if (a := r.get("agent"))]
    if not agent:
        return None
    calls: Counter[str] = Counter()
    outcomes: Counter[str] = Counter()
    for a in agent:
        calls.update(a["tool_calls"])
        outcomes.update(a["tool_outcomes"])
    loops = [a["loops"] for a in agent]
    return {
        "questions": len(agent),
        "loops": {"mean": round(statistics.fmean(loops), 3), "max": max(loops)},
        "tool_calls": dict(calls),
        "tool_outcomes": {k: outcomes[k] for k in TOOL_OUTCOMES},
        "caps_hit_questions": sum(bool(a["caps_hit"]) for a in agent),
        "caps_hit": dict(Counter(c for a in agent for c in a["caps_hit"])),
        "best_effort_questions": sum(a["best_effort"] for a in agent),
        "evidence": dict(Counter(e for a in agent for e in a.get("evidence", []))),
        "evidence_retry_questions": sum(bool(a.get("evidence_retries")) for a in agent),
    }


def _resolved(result: Result) -> dict[str, Any] | None:
    """What the understand node resolved, so two runs' understandings can be told apart."""
    u = result.understanding
    if u is None:
        return None
    return {
        "decision": u.decision,
        "companies": [c.stock_code for c in u.companies],
        "periods": list(u.periods.periods),
        "date_range": [d.isoformat() for d in u.periods.date_range] if u.periods.date_range else None,
    }


# ---------------------------------------------------------------- summaries


def _nearest(values: Sequence[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def _spread(values: Sequence[float]) -> dict[str, Any]:
    return {
        "total": round(sum(values), 6),
        "mean": round(statistics.fmean(values), 6) if values else None,
        "p50": _nearest(values, 50),
        "p95": _nearest(values, 95),
        "max": max(values, default=None),
    }


def _facts_summary(checks: Sequence[dict]) -> dict[str, Any] | None:
    if not checks:
        return None
    return {
        "questions_read": sum(c["read"] > 0 for c in checks),
        "answers_citing": sum(c["cited"] > 0 for c in checks),
        "answers_citing_loose": sum(c["cited_loose"] > 0 for c in checks),
        "cited": sum(c["cited"] for c in checks),
        "cited_loose": sum(c["cited_loose"] for c in checks),
    }


def summarise_group(records: Sequence[dict]) -> dict[str, Any]:
    # Errors (caps, model or internal errors) stay in every rate's denominator as failures: an answerable
    # question that timed out was not answered. Latency and the judge's rates read the rest.
    scored = [r for r in records if not r["error"]]
    answerable = [r for r in records if r["expected"] in ANSWERED]
    false_refusals = [r for r in answerable if r["outcome"] == "refuse"]
    cited = [r["citations"] for r in scored if r["citations"]]
    chunk_citations = sum(c["chunk_citations"] for c in cited)
    stored = sum(c["stored"] for c in cited)
    support = [s["supported"] for r in scored if r["judge"] for s in r["judge"].get("support", [])]
    judged_answers = [r for r in scored if r["outcome"] in ANSWERED and r["judge"]]
    verdicts = [(r["judge"].get("correctness") or {}).get("verdict") for r in judged_answers]
    drops: Counter[str] = Counter()
    for r in records:
        drops.update(r["drops"])
    return {
        "n": len(records),
        "errors": len(records) - len(scored),
        "outcome": rate(r["outcome_ok"] for r in records),
        "confusion": dict(sorted(Counter(f"{r['expected']}->{r['outcome']}" for r in records).items())),
        "refusal": rate(r["outcome"] in DECLINED for r in records if r["expected"] == "refuse"),
        "false_refusal": rate(r["outcome"] == "refuse" for r in answerable),
        # refused, asked back needlessly or errored: every way an answerable question went unanswered
        "unanswered": rate(r["outcome"] not in ANSWERED for r in answerable),
        "false_refusal_at": dict(Counter(r["refused_at"] for r in false_refusals)),
        "numbers": rate(r["numbers"]["ok"] for r in answerable if r["numbers"]),
        "numbers_all": rate(r["numbers"]["all_ok"] for r in answerable if r["numbers"]),
        "citations": {
            "chunk_citations": chunk_citations,
            "stored": stored,
            "rate": round(stored / chunk_citations, 4) if chunk_citations else None,
            "dart_data": sum(c["dart_data"] for c in cited),
            "report_facts": sum(c.get("report_facts", 0) for c in cited),  # runs before 6b.10e have none
        },
        "support": rate(support),
        "support_unscored": sum(s is None for s in support),
        "correctness": dict(Counter(v for v in verdicts if v)),
        "correctness_unscored": sum(v is None for v in verdicts),
        "confidently_wrong": rate(r["confidently_wrong"] for r in scored if r["outcome"] in ANSWERED),
        # the judge calls the answer correct, yet the outcome or the number check counts it a miss: how
        # often our own checks disagree with the judge
        "marked_wrong": rate(
            not r["outcome_ok"] or not (r["numbers"] or {}).get("ok", True)
            for r in judged_answers
            if (r["judge"].get("correctness") or {}).get("verdict") == "correct"
        ),
        "gap_stated": rate(r["gap"]["stated"] for r in scored if r["gap"]),
        # an expected partial published as a whole answer, its gold gap named in a note (task 6a.18)
        "gap_in_notes": sum(
            1
            for r in scored
            if r["gap"] and r["outcome"] == "answer" and (r["gap"].get("terms_in_notes") or 0) > 0
        ),
        "facts": _facts_summary([r["facts"] for r in records if r.get("facts")]),
        "drops": dict(sorted(drops.items())),
        "cost_usd": _spread([r["cost_usd"] for r in records]),
        "seconds": _spread([r["seconds"] for r in scored]),
        "llm_fallbacks": sum(r["llm_fallbacks"] for r in records),
        "reranker_fallbacks": sum(r["reranker_fallbacks"] for r in records),
        "reranker_retries": sum(r["reranker_retries"] for r in records),
        # task 6b.5: absent from earlier runs' records, so read with a default (a rescore keeps working)
        "rerank_cache_hits": sum(r.get("rerank_cache_hits", 0) for r in records),
        "vector_fallbacks": sum(r.get("vector_fallbacks", 0) for r in records),
        "voyage_tokens": sum(r.get("voyage_tokens", 0) for r in records),
        "agent": _agent_summary(records),
        "ragas": ragas_scores.means(records),
    }


def summarise(records: Sequence[dict]) -> dict[str, dict[str, Any]]:
    groups: dict[str, list[dict]] = {"all": list(records)}
    for r in records:
        keys = [r["set"], f"{r['set']}:{r['language']}", f"type:{r['type']}", f"expected:{r['expected']}"]
        if r["split"]:
            keys.append(f"probe:{r['split']}")
        if route := (r.get("agent") or {}).get("route"):  # agent mode: cost and latency by route (6b.11)
            keys.append(f"route:{route}")
        for key in keys:
            groups.setdefault(key, []).append(r)
    return {name: summarise_group(rs) for name, rs in sorted(groups.items())}


# ---------------------------------------------------------------- the oracle-evidence run


def _locate(source: Source, chunks: Sequence[Hit]) -> list[Hit]:
    """The chunk holding the quote, or the two consecutive chunks it is split over."""
    quote = normalise(source.quote)
    texts = [(h, normalise(h.content)) for h in sorted(chunks, key=lambda h: h.chunk_index)]
    for h, text in texts:
        if quote in text:
            return [h]
    for (a, ta), (b, tb) in zip(texts, texts[1:], strict=False):
        if b.chunk_index == a.chunk_index + 1 and quote in f"{ta} {tb}":
            return [a, b]
    return []


def unlocated_sources(q: Question, chunks_by_filing: Mapping[str, Sequence[Hit]]) -> list[str]:
    """Gold sources whose quote no stored chunk (or chunk pair) holds, at any location: the oracle run
    has no evidence for them, which the split must not read as a generation failure."""
    return [
        f"{s.rcept_no}: {s.quote}"
        for s in q.sources
        if not any(_locate(loc, chunks_by_filing.get(loc.rcept_no, ())) for loc in (s, *s.also))
    ]


def gold_hits(q: Question, chunks_by_filing: Mapping[str, Sequence[Hit]]) -> list[Hit]:
    """The chunks holding each gold source (its main location, else the first alternative found)."""
    out: dict[ChunkKey, Hit] = {}
    for source in q.sources:
        for loc in (source, *source.also):
            found = _locate(loc, chunks_by_filing.get(loc.rcept_no, ()))
            if found:
                out.update(((h.rcept_no, h.chunk_index), h) for h in found)
                break
    return list(out.values())


class OracleSearch:
    """A search that returns the question's gold chunks of the search's companies (and snapshot). Period,
    basis and date filters are not applied: a gold quote often sits in a later filing's comparative
    column, and a wrong period is an understand error the split names apart (`miss_split`)."""

    def __init__(self, hits: Sequence[Hit]):
        self.hits = list(hits)

    def __call__(self, query: str, filters: SearchFilters, k: int) -> list[Hit]:
        return [
            h
            for h in self.hits
            if (not filters.corp_codes or h.corp_code in filters.corp_codes)
            and (not filters.rcept_nos or h.rcept_no in filters.rcept_nos)
        ][:k]


class OracleBrowse:
    """The browsing reads limited to the question's gold filings (ADR 0060 decision 6): other filings are
    neither listed nor opened (each read refuses them itself, not only through the tools' filing check),
    and every read is logged with what it touched. A read of a gold filing still brings that filing's
    other chunks under the section (ADR 0075's known limits)."""

    def __init__(self, real: Any, gold: set[str]):
        self.real, self.gold = real, gold

    def _log(self, call: str, rcept_no: str) -> bool:
        gold = rcept_no in self.gold
        log.info("oracle_browse", extra={"fields": {"call": call, "rcept_no": rcept_no, "gold": gold}})
        return gold

    def filings(self, conn: Any, corp_code: str, rcept_nos: Sequence[str] = ()) -> list[Any]:
        found = [f for f in self.real.filings(conn, corp_code, rcept_nos) if f.rcept_no in self.gold]
        fields = {"call": "filings", "corp_code": corp_code, "returned": [f.rcept_no for f in found]}
        log.info("oracle_browse", extra={"fields": fields})
        return found

    def filing(self, conn: Any, rcept_no: str) -> Any:
        return self.real.filing(conn, rcept_no) if self._log("filing", rcept_no) else None

    def sections(self, conn: Any, rcept_no: str) -> Any:
        return self.real.sections(conn, rcept_no) if self._log("sections", rcept_no) else []

    def read(
        self, conn: Any, rcept_no: str, path: Sequence[str], limit: int, basis: str | None = None
    ) -> Any:
        if not self._log("read", rcept_no):
            from backend.agent.sections import Read

            return Read((), 0)
        return self.real.read(conn, rcept_no, path, limit, basis)

    def table(self, conn: Any, rcept_no: str, chunk_index: int, limit: int, basis: str | None = None) -> Any:
        if not self._log("table", rcept_no):
            from backend.agent.sections import Read

            return Read((), 0)
        return self.real.table(conn, rcept_no, chunk_index, limit, basis)

    def table_pieces(self, conn: Any, keys: Sequence[tuple[str, int]]) -> Any:
        """Piece counts of tables the run already showed (gold chunks only): a hint, not a read."""
        return self.real.table_pieces(conn, keys)


class OracleReranker:
    """Scores every gold chunk 1.0, so the cutoff keeps them all."""

    id = "oracle/gold"

    def score(self, query: str, documents: Sequence[str]) -> Scored:
        return Scored([1.0] * len(documents), "oracle", 0)


_HIT_COLUMNS = (
    "c.id, 0.0::float8, c.rcept_no, c.chunk_index, c.corp_code, f.company, f.report_name, f.report_type,"
    " f.filing_date, c.fiscal_year, c.period, c.event_type, c.section_path, c.kind, c.basis, c.unit,"
    " c.page_start, c.page_end, c.table_no, c.row_no, c.header, c.content"
)


def load_filing_hits(conn: Any, rcept_nos: Iterable[str]) -> dict[str, list[Hit]]:
    """Every stored chunk of these filings, as search hits, in chunk order."""
    rows = conn.execute(
        f"select {_HIT_COLUMNS} from public.chunks c join public.filings f on f.rcept_no = c.rcept_no"
        " where c.rcept_no = any(%s) order by c.rcept_no, c.chunk_index",
        (sorted(set(rcept_nos)),),
    ).fetchall()
    out: dict[str, list[Hit]] = {}
    for row in rows:
        hit = Hit(*row)
        out.setdefault(hit.rcept_no, []).append(hit)
    return out


def _fully_right(r: dict) -> bool:
    """The outcome, every gold figure and every judged claim right."""
    numbers_ok = r["numbers"] is None or r["numbers"]["ok"]
    return bool(r["outcome_ok"]) and numbers_ok and r["confidently_wrong"] is not True


def miss_split(normal: Sequence[dict], oracle: Sequence[dict]) -> dict[str, Any]:
    """Each miss of the normal run (a wrong outcome, a gold figure missed, or a confidently-wrong answer),
    by where the oracle run puts it: search (the gold evidence fixes it); understand (the question never
    reached search, or asked back); unstable understand (the two runs resolved it differently, so they
    can't be compared); or generation or verification. Answering a question that should be refused is
    generation's or verify's to stop, whatever the oracle did."""
    by_id = {r["id"]: r for r in oracle}

    def cause(r: dict) -> str:
        o = by_id.get(r["id"])
        if o is None or o["error"]:
            return "not_in_oracle_run"
        if r["expected"] not in ANSWERED and r["outcome"] in ANSWERED:
            return "generation_or_verify"
        if "understand" in (r["refused_at"], o["refused_at"]) or r["outcome"] == "clarify":
            return "understand"
        if r.get("resolved") != o.get("resolved"):
            return "unstable_understand"
        if _fully_right(o):
            return "search"
        return "generation_or_verify"

    misses = {r["id"]: cause(r) for r in normal if not r["error"] and not _fully_right(r)}
    false_refusals = {
        r["id"]: misses[r["id"]]
        for r in normal
        if r["id"] in misses and r["expected"] in ANSWERED and r["outcome"] == "refuse"
    }
    return {"misses": misses, "false_refusals": false_refusals, "counts": dict(Counter(misses.values()))}


# ---------------------------------------------------------------- the run

Asker = Callable[[Question], Result]
Judge = Callable[[Question, Result], dict[str, Any] | None]


RAGAS_RESERVE_USD = 0.03  # the same for a question's Ragas calls (v2's took about $0.013)
JUDGE_RESERVE_USD = 0.03  # a question's judge calls, kept free under the run cap (measured ~$0.0065)


def ragas_inputs(q: Question, result: Result) -> dict[str, Any] | None:
    """What Ragas reads of an answer: the reply without its source list (v2's has none) or the lines
    code adds (notes on basis and period, dropped claims), and everything the writing step read, its
    calculations included."""
    from backend.agent.verify import source_text

    answer, evidence = result.answer, result.evidence
    if answer is None or evidence is None:
        return None
    calculations = [source_text(c.id, evidence, answer.language == "en") for c in answer.calculations if c.id]
    contexts = [*evidence.texts.values(), *calculations]
    gaps = tuple(m for m in answer.missing if not is_drop_line(m))
    reply = replace(answer, citations=(), notes=(), missing=gaps).markdown()
    return ragas_scores.inputs(q, result.outcome, reply, contexts)


def run(
    questions: Sequence[Question],
    ask: Asker,
    judge: Any,
    *,
    stored: Stored,
    max_spend: float,
    question_usd: float = QUESTION_MAX_USD,
    snapshot: Any = None,
    ragas: Any = None,  # a `ragas_scores.RagasScorer`
) -> tuple[list[dict], str | None]:
    """Answer, judge and score each question in turn; stop before one more could pass `max_spend`, and
    on a provider stop (billing, auth) in the pipeline or the judge, keeping the question in hand."""
    records: list[dict] = []
    pipeline_usd = 0.0

    def stop(reason: str) -> tuple[list[dict], str]:
        log.warning(json.dumps({"event": "answer_run_stopped", "reason": reason}, ensure_ascii=False))
        return records, reason

    for i, q in enumerate(questions, 1):
        judge_usd = judge.spent_usd if judge is not None else 0.0
        reserve = question_usd + (JUDGE_RESERVE_USD if judge is not None else 0.0)
        if ragas is not None:
            judge_usd += ragas.usd
            reserve += RAGAS_RESERVE_USD
        if pipeline_usd + judge_usd + reserve > max_spend:
            return stop(f"run spend cap ${max_spend} reached before {q.id}")
        result = ask(q)
        pipeline_usd += result.spend.get("spent_usd", 0.0)
        judged, judge_stop = None, None
        try:
            judged = judge(q, result) if judge is not None and result.outcome != "error" else None
        except LLMStop as exc:
            judge_stop = f"judge stopped: {exc}"
        rec = score(q, result, judged=judged, stored=stored, snapshot=snapshot)
        rec["ragas"] = ragas(ragas_inputs(q, result)) if ragas is not None else None
        records.append(rec)
        spent = pipeline_usd + (judge.spent_usd if judge is not None else 0.0)
        spent += ragas.usd if ragas is not None else 0.0
        log.info(
            json.dumps(
                {
                    "event": "answer_scored",
                    "i": i,
                    "n": len(questions),
                    "id": q.id,
                    "outcome": rec["outcome"],
                    "ok": rec["outcome_ok"],
                    "cost_usd": rec["cost_usd"],
                    "seconds": rec["seconds"],
                    "run_spent_usd": round(spent, 4),
                },
                ensure_ascii=False,
            )
        )
        if result.reason == PROVIDER_STOP:
            return stop(f"provider stopped the pipeline at {q.id} (billing or auth)")
        if judge_stop:
            return stop(judge_stop)
    return records, None


def judge_question(q: Question) -> str:
    """The question as the judge reads it: a follow-up's earlier turns first, so it can be understood."""
    if not q.turns:
        return q.question
    turns = "\n".join(f"{t.role}: {t.text}" for t in q.turns)
    return f"(earlier turns)\n{turns}\n(question)\n{q.question}"


class ModelJudge:
    """The AI judge (task 6a.12) on one published answer: support per claim, correctness against gold."""

    def __init__(self, providers: Mapping[str, Any], max_spend: float, as_of: str, cache: Any = None):
        from backend.llm.call import Budget

        self.providers, self.as_of, self.cache = providers, as_of, cache  # cache: `judge.JudgeCache`
        self.budget = Budget("judge", max_spend)

    @property
    def spent_usd(self) -> float:
        return self.budget.spent_usd

    def __call__(self, q: Question, result: Result) -> dict[str, Any] | None:
        from evals.judge import claims_for_judge, judge_correctness, judge_support

        if result.outcome not in ANSWERED or result.answer is None or result.evidence is None:
            return None
        kw = {"providers": self.providers, "budgets": [self.budget], "cache": self.cache}
        claims = claims_for_judge(result.answer, result.evidence)
        rejudged = []
        # an unscored item is judged once more, then left unscored (ADR 0060 decision 1)
        scores = judge_support(claims, **kw)
        if any(s.supported is None for s in scores):
            rejudged.append("support")
            scores = judge_support(claims, **kw)
        args = (judge_question(q), q.answer, result.text, self.as_of)
        verdict = judge_correctness(*args, **kw)
        if verdict is None:
            rejudged.append("correctness")
            verdict = judge_correctness(*args, **kw)
        return {
            "support": [asdict(s) for s in scores],
            "correctness": verdict.model_dump() if verdict else None,
            "rejudged": rejudged,
        }


def select(
    sets: Sequence[str],
    ids: Sequence[str] | None = None,
    limit: int | None = None,
    half: str | None = None,
    held_out_run: str | None = None,
) -> list[Question]:
    """The questions to run, in file order. The held-out set needs `held_out_run`, the build step the run
    is for, and runs alone (ADR 0020). `half` keeps one half of the probes unless it is "both" (the other
    sets are kept whole)."""
    if unknown := [s for s in sets if s not in FILES]:
        raise ValueError(f"not a set this eval runs: {unknown}")
    if ("held_out" in sets or held_out_run) and not (list(sets) == ["held_out"] and held_out_run):
        raise ValueError(
            "the held-out set runs alone: --set held_out with --held-out-run, neither without the other"
        )
    questions = [q for name in sets for q in load_testset(FILES[name]) if q.set == name]
    if half and half != "both":
        questions = [q for q in questions if q.set != "probe" or q.split == half]
    if ids:
        if unknown_ids := sorted(set(ids) - {q.id for q in questions}):
            raise ValueError(f"no such question in {list(sets)}: {unknown_ids}")
        questions = [q for q in questions if q.id in set(ids)]
    return questions[:limit] if limit is not None else questions


def _sha256(paths: Iterable[Path]) -> str:
    digest = hashlib.sha256()
    for p in paths:
        digest.update(p.read_bytes())
    return digest.hexdigest()


def testset_sha256(sets: Sequence[str]) -> str:
    """The question files' hash, whatever order the sets were named in."""
    return _sha256(FILES[s] for s in sorted(set(sets)))


def print_summary(result: Mapping[str, Any]) -> None:
    def cell(r: Mapping[str, Any]) -> str:
        return f"{r['rate']} ({r['k']}/{r['n']})" if r["n"] else "-"

    for name, s in result["summary"].items():
        if ":" in name and not name.startswith("probe:"):
            continue
        print(
            f"{name:<14} n={s['n']:<3} err={s['errors']} outcome {cell(s['outcome'])}"
            f" | A3 refuse {cell(s['refusal'])} | A4 false refusal {cell(s['false_refusal'])}"
            f" | A5 numbers {cell(s['numbers'])} | A1 {s['citations']['rate']} | A2 {cell(s['support'])}"
            f" | wrong {cell(s['confidently_wrong'])} | correct but marked wrong {cell(s['marked_wrong'])}"
            f" | ${s['cost_usd']['p50']}/{s['cost_usd']['p95']}"
            f" | {s['seconds']['p50']}/{s['seconds']['p95']} s"
        )
    for r in result["questions"]:
        if not r["outcome_ok"]:
            print(f"  {r['id']}: expected {r['expected']}, got {r['outcome']} {r['reason'] or ''}".rstrip())


def run_main(
    args: argparse.Namespace,
    connect: Callable[[], Any],
    deps_for: Callable[..., Any],
    open_pool: Callable[[], Any] | None = None,
) -> int:
    from backend.agent.graph import MODE_CAPS, answer_question
    from backend.agent.retrieve import settings as search_settings
    from backend.llm.record import run_record
    from evals.snapshot import SNAPSHOT_PATH, load_snapshot

    if args.agent and args.facts:  # the research step reads no notes facts: the flag would do nothing
        print("--facts is pipeline mode only (ADR 0037 stage A); nothing was run", file=sys.stderr)
        return 2
    questions = select(args.set, args.ids, args.limit, args.half, args.held_out_run)
    snapshot = load_snapshot()
    mode = "agent" if args.agent else "pipeline"
    record = run_record(run_max_usd=args.max_spend) | {"mode": mode}  # before the run
    with connect() as conn, contextlib.ExitStack() as stack:
        # agent mode's parallel loops each borrow a connection from a pool (ADR 0061 decision 3)
        built = (
            deps_for(conn, stack.enter_context((open_pool or _open_pool)())) if args.agent else deps_for(conn)
        )
        if args.agent and built.research is None:
            print("agent mode needs the research loop (task 6b.8); nothing was run", file=sys.stderr)
            return 2
        deps = replace(built, base=SearchFilters(rcept_nos=snapshot.rcept_nos))
        if args.agent:
            deps = replace(deps, table_render=args.table_render)
        if args.facts:
            from backend.agent.facts import get_facts

            deps = replace(deps, get_facts=get_facts)
        ragas = ragas_scores.RagasScorer() if args.ragas else None
        if ragas is not None:
            record["models"] = record["models"] | {"ragas": ragas_scores.SETTINGS}
        judge = (
            None
            if args.no_judge or args.ragas
            else args.judge_factory(args.max_spend, snapshot.as_of.isoformat())
        )
        gold = {loc.rcept_no for q in questions for s in q.sources for loc in (s, *s.also)}
        filings = load_filing_hits(conn, gold) if args.oracle else {}
        unlocated = {q.id: u for q in questions if args.oracle and (u := unlocated_sources(q, filings))}

        def ask(q: Question) -> Result:
            turns = tuple(Turn(t.role, t.text) for t in q.turns)
            d = deps
            if args.oracle:
                golds = {loc.rcept_no for s in q.sources for loc in (s, *s.also)}
                d = replace(
                    deps,
                    search=OracleSearch(gold_hits(q, filings)),
                    reranker=OracleReranker(),
                    browse=OracleBrowse(deps.browse, golds),
                )
            return answer_question(q.question, turns, deps=d, mode=mode)

        records, stopped = run(
            questions,
            ask,
            judge,
            stored=stored_chunks(conn, snapshot.rcept_nos),
            max_spend=args.max_spend,
            question_usd=MODE_CAPS[mode][0],  # a question's own cap, kept free under the run's
            snapshot=snapshot,
            ragas=ragas,
        )
    result = {
        "kind": "answer",
        "mode": mode,
        "created": datetime.now().isoformat(timespec="seconds"),
        "sets": args.set,
        "held_out_run": args.held_out_run,
        "half": args.half,
        "ids": args.ids,
        "limit": args.limit,
        "oracle": args.oracle,
        "facts": _facts_record(args.facts),
        "table_render": args.table_render if args.agent else None,
        "judged": judge is not None,
        "testset": {"sha256": testset_sha256(args.set)},
        "snapshot": {"sha256": _sha256([SNAPSHOT_PATH])},
        "context_figures": {"sha256": _sha256([CONTEXT_FIGURES])},
        "record": record,
        "search": search_settings(mode)
        | ({"oracle": True, "unlocated_gold_sources": unlocated} if args.oracle else {}),
        "spend": {
            "pipeline_usd": round(sum(r["cost_usd"] for r in records), 6),
            "judge": judge.budget.summary() if judge is not None else None,
            "judge_cache": _cache_counts(judge),
            "ragas_usd": ragas.usd if ragas is not None else 0.0,
        },
        "stopped": stopped,
        "complete": stopped is None and len(records) == len(questions),
        "summary": summarise(records),
        "questions": records,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%dT%H%M%S")
    tag = (
        ("_agent" if args.agent else "")
        + ("_oracle" if args.oracle else "")
        + ("_facts" if args.facts else "")
    )
    name = f"{stamp}_answer{tag}_{'-'.join(args.set)}{f'-{args.half}' if args.half else ''}.json"
    path = args.out / name
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    print_summary(result)
    print(f"saved {path}" + (f" (stopped: {stopped})" if stopped else ""))
    return 0 if result["complete"] else 1


def _cache_counts(judge: Any) -> dict[str, int] | None:
    cache = getattr(judge, "cache", None)
    return {"hits": cache.hits, "misses": cache.misses} if cache is not None else None


def _facts_record(on: bool) -> dict[str, Any]:
    """Whether notes facts were read, and the code that read them (frozen before scoring, task 6a.2b)."""
    from backend.agent import facts

    return {"on": on, "module_sha256": _sha256([Path(facts.__file__)]) if on else None}


def split_main(normal_path: Path, oracle_path: Path) -> int:
    normal, oracle = (json.loads(p.read_text(encoding="utf-8")) for p in (normal_path, oracle_path))
    if normal.get("oracle") or not oracle.get("oracle"):
        print("split needs a normal run first and an --oracle run second", file=sys.stderr)
        return 1
    for what in ("testset", "snapshot"):
        if normal[what]["sha256"] != oracle[what]["sha256"]:
            print(f"warning: the runs used different {what}s", file=sys.stderr)
    if (a := normal.get("mode", "pipeline")) != (b := oracle.get("mode", "pipeline")):
        print(f"warning: the runs used different modes ({a}, {b})", file=sys.stderr)
    if unlocated := oracle["search"].get("unlocated_gold_sources"):
        print(f"oracle had no chunk for some gold sources (read those misses with care): {sorted(unlocated)}")
    out = miss_split(normal["questions"], oracle["questions"])
    print(f"misses by cause: {out['counts']}")
    for qid, cause in out["misses"].items():
        flag = " (false refusal)" if qid in out["false_refusals"] else ""
        print(f"  {qid}: {cause}{flag}")
    return 0


def rescore(run: dict[str, Any], name: str) -> dict[str, Any]:
    """A saved run's A5 and expected refusals under today's rules: the asked figures (task 6a.20), each gold
    figure the answer was recorded missing read again in its published claims (task L.6b), and a partial
    taken where a refusal is expected (`DECLINED`, task L.17). A recorded match stays one, so this suits a
    matcher that got looser, not one that got stricter; every other outcome stays as saved."""
    questions = {q.id: q for path in FILES.values() for q in load_testset(path)}
    lean = run.get("mode") == "lean"
    records = []
    for r in run["questions"]:
        if r["expected"] == "refuse":
            r = r | {"outcome_ok": r["outcome"] in DECLINED}
        if r.get("numbers"):
            q = questions[r["id"]]
            text = (r.get("text") or "") if r["outcome"] in ANSWERED and not r["error"] else ""
            if (
                not lean
            ):  # the claims come first in `Answer.markdown`; its notes and sources were never scored
                text = text.split("\n\n", 1)[0]
            missed = set(r["numbers"]["unmatched"])
            unmatched = [
                f.label
                for f in q.figures
                if f.label in missed and not figure_matched(f, text, english=q.language == "en")
            ]
            r = r | {"numbers": numbers_record(q, unmatched)}
        records.append(r)
    if lean:
        from evals.lean import summarise as summary_of  # evals.lean imports this module
    else:
        summary_of = summarise
    return run | {
        "rescored": {"from": name, "context_figures": {"sha256": _sha256([CONTEXT_FIGURES])}},
        "summary": summary_of(records),
        "questions": records,
    }


def rescore_main(path: Path, target: Path | None = None) -> int:
    target = target or path.with_name(f"{path.stem}_rescored.json")
    if target.exists():  # it may hold scores added since (`evals.ragas_rescore`)
        print(f"{target} exists; name a new file to write to", file=sys.stderr)
        return 1
    out = rescore(json.loads(path.read_text(encoding="utf-8")), path.name)
    target.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    checks = [r["numbers"] for r in out["questions"] if r.get("numbers")]
    asked, every = (rate([c[key] for c in checks]) for key in ("ok", "all_ok"))
    print(
        f"{target.name}: outcome {sum(r['outcome_ok'] for r in out['questions'])}/{len(out['questions'])},"
        f" A5 asked {asked['rate']} ({asked['k']}/{asked['n']}),"
        f" all figures {every['rate']} ({every['k']}/{every['n']})"
    )
    return 0


def _real_judge(max_spend: float, as_of: str) -> ModelJudge:
    from backend.llm.call import providers_from_env, require_keys
    from backend.llm.settings import ROLES
    from evals.judge import JudgeCache

    require_keys([ROLES["judge"]])
    return ModelJudge(providers_from_env(), max_spend, as_of, cache=JudgeCache())


def _connect() -> Any:  # the local stack
    from backend.ingest import store

    return store.connect()


def _real_deps(conn: Any, pool: Any = None) -> Any:
    # pipeline mode: one question after another, so the run's own connection serves the graph too;
    # agent mode: its parallel loops borrow from `pool` (task 6b.7)
    from backend.agent.__main__ import real_deps
    from backend.ingest.store import OneConnection

    return real_deps(pool if pool is not None else OneConnection(conn))


def _open_pool() -> Any:  # the local stack
    from backend.ingest import store

    return store.open_pool()


def main(
    argv: Sequence[str] | None = None,
    *,
    connect: Callable[[], Any] = _connect,
    deps_for: Callable[..., Any] = _real_deps,
    judge_factory: Callable[[float, str], Any] = _real_judge,
    open_pool: Callable[[], Any] = _open_pool,
) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["rescore"]:
        if len(argv) not in (2, 3):
            print("usage: python -m evals.answer rescore <run>.json [<new file>.json]", file=sys.stderr)
            return 2
        return rescore_main(*map(Path, argv[1:]))
    if argv[:1] == ["split"]:
        if len(argv) != 3:
            print("usage: python -m evals.answer split <run>.json <oracle run>.json", file=sys.stderr)
            return 2
        return split_main(Path(argv[1]), Path(argv[2]))
    parser = argparse.ArgumentParser(prog="python -m evals.answer", description=__doc__.splitlines()[0])
    parser.add_argument("--set", nargs="+", default=["development", "probe"])
    parser.add_argument("--held-out-run", choices=HELD_OUT_RUNS, help="--set held_out: the step it is for")
    parser.add_argument("--ids", nargs="+")
    parser.add_argument(
        "--half",
        choices=["tuning", "judging", "both"],
        help="which half of the probe set (default tuning: the judging half is read only at checkpoints)",
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument("--oracle", action="store_true", help="answer from the gold sources' chunks")
    parser.add_argument("--no-judge", action="store_true")
    parser.add_argument("--ragas", action="store_true", help="score with Ragas, as v2 is, not our judge")
    parser.add_argument("--facts", action="store_true", help="read XBRL notes facts (task 6a.15)")
    parser.add_argument("--agent", action="store_true", help="agent mode: the research loop (task 6b.7)")
    parser.add_argument(
        "--table-render", choices=["off", "plain", "labelled"], default=TABLE_RENDER, help="agent mode only"
    )
    parser.add_argument("--max-spend", type=float, default=RUN_MAX_USD)
    parser.add_argument("--out", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)
    if "probe" in args.set and args.half is None:  # ADR 0060 decision 11: never the judging half by default
        args.half = "tuning"
    args.judge_factory = judge_factory
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr, format="%(levelname)s %(name)s %(message)s")
    log.setLevel(logging.INFO)
    from dotenv import load_dotenv

    load_dotenv(EVALS.parent / ".env")
    return run_main(args, connect, deps_for, open_pool)


if __name__ == "__main__":
    sys.exit(main())
