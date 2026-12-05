"""Generate node (task 6a.8, SPEC §10.3 step 5): one model call drafts claims, code makes the answer.

    from backend.agent.generate import gather, generate
    evidence = gather(retrieval, financials, names, english=False)
    answer = generate(understanding, evidence, providers=..., budgets=[...])
    answer.outcome          # "answer" | "partial" | "refuse" (provisional; verify decides, ADR 0051)
    answer.markdown()       # claims with [n] marks, notes (caveats), what's missing, the numbered sources

The model drafts; code decides (ADR 0042):
- **Evidence** is numbered by source id: each passage the search node kept, each `get_financials`
  figure (its table cell or its DART-data line, ADR 0049). A derived figure (Q4, Q2, H2) is worked out
  through `calculate` and cited as that calculation, with its inputs.
- **Claims** cite ids only. Near-miss formats are repaired to a known id first (`citations`); a claim
  with no known id left is dropped. Both counts are kept on the answer and logged.
- **Numbers the evidence doesn't print** come from `calculate`: the draft names each calculation and
  its figure ids, and the claim holds `[[name]]` where code writes the result with its unit. A claim
  whose calculation is refused, unknown or left half-written is dropped, with the reason.
- **Code tidies the text** (checkpoint 6a-D): an amount copied in raw 원, 천원 or 백만원 (raw KRW in
  English) is rewritten in the answer's units; a comparison named twice ("2024년보다 전년 대비") is said
  once; a change is shown by its direction (ADR 0053); a claim's citation marks are in number order.
- **Missing** is stated: what code knows (skipped searches, figures not found, uncovered companies and
  periods) and what the model says the evidence doesn't answer of what the question asked; a missing
  line makes the answer partial. **Notes** are caveats the question didn't ask about ("the stake is as
  of the filing date"): shown after the answer, never counted as missing (task 6a.18).

Untrusted text: the question, passages and figures go into the changing part of the prompt as data
(`as_data`). Claim, "missing" and note text is published as markdown, so a claim with a link, an image, HTML,
a URL or a citation mark of its own is dropped (`MARKUP`); it is never run, queried or used as a
filter. Ids and calculation inputs are checked against what code put in the evidence.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from backend.agent.calculate import Calculation, CalculationError, Ledger, Op
from backend.agent.calculate import figure as calc_figure
from backend.agent.citations import Registry, Source, render_citations
from backend.agent.facts import FactsResult, NoteFact
from backend.agent.financials import ACCOUNTS, Figure, FinancialsResult
from backend.agent.retrieve import Retrieval
from backend.agent.understand import Understanding
from backend.llm.call import Budget, CallResult, Provider, StrictOutput, call
from backend.llm.prompts import as_data, load_prompt
from backend.llm.settings import ROLES

if TYPE_CHECKING:
    from backend.agent.report_facts import ReportFact

log = logging.getLogger("generate")

PROMPT = Path(__file__).parent / "prompts" / "generate.md"
MAX_CLAIMS = 12
MAX_CALCULATIONS = 8
MAX_CLAIM_CHARS = 600
MAX_MISSING = 5
MAX_MISSING_CHARS = 300
MAX_NOTES = 3  # the model's caveats (task 6a.18), each capped like a missing line
MAX_PASSAGE_CHARS = 1500  # of each passage's text shown to the model (header kept whole)
CALC_NAME = re.compile(r"[a-z][a-z0-9_]{0,15}")
PLACEHOLDER = re.compile(r"\[\[([a-z][a-z0-9_]{0,15})\]\]")
# Markup the model may not type: a link, an image, HTML, a bare URL, a citation mark of its own. Its
# text is published as markdown (`Answer.markdown`); a passage carrying instructions must not get a
# live link, a tracking image or a fake [n] into the answer.
MARKUP = re.compile(r"\]\s*[(\[]|!\[|<\s*[a-zA-Z/!]|https?://|www\.|\[\s*\d+\s*\]", re.IGNORECASE)
LEFTOVER = re.compile(r"\[\[|\]\]|[{}]")  # left after filling: a placeholder the model mangled
# Amounts the model copied as a passage writes them (raw 원, 천원, 백만원, raw KRW), rewritten in the
# answer's units by `show_amount` (below 1억 원 it writes the same digits); never a per-share 원/주
_RAW_NUM = r"-?(?:\d{1,3}(?:,\d{3})+|\d+)"
_RAW_WON = re.compile(rf"(?<![\d.,])(?P<num>{_RAW_NUM})\s?(?P<scale>백만|천)?\s?원(?!\s?/\s?주)")
_RAW_KRW = re.compile(
    rf"KRW\s?(?P<num>{_RAW_NUM})(?!\d|[.,]\d|\s?(?:trillion|billion|million|per share))", re.IGNORECASE
)
WON_SCALE = {"백만": 10**6, "천": 10**3}
# "2024년보다 전년 대비": the compared period named twice, said once
_COMPARED_TWICE = re.compile(r"(보다)\s*(?:전년\s?동기|전년|전분기|직전\s?분기|전기)\s?대비\s?")
# which way a change went, in words: Korean says it after the amount ("42조원 감소"), English mostly
# before ("fell by"); verify reads the same words (ADR 0053). A comparison word counts too, for a gap
# between companies ("삼성전자보다 30% 적습니다", "30% less than"): 많/적/높/낮 only as a word of their
# own and a predicate, so 적자, 누적은 and 실적은 are not one.
_PREDICATE = r"(?=[습았었은다고아어])"
DIRECTION = re.compile(
    rf"(?P<up>증가|상승|늘|올랐|오른|올라|개선|성장|(?<![가-힣])많{_PREDICATE}|(?<![가-힣])높{_PREDICATE}"
    r"|\b(?:increase[sd]?|rose|rise[sn]?|grew|grows?|up|higher|gain(?:ed|s)?|more|greater|larger|bigger)\b)"
    rf"|(?P<down>감소|하락|줄|떨어|악화|(?<![가-힣])적{_PREDICATE}|(?<![가-힣])낮{_PREDICATE}"
    r"|\b(?:decrease[sd]?|decline[sd]?|fell|falls?|fallen|down|drop(?:ped|s)?|lower|less|fewer|smaller)\b)",
    re.IGNORECASE,
)
_RIGHT_AFTER = re.compile(r"\s*(?:[(（][^)）]*[)）]\s*)?")  # a bracket may sit between amount and verb
KIND_WORDS = {"three_month": "3개월", "six_month": "6개월", "ytd": "누적", "balance": "기말 잔액"}

Outcome = Literal["answer", "partial", "refuse"]
REFUSE = {
    "ko": "문서에서 충분한 근거를 찾지 못했습니다.",
    "en": "I couldn't find enough support in the filings to answer this.",
}


class CalcRequest(StrictOutput):
    name: str
    op: Op
    inputs: list[str]
    years: int | None


class DraftClaim(StrictOutput):
    text: str
    sources: list[str]


class Draft(StrictOutput):
    """What the generate model fills (field meanings: `prompts/generate.md`)."""

    claims: list[DraftClaim]
    calculations: list[CalcRequest]
    missing: list[str]  # parts of the question the evidence doesn't answer: makes a partial
    notes: list[str]  # caveats for the reader the question didn't ask about: never the outcome


@dataclass(frozen=True)
class Claim:
    text: str  # with every calculation written in
    source_ids: tuple[str, ...]  # known ids, a calculation's own id included


@dataclass(frozen=True)
class Drop:
    """A claim or calculation the code dropped, and why."""

    what: str  # the claim text, the calculation name, or the id
    reason: str  # generate: empty | unknown_id | no_citation | calculation | bad_name | markup
    detail: str = ""
    stage: str = "generate"  # cutoff | evidence | generate | verify (ADR 0051; evidence: task 6b.9)
    target: str = "claim"  # claim | calculation | citation | passage | note: what was dropped
    source_ids: tuple[str, ...] = ()  # verify: the ids the dropped claim cited, or the dropped citation


@dataclass(frozen=True)
class Evidence:
    registry: Registry
    ledger: Ledger
    figures: tuple[str, ...]  # one line per figure, as the model reads it
    passages: tuple[str, ...]  # one block per passage
    gaps: tuple[str, ...]  # what code already knows is missing
    texts: Mapping[str, str] = field(default_factory=dict)  # id → what the model read for it
    # a gap from a figure `get_financials` couldn't read → (company, period, the account's words): left out
    # of the answer when a kept claim states that account for that period from that company's sources
    soft_gaps: Mapping[str, tuple[str, str, tuple[str, ...]]] = field(default_factory=dict)

    @property
    def empty(self) -> bool:
        return not (self.figures or self.passages)


@dataclass(frozen=True)
class Answer:
    outcome: Outcome
    claims: tuple[Claim, ...]
    text: str  # the claims with their citation numbers
    citations: tuple[str, ...]  # one rendered line per number
    numbers: Mapping[str, int]
    missing: tuple[str, ...]
    notes: tuple[str, ...]  # code's notes (resolved periods, basis)
    drops: tuple[Drop, ...] = ()
    repaired: int = 0  # citations repaired to a known id
    unknown_ids: tuple[str, ...] = ()  # citations that matched nothing
    calculations: tuple[Calculation, ...] = ()
    call: CallResult[Draft] | None = field(default=None, compare=False)
    verify_call: CallResult | None = field(default=None, compare=False)  # set by verify (ADR 0051)
    language: str = "ko"
    caveats: tuple[str, ...] = ()  # the model's notes (task 6a.18): shown, never the outcome

    def markdown(self) -> str:
        english = self.language == "en"
        parts = [self.text or REFUSE[self.language]]
        if self.notes:
            parts.append("\n".join(f"- {n}" for n in self.notes))
        if self.caveats:  # labelled, so a caveat doesn't read as a part not found
            head = "Note:" if english else "참고:"
            parts.append(head + "\n" + "\n".join(f"- {n}" for n in self.caveats))
        if self.missing:
            head = "Not found in the filings:" if english else "공시에서 찾지 못한 부분:"
            parts.append(head + "\n" + "\n".join(f"- {m}" for m in self.missing))
        if self.citations:
            parts.append(("Sources:" if english else "출처:") + "\n" + "\n".join(self.citations))
        return "\n\n".join(parts)


# ---------------------------------------------------------------- amounts for display


def _decimal_text(v: Decimal, places: int) -> str:
    q = v.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    text = f"{q:,}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def show_amount(value: Decimal | int, unit: str, *, english: bool = False) -> str:
    """An amount as an answer writes it, half up: 원 in 조원 or 억원 above them, else as is."""
    v = Decimal(value)
    if unit in ("%", "%p"):
        return f"{_decimal_text(v, 2)}{unit}"
    if unit == "원":
        big = abs(v)
        if english:
            for size, word in ((10**12, "trillion"), (10**9, "billion"), (10**6, "million")):
                if big >= size:
                    return f"KRW {_decimal_text(v / size, 2)} {word}"
            return f"KRW {_decimal_text(v, 0)}"
        if big >= 10**12:
            return f"{_decimal_text(v / 10**12, 2)}조원"
        if big >= 10**8:  # two places under 10억, so rounding stays within verify's 0.5 %
            return f"{_decimal_text(v / 10**8, 2 if big < 10**9 else 1)}억원"
        return f"{_decimal_text(v, 0)}원"
    if unit == "원/주":
        return f"KRW {_decimal_text(v, 0)} per share" if english else f"{_decimal_text(v, 0)}원/주"
    if unit == "주":
        return f"{_decimal_text(v, 0)} shares" if english else f"{_decimal_text(v, 0)}주"
    if unit == "명":
        return f"{_decimal_text(v, 0)} people" if english else f"{_decimal_text(v, 0)}명"
    raise ValueError(f"no display rule for unit {unit!r}")


# ---------------------------------------------------------------- evidence


def _figure_source(f: Figure, company: str) -> Source:
    c = f.citation
    assert c is not None, "a figure a report prints is always cited"
    if c.mapped:
        return Source(
            f.source_id or "",
            "cell",
            c.rcept_no,
            company,
            None,
            c.section_path,
            detail=f"{c.row_label} / {c.column_label}",
            period=f.period,
        )
    return Source(f.source_id or "", "dart_data", c.rcept_no, company, None, c.section_path, period=f.period)


def _add_figure(f: Figure, company: str, registry: Registry, ledger: Ledger) -> str:
    source = _figure_source(f, company)
    registry.add(source)
    unit = "원/주" if f.per_share else "원"
    label = f"{company} {f.period} {f.account_name}"
    ledger.add(calc_figure(source.id, f.value, unit, label, f.period, kind=f.kind, basis=f.basis))
    return source.id


def _calc_source(calc: Calculation, ledger: Ledger, english: bool) -> Source:
    """A calculation as a citation: its formula and result, and each cited figure's amount beside it."""
    assert calc.id is not None
    detail = f"{calc.expression} = {show_amount(calc.value, calc.unit, english=english)}"
    values = tuple(
        show_amount(ledger.get(i).value, ledger.get(i).unit, english=english) for i in calc.source_ids
    )
    return Source(
        calc.id,
        "calculation",
        None,
        None,
        None,
        (),
        detail=detail,
        inputs=calc.source_ids,
        input_values=values,
    )


def _fact_source(f: NoteFact, company: str) -> Source:
    c = f.citation
    if c.mapped:
        detail = " / ".join(p for p in (c.row_label, c.column_label) if p)
        return Source(
            c.source_id,
            "cell",
            f.rcept_no,
            company,
            f.report_name,
            c.section_path,
            detail=detail,
            period=f.period,
        )
    return Source(
        c.source_id, "dart_data", f.rcept_no, company, f.report_name, c.section_path, period=f.period
    )


def _add_fact(f: NoteFact, company: str, registry: Registry, ledger: Ledger, english: bool) -> str:
    """A notes fact (task 6a.15) as a figure line: `id | company | period | label · breakdown (basis,
    주석) | kind | amount`, in the ledger like any figure."""
    source = _fact_source(f, company)
    if source.id in registry:
        return ""
    registry.add(source)
    label = " · ".join([f.label, *f.members])
    ledger.add(
        calc_figure(
            source.id, f.value, f.unit, f"{company} {f.period} {label}", f.period, kind=f.kind, basis=f.basis
        )
    )
    return (
        f"{source.id} | {company} | {f.period} | {label} ({f.basis}, 주석) | "
        f"{KIND_WORDS[f.kind]} | {show_amount(f.value, f.unit, english=english)}"
    )


def gather(
    retrieval: Retrieval | None,
    financials: FinancialsResult | None,
    names: Mapping[str, str],
    *,
    english: bool = False,
    gaps: Sequence[str] = (),
    facts: FactsResult | None = None,
    labels: Sequence[str] = (),
    report_facts: Sequence[ReportFact] = (),
) -> Evidence:
    """Number every passage and figure by its source id; work out derived figures through `calculate`.
    `names` maps corp codes to company names; `facts` are notes facts (`get_facts`), after the
    statement figures. `labels` (agent mode's complex route, task 6b.11) name each search result's
    sub-question, aligned with `retrieval.results`: its passages are read under that label (a passage two
    sub-questions found keeps the first). `report_facts` (agent mode's `get_report_facts`, task 6b.10e)
    follow as figure lines, cited as DART data; those with a unit enter the ledger."""
    from backend.agent import report_facts as rfacts  # it imports this module: here, not at the top

    registry, ledger = Registry(), Ledger()
    figure_lines: list[str] = []
    texts: dict[str, str] = {}
    known_gaps = list(gaps)
    for f in financials.figures if financials else ():
        company = names.get(f.corp_code, f.corp_code)
        if f.citation is not None:
            figure_id = _add_figure(f, company, registry, ledger)
        else:  # derived: Q4 = FY − Q3, or Q2 / H2 as a difference of year-to-date figures
            end, prev = (_add_figure(i, company, registry, ledger) for i in f.inputs)
            calc = ledger.derive(f.period, end, prev)
            assert calc.value == f.value, "calculate and get_financials agree on a derived figure"
            registry.add(_calc_source(calc, ledger, english))
            figure_id = calc.id or ""
        unit = "원/주" if f.per_share else "원"
        figure_lines.append(
            f"{figure_id} | {company} | {f.period} | {f.account_name} ({f.basis}) | "
            f"{KIND_WORDS[f.kind]} | {show_amount(f.value, unit, english=english)}"
        )
        texts[figure_id] = figure_lines[-1]
    for nf in facts.facts if facts else ():
        if line := _add_fact(nf, names.get(nf.corp_code, nf.corp_code), registry, ledger, english):
            figure_lines.append(line)
            texts[line.split(" | ", 1)[0]] = line
    latest = rfacts.latest_filings(report_facts)
    for rf in report_facts:
        if rf.source_id in registry:
            continue
        company = names.get(rf.corp_code, rf.corp_code)
        registry.add(rfacts.source(rf, company))
        if (op := rfacts.operand(rf, company)) is not None:
            ledger.add(op)
        figure_lines.append(rfacts.line(rf, company, latest=rf.rcept_no in latest, english=english))
        texts[rf.source_id] = figure_lines[-1]
    soft_gaps: dict[str, tuple[str, str, tuple[str, ...]]] = {}
    for m in financials.missing if financials else ():
        account = ACCOUNTS[m.account].label if m.account in ACCOUNTS else m.account
        company = names.get(m.corp_code, m.corp_code)
        line = f"{company} {m.period} {account}: {m.detail}"
        known_gaps.append(line)
        # a bank's missing revenue line is a fact about banks: a claim stating "매출액" never covers it
        if m.reason != "bank_account" and m.account in ACCOUNTS:
            a = ACCOUNTS[m.account]
            # short row names ("매출", "수익") sit inside other accounts' names: the label, longer words
            words = (a.label, *(w for w in (*a.names, *a.aliases) if len(w) >= 3))
            soft_gaps[line] = (company, m.period, tuple(dict.fromkeys(words)))

    passage_blocks: list[str] = []
    results = retrieval.results if retrieval else ()
    for n, result in enumerate(results):
        heading = f"Sub-question: {labels[n]}\n" if n < len(labels) else ""
        for p in result.passages:
            if p.source_id in registry:
                continue
            hit = p.hit
            registry.add(
                Source(
                    p.source_id,
                    "passage",
                    hit.rcept_no,
                    hit.company,
                    hit.report_name,
                    tuple(hit.section_path),
                    period=f"{hit.fiscal_year}{hit.period}" if hit.fiscal_year and hit.period else None,
                )
            )
            basis = f" (basis: {hit.basis})" if hit.basis in ("연결", "별도") else ""  # stored at ingest
            block = f"[{p.source_id}] {hit.header}{basis}\n{hit.content[:MAX_PASSAGE_CHARS]}"
            passage_blocks.append(f"{heading}{block}")
            texts[p.source_id] = block  # what verify and the judge read: the filing's, never the label
    for t in retrieval.skipped if retrieval else ():
        known_gaps.append(
            f"{'Not searched (search cap)' if english else '검색 상한으로 찾지 않음'}: {t.label()}"
        )
    return Evidence(
        registry,
        ledger,
        tuple(figure_lines),
        tuple(passage_blocks),
        tuple(dict.fromkeys(known_gaps)),
        texts,
        soft_gaps,
    )


def user_message(question: str, evidence: Evidence, *, english: bool) -> str:
    parts = [
        as_data("question", question),
        as_data("figures", "\n".join(evidence.figures) or "(none)"),
        as_data("passages", "\n\n---\n\n".join(evidence.passages) or "(none)"),
        as_data("gaps", "\n".join(evidence.gaps) or "(none)"),
        f"Answer language: {'English' if english else 'Korean'}.",
    ]
    return "\n".join(parts)


# ---------------------------------------------------------------- the node


def generate(
    u: Understanding,
    evidence: Evidence,
    *,
    providers: Mapping[str, Provider],
    budgets: Sequence[Budget],
    notes: Sequence[str] = (),
) -> Answer:
    """One generate call over the evidence, then `assemble`. With no evidence, a refusal and no call.
    Model errors (`LLMError`) propagate to the graph."""
    language = u.form.language if u.form else "ko"
    english = language == "en"
    if evidence.empty:
        return assemble(
            Draft(claims=[], calculations=[], missing=[], notes=[]), evidence, language=language, notes=notes
        )
    result = call(
        ROLES["generate"],
        prompt=load_prompt(PROMPT),
        user=user_message(u.question, evidence, english=english),
        schema=Draft,
        providers=providers,
        budgets=budgets,
    )
    return replace(assemble(result.output, evidence, language=language, notes=notes), call=result)


def _run_calculations(
    requests: Sequence[CalcRequest], evidence: Evidence, english: bool
) -> tuple[dict[str, Calculation | str], list[Drop]]:
    """Each named calculation through the ledger, in order; a refusal keeps its reason under the name."""
    done: dict[str, Calculation | str] = {}
    drops: list[Drop] = []
    for req in requests[:MAX_CALCULATIONS]:
        if not CALC_NAME.fullmatch(req.name) or req.name in done:
            drops.append(
                Drop(req.name, "bad_name", "names are c1, c2, … each used once", target="calculation")
            )
            continue
        ids: list[str] = []
        problem = ""
        for raw in req.inputs:
            earlier = done.get(raw)
            if isinstance(earlier, Calculation) and earlier.id:
                ids.append(earlier.id)
                continue
            found = evidence.registry.resolve(raw).ids
            if len(found) != 1 or found[0] not in evidence.ledger:
                problem = f"input {raw!r} is not one figure id"
                break
            ids.append(found[0])
        try:
            if problem:
                raise CalculationError(problem)
            calc = evidence.ledger.calculate(req.op, ids, years=req.years)
        except CalculationError as exc:
            done[req.name] = str(exc)
            drops.append(Drop(req.name, "calculation", str(exc), target="calculation"))
            continue
        evidence.registry.add(_calc_source(calc, evidence.ledger, english))
        done[req.name] = calc
    return done, drops


def assemble(draft: Draft, evidence: Evidence, *, language: str, notes: Sequence[str] = ()) -> Answer:
    """The draft → kept claims with known ids and written-in calculations, rendered citations, what's
    missing and the provisional outcome. Pure code."""
    english = language == "en"
    calcs, drops = _run_calculations(draft.calculations, evidence, english)
    claims: list[Claim] = []
    repaired, unknown = 0, []
    for c in draft.claims[:MAX_CLAIMS]:
        text = " ".join(c.text.split())[:MAX_CLAIM_CHARS]  # one line: no headings or lists of its own
        if not text:
            drops.append(Drop("", "empty"))
            continue
        used = list(dict.fromkeys(PLACEHOLDER.findall(text)))
        refused = [n for n in used if not isinstance(calcs.get(n), Calculation)]
        if refused:
            detail = "; ".join(f"{n}: {calcs.get(n) or 'no such calculation'}" for n in refused)
            drops.append(Drop(text, "calculation", detail))
            continue
        text = _COMPARED_TWICE.sub(r"\1 ", _house_amounts(text, english))
        filled = PLACEHOLDER.sub(lambda m: _shown(calcs[m.group(1)], english, m), text)
        if LEFTOVER.search(filled):
            drops.append(Drop(text, "calculation", "a placeholder is not [[c1]]-shaped"))
            continue
        if MARKUP.search(filled):
            drops.append(Drop(text, "markup", "links, images, HTML and citation marks are code's to write"))
            continue
        resolved = evidence.registry.resolve_all(c.sources)
        repaired += resolved.repaired
        unknown += resolved.dropped
        calc_ids = tuple(calc.id for n in used if isinstance(calc := calcs[n], Calculation) and calc.id)
        ids = tuple(dict.fromkeys((*resolved.ids, *calc_ids)))
        if not ids:
            reason = "unknown_id" if resolved.dropped else "no_citation"
            drops.append(Drop(text, reason, ", ".join(resolved.dropped)))
            continue
        claims.append(Claim(filled, ids))

    text, numbers, lines = render(claims, evidence.registry, english=english)
    said = _lines(draft.missing, MAX_MISSING)
    gaps = [g for g in evidence.gaps if not gap_covered(evidence.soft_gaps.get(g), claims, evidence.registry)]
    missing = tuple(dict.fromkeys((*gaps, *said)))
    # a caveat is shown, never counted as missing (task 6a.18); one that repeats a missing line goes
    said_missing = {_key(m) for m in missing}
    caveats = [n for n in _lines(draft.notes) if _key(n) not in said_missing]
    drops += [Drop(n, "note_cap", f"more than {MAX_NOTES} notes", target="note") for n in caveats[MAX_NOTES:]]
    drops += [
        Drop(n[:200], "markup", "links, images, HTML and citation marks are code's to write", target="note")
        for n in draft.notes
        if MARKUP.search(n)
    ]
    caveats = caveats[:MAX_NOTES]
    lost = [d for d in drops if d.target != "note"]
    outcome: Outcome = "refuse" if not claims else ("partial" if missing or lost else "answer")
    answer = Answer(
        outcome=outcome,
        claims=tuple(claims),
        text=text,
        citations=tuple(lines),
        numbers=numbers,
        missing=missing,
        notes=tuple(notes),
        caveats=tuple(caveats),
        drops=tuple(drops),
        repaired=repaired,
        unknown_ids=tuple(unknown),
        calculations=tuple(c for c in calcs.values() if isinstance(c, Calculation)),
        language=language,
    )
    log.info(
        "answer_assembled",
        extra={
            "fields": {
                "outcome": outcome,
                "claims": len(claims),
                "dropped": [{"reason": d.reason, "detail": d.detail[:200]} for d in drops],
                "citations_repaired": repaired,
                "citations_unknown": len(unknown),
            }
        },
    )
    return answer


def _period_words(period: str) -> list[re.Pattern[str]]:
    """How a claim writes a period: 2025Q3 → "2025년 3분기" or "Q3 2025"; 2025FY → "2025년" not followed
    by a quarter or half (a claim about 2025년 3분기 doesn't state the year), or "FY2025"."""
    year, part = period[:4], period[4:]
    if part == "FY":
        return [
            re.compile(rf"{year}\s*년(?!\s*(?:[1-4]\s*분기|상반기|하반기|반기))"),
            re.compile(rf"FY\s*{year}"),
        ]
    ko = {"Q1": "1분기", "Q2": "2분기", "Q3": "3분기", "Q4": "4분기", "H1": "(?:상반기|반기)", "H2": "하반기"}
    words = [re.compile(rf"{year}\s*년\s*{ko[part]}")] if part in ko else []
    return [*words, re.compile(rf"{part}\s*{year}", re.IGNORECASE)]


def source_companies(source_id: str, registry: Registry) -> set[str]:
    """The companies a cited source is about; a calculation's are its inputs'."""
    found: set[str] = set()
    stack, seen = [source_id], set()
    while stack:
        i = stack.pop()
        if i in seen or i not in registry:
            continue
        seen.add(i)
        found |= {registry[i].company} - {None, ""}
        stack += registry[i].inputs
    return found


def gap_covered(
    gap: tuple[str, str, tuple[str, ...]] | None, claims: Sequence[Claim], registry: Registry
) -> bool:
    """Whether a claim states what a `get_financials` gap says is missing, from another source (a
    passage, a prior year's column): it names the account and the period, and cites a source of that
    company. Verify asks again of the claims it keeps."""
    if gap is None:
        return False
    company, period, words = gap
    patterns = _period_words(period)
    lowered = [w.lower() for w in words]
    for c in claims:
        text = c.text.lower()
        if not any(w in text for w in lowered) or not any(p.search(c.text) for p in patterns):
            continue
        if any(company in source_companies(i, registry) for i in c.source_ids):
            return True
    return False


def _lines(said: Sequence[str], cap: int | None = None) -> list[str]:
    """The model's missing or note lines: on one line, capped in length, none with markup or empty, at
    most `cap` of those left (a line break could fake a heading in the published markdown)."""
    kept = [" ".join(m.split())[:MAX_MISSING_CHARS] for m in said if m.strip() and not MARKUP.search(m)]
    return list(dict.fromkeys(kept))[:cap]


def _key(line: str) -> str:
    """A line compared without its end punctuation, spacing or case."""
    return " ".join(line.split()).rstrip(" .。").lower()


def render(
    claims: Sequence[Claim], registry: Registry, *, english: bool
) -> tuple[str, dict[str, int], list[str]]:
    """The claims with their citation numbers, the numbers by id, and one source line per number."""
    numbers, lines = render_citations(registry, [i for c in claims for i in c.source_ids], english=english)
    text = " ".join(
        c.text + "".join(f"[{n}]" for n in sorted({numbers[i] for i in c.source_ids})) for c in claims
    )
    return text, numbers, lines


def _shown(calc: Calculation | str, english: bool, at: re.Match[str]) -> str:
    """A calculation's result for its placeholder. A change between periods is shown by its direction,
    whichever way round its inputs were taken: next to a direction word, its size alone ("42조원 감소",
    "fell by KRW 42 trillion"; verify checks the word, ADR 0053); with none, signed by which way it
    went (2024 − 2025 for a fall reads −, not +). A level is shown as it is."""
    assert isinstance(calc, Calculation)
    value = calc.value
    if calc.trend is not None:
        size = abs(value)
        value = size if _direction_word(at) else size * calc.trend if calc.trend else size
    return show_amount(value, calc.unit, english=english)


def _direction_word(at: re.Match[str]) -> bool:
    text = at.string
    after = DIRECTION.match(text, _RIGHT_AFTER.match(text, at.end()).end())
    before = text[max(0, at.start() - 14) : at.start()]
    words = list(DIRECTION.finditer(before))
    return bool(after or (words and before[words[-1].end() :].strip().lower() in ("", "by")))


def _house_amounts(text: str, english: bool) -> str:
    """Raw 원, 천원 and 백만원 amounts (and raw KRW in English) rewritten in the answer's units."""

    def won(m: re.Match[str]) -> str:
        value = Decimal(m["num"].replace(",", "")) * WON_SCALE.get(m["scale"] or "", 1)
        return show_amount(value, "원", english=english)

    def krw(m: re.Match[str]) -> str:
        return show_amount(Decimal(m["num"].replace(",", "")), "원", english=True)

    return _RAW_KRW.sub(krw, _RAW_WON.sub(won, text))
