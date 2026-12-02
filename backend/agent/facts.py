"""`get_facts`: XBRL notes facts found by their labels, each cited (task 6a.15, ADR 0037 stage A).

**Not used by the pipeline:** stage B wasn't taken (task 6a.21, ADR 0037 Outcome); the module stays to
reproduce stage A with `evals.answer --facts`.

    from backend.agent.facts import get_facts
    out = get_facts(conn, corp_code, "2025FY", ["유형자산 감가상각비"], "연결")
    for f in out.facts:                  # at most k, best first
        f.label, f.members               # the concept's Korean label, its breakdown labels (북미 ...)
        f.value, f.unit, f.kind          # -59236293000 원 ytd; ratios in %, shares in 주
        f.citation.source_id             # its note table cell, `rcept_no#chunk:rNcM`, or `rcept_no#xbrlN`
    out.missing                          # why nothing came back: no_filing | no_xbrl | no_notes | ...

A prototype, with no table and no migration (ADR 0037 decision 1): it reads the filing's cached XBRL
ZIP (`data/raw/xbrl/<rcept_no>.zip`, never downloaded here) and its stored note table chunks, and keeps
the parse in memory for the run. The step 6a pipeline calls it beside search for a figure question;
6b's research loop can call it as a tool.

**Which facts:** numeric facts whose concept sits in a notes section of the presentation linkbase
(DART role codes D8…, DX8… for banks, U8… for company sections; a concept in both a statement and
the notes counts), in 원, shares, 원 per share or a ratio (a PURE fact whose label names a ratio, 율 or
률 but not 환율, stored as a fraction of at most 1: PURE also tags counts, tonnes and rates of exchange,
and some filers store the percent itself; other currencies are left out, their tables state units
loosely), not zero (a zero can't be cited by its value), at the asked basis (a fact with no
basis breakdown counts for either), and for the filing's own current period: a balance at its end, or
a flow ending there (the year to date from 1 January, or the three months alone).

**Finding** (decision 8): each fact's search text is its concept label plus its breakdown labels,
` [구성요소]` stripped; each query ranks the facts by BM25 over character bigrams (Korean labels have
no spaces to split on), and the rankings merge by reciprocal rank (k = 60), as search's queries do. A
fact no query shares a bigram with is not returned. The caller leaves company names out of the queries
(breakdown labels name companies). Facts showing the same amount for the same kind are kept once (the
best ranked, unless a twin among the top 50 is cited through a cell and it isn't): XBRL often tags one
number under two concepts.

**Citing** (decisions 4, 6, 7). A fact is cited through the note table cell that prints it, read with
the figure map's own table reader (`parse_table`), so a `rcept_no#chunk:rNcM` id names the same cell
as a statement figure's (ADR 0049: the first table's body rows, sub-label rows not counted):
- the chunk is a note table of the same filing and basis;
- the cell shows the value at the table's own unit (half up or truncated; sign ignored, since XBRL
  stores decreases as positive numbers), a ratio as its fraction or its percent; a table that states
  no unit is tried at every unit, and its match needs label agreement; shares and per-share amounts
  never match in a table scaled to 천원 or more;
- the cell's row and column, else the caption, don't name the prior period (전기, 전기말 ...), and a
  column headed by a 기수 or a date other than the first period column's is the prior period's: facts
  are the current period's;
- the labels agree: the fact's labels' bigrams found in the cell's row words, column labels and the
  caption (concept share plus the breakdown labels' mean share). One cell printed as 1,000 or more in a
  table with a stated unit needs 0.25 (stricter than ADR 0037 decision 4, which asked none: the doubt
  review found round numbers cited across unrelated tables); any other lone cell needs 0.5 (the chance
  control); several cells: the best needs 0.5 and must beat the rest.
No such cell → the notes section for the basis and the filing, marked as DART's structured data
(`rcept_no#xbrlN`, N the fact's place in the instance; the eval counts these apart). The value shown
is the table's when a cell is cited (its sign and its rounding), else the fact's.

Format, checked 2026-11-26 against the specs (`research/spikes/xbrl_match.py`): XBRL 2.1 §4.6.5
`decimals`, §4.7.2 periods (`instant`, or `startDate` + `endDate`), §5.2.2 labels on `concept-label`
arcs with the standard role http://www.xbrl.org/2003/role/label; XBRL Dimensions 1.0 §3.1.4.5,
`xbrldi:explicitMember` (dimension QName in @dimension, member QName as content).
"""

from __future__ import annotations

import math
import re
import zipfile
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from lxml import etree

from backend.agent.figure_map import SCALES, UNIT_IN_TEXT, parse_table
from backend.ingest.dart_client import REPO_ROOT

CACHE = REPO_ROOT / "data" / "raw" / "xbrl"
TOP_K = 5
RRF_K = 60
SMALL = 1000  # a printed value under this needs label agreement (ADR 0037's chance control)
AGREE = 0.5  # label agreement that settles a citation (the spike's clear-winner rule)
FLOOR = 0.25  # even a lone large match needs this much (doubt review: round numbers collide)
POOL = 50  # ranked facts read for the k kept (a twin that maps to a cell beats one cited loosely)
MAX_QUERIES = 6
MAX_QUERY_CHARS = 300

UNITS = {"KRW": "원", "SHARES": "주", "KRWEPS": "원/주", "PURE": "%"}
PERIOD = re.compile(r"^((?:19|20)\d{2})(Q1|H1|Q3|FY|Q2|Q4|H2)$")
PERIOD_END = {"Q1": (3, 31), "H1": (6, 30), "Q3": (9, 30), "FY": (12, 31)}  # reports of their own
BASES = ("연결", "별도")
DEFAULT_NOTES = {"연결": "3. 연결재무제표 주석", "별도": "5. 재무제표 주석"}  # 사업보고서 numbering
TOP = "III. 재무에 관한 사항"

PARSER = etree.XMLParser(huge_tree=True, resolve_entities=False, no_network=True)
XBRLI = "{http://www.xbrl.org/2003/instance}"
XBRLDI = "{http://xbrl.org/2006/xbrldi}"
LINK = "{http://www.xbrl.org/2003/linkbase}"
XLINK = "{http://www.w3.org/1999/xlink}"
STANDARD_LABEL = "http://www.xbrl.org/2003/role/label"
BASIS_AXIS = "ifrs-full:ConsolidatedAndSeparateFinancialStatementsAxis"
BASIS_MEMBERS = {"ifrs-full:ConsolidatedMember": "연결", "ifrs-full:SeparateMember": "별도"}
NOTES_ROLE = re.compile(r"role-[A-Z]*8")
COMPONENT = re.compile(r"\s*\[구성요소\]")
DATED = re.compile(r"제\s*\d+\s*기|(?:19|20)\d{2}\s*[.\-/년]")
PERIOD_WORD = re.compile(
    r"(?<![가-힣])(당기|당기말|당분기|당분기말|당반기|당반기말|전기|전기말|전분기|전분기말|전반기|전반기말|전년동기)(?![가-힣])"
)

Kind = Literal["balance", "ytd", "three_month"]
Reason = Literal["no_match", "labels_disagree", "small_value_unconfirmed", "no_clear_winner"]
MissingReason = Literal["not_reported", "no_filing", "no_xbrl", "no_notes", "no_match"]


# ---------------------------------------------------------------- the XBRL ZIP


@dataclass(frozen=True)
class XbrlFact:
    index: int  # its place among the instance's numeric facts: the loose citation's id
    concept: str  # QName, e.g. ifrs-full:RawMaterials
    label: str  # Korean standard label, ` [구성요소]` stripped
    members: tuple[str, ...]  # breakdown members' labels (the basis axis left out)
    value: Decimal
    unit: str  # KRW | SHARES | KRWEPS | PURE
    start: date | None  # None for an instant
    end: date
    basis: str | None  # 연결 | 별도 | None (no basis breakdown)


@dataclass(frozen=True)
class FilingFacts:
    facts: tuple[XbrlFact, ...]  # notes facts only
    has_notes: bool


def _member(z: zipfile.ZipFile, suffix: str) -> bytes | None:
    name = next((n for n in z.namelist() if n.endswith(suffix)), None)
    return z.read(name) if name else None


def _labels(xml: bytes) -> dict[str, str]:
    """Concept id (`prefix_Local`) → its Korean standard label (XBRL 2.1 §5.2.2)."""
    root = etree.fromstring(xml, PARSER)
    labels: dict[str, str] = {}
    for link in root.iter(f"{LINK}labelLink"):
        locs = {
            loc.get(f"{XLINK}label"): loc.get(f"{XLINK}href", "").split("#")[-1]
            for loc in link.iter(f"{LINK}loc")
        }
        texts: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for lab in link.iter(f"{LINK}label"):
            texts[lab.get(f"{XLINK}label")].append(
                (lab.get(f"{XLINK}role") or STANDARD_LABEL, (lab.text or "").strip())
            )
        for arc in link.iter(f"{LINK}labelArc"):
            concept = locs.get(arc.get(f"{XLINK}from"))
            for role, text in texts.get(arc.get(f"{XLINK}to"), []):
                if concept and text and (role == STANDARD_LABEL or concept not in labels):
                    labels[concept] = text
    return labels


def _notes_concepts(xml: bytes) -> set[str]:
    root = etree.fromstring(xml, PARSER)
    out: set[str] = set()
    for link in root.iter(f"{LINK}presentationLink"):
        if NOTES_ROLE.search(link.get(f"{XLINK}role") or ""):
            out |= {loc.get(f"{XLINK}href", "").split("#")[-1] for loc in link.iter(f"{LINK}loc")}
    return out


def _is_fraction_ratio(label: str, value: Decimal) -> bool:
    """A PURE fact read as a ratio: its label names one (율, 률, not 환율) and it is stored as a fraction.
    PURE also tags counts, tonnes and rates of exchange, and some filers store a percent itself (이자율
    7.7, 지분율 27.49): those are left out, since a percent stored as a fraction can't be told apart."""
    named = ("율" in label or "률" in label) and "환율" not in label
    return named and abs(value) <= 1


def _label(qname: str, labels: dict[str, str]) -> str:
    text = labels.get(qname.replace(":", "_")) or qname.split(":")[-1]
    return COMPONENT.sub("", text).strip()


@lru_cache(maxsize=32)
def parse_filing(path: str) -> FilingFacts:
    """A filing's notes facts (numeric, non-zero, in a unit tables print plainly). Cached by path."""
    with zipfile.ZipFile(path) as z:
        instance, lab, pre = (_member(z, s) for s in (".xbrl", "_lab-ko.xml", "_pre.xml"))
    if instance is None or lab is None or pre is None:
        raise ValueError(f"{path}: not a DART XBRL ZIP (instance, Korean labels and presentation needed)")
    labels, notes = _labels(lab), _notes_concepts(pre)
    root = etree.fromstring(instance, PARSER)
    contexts: dict[str, tuple[date | None, date, dict[str, str]]] = {}
    for ctx in root.iter(f"{XBRLI}context"):
        period = ctx.find(f"{XBRLI}period")
        if period is None:
            continue
        instant = period.findtext(f"{XBRLI}instant")
        if instant:
            start, end = None, date.fromisoformat(instant.strip())
        else:
            start = date.fromisoformat((period.findtext(f"{XBRLI}startDate") or "").strip())
            end = date.fromisoformat((period.findtext(f"{XBRLI}endDate") or "").strip())
        dims = {m.get("dimension", ""): (m.text or "").strip() for m in ctx.iter(f"{XBRLDI}explicitMember")}
        contexts[ctx.get("id", "")] = (start, end, dims)
    facts: list[XbrlFact] = []
    index = -1
    for el in root:
        unit, ref = el.get("unitRef"), el.get("contextRef")
        if not unit or ref not in contexts or not (el.text or "").strip():
            continue
        try:
            value = Decimal(el.text.strip())
        except InvalidOperation:
            continue
        index += 1
        concept = f"{el.prefix or ''}:{etree.QName(el).localname}"
        if unit not in UNITS or value == 0 or concept.replace(":", "_") not in notes:
            continue
        label = _label(concept, labels)
        if unit == "PURE" and not _is_fraction_ratio(label, value):
            continue
        start, end, dims = contexts[ref]
        members = tuple(_label(m, labels) for d, m in dims.items() if d != BASIS_AXIS)
        basis = BASIS_MEMBERS.get(dims.get(BASIS_AXIS, ""))
        facts.append(XbrlFact(index, concept, label, members, value, unit, start, end, basis))
    return FilingFacts(tuple(facts), bool(notes))


def search_text(label: str, members: Sequence[str]) -> str:
    """What a fact is found by: its concept label and breakdown labels, ` [구성요소]` stripped."""
    return " ".join(COMPONENT.sub("", t).strip() for t in (label, *members) if t)


# ---------------------------------------------------------------- note table chunks


@dataclass(frozen=True)
class NoteChunk:
    chunk_index: int
    section_path: tuple[str, ...]
    unit: str | None
    basis: str
    content: str


@dataclass(frozen=True)
class _Cell:
    chunk: NoteChunk
    row_index: int  # as the figure map counts it (ADR 0049): the first table's body rows, from 0
    column_index: int  # the column after the label column, from 0
    row_label: str  # the row's words, each once
    column_label: str  # its header labels
    number: Decimal  # as printed, signed
    period_tag: int | None  # 0 when the column or caption names the current period, 1 the prior one


def _tag(text: str) -> int | None:
    words = {m.group(1)[0] for m in PERIOD_WORD.finditer(text)}
    return {frozenset("당"): 0, frozenset("전"): 1}.get(frozenset(words))


def _caption(content: str) -> str:
    lines = []
    for line in content.splitlines():
        if line.startswith("|"):
            break
        lines.append(line)
    return "\n".join(lines)


def _cells(chunk: NoteChunk) -> tuple[str, list[_Cell]]:
    """The chunk's caption and every numeric body cell of its first table, through the figure map's
    own reader, so a cell id names the same cell whichever module made it."""
    table = parse_table(chunk.content)
    caption = _caption(chunk.content)
    caption_tag = _tag(caption)
    current = set(table.current)
    cells = []
    for r, row in enumerate(table.rows):
        row_tag = _tag(row.words or row.label)
        for i, n in enumerate(row.values):
            if n is None:
                continue
            col = table.columns[i] if i < len(table.columns) else None
            column = f"{col.period} {col.sub}".strip() if col else ""
            tag = _tag(column)
            if tag is None and col and DATED.search(col.period):  # 제 57 기 | 제 56 기, or dates
                tag = 0 if i in current else 1
            if row_tag == 1:  # a row of the prior period (전기초, 전기말) in a table of periods by row
                tag = 1
            cells.append(
                _Cell(chunk, r, i, row.words or row.label, column, n, caption_tag if tag is None else tag)
            )
    return caption, cells


def _table_unit(chunk: NoteChunk) -> str | None:
    """The table's money unit: the chunk's own, else its caption's `단위`; None when neither says."""
    for u in (chunk.unit or "").split(","):
        if u.strip() in SCALES:
            return u.strip()
    m = UNIT_IN_TEXT.search(chunk.content)
    return m.group(1) if m else None


def notes_section(chunks: Sequence[NoteChunk], basis: str) -> tuple[str, ...]:
    """The notes section for a basis, as the filing names it, else the standard numbering."""
    for c in chunks:
        if c.basis == basis and len(c.section_path) >= 2 and "주석" in c.section_path[1]:
            return tuple(c.section_path[:2])
    return (TOP, DEFAULT_NOTES[basis])


# ---------------------------------------------------------------- citing a fact


@dataclass(frozen=True)
class FactCitation:
    rcept_no: str
    section_path: tuple[str, ...]
    fact_index: int
    chunk_index: int | None = None  # None: cited loosely, by the notes section and the filing
    row_index: int | None = None
    column_index: int | None = None
    row_label: str | None = None
    column_label: str | None = None
    shown_value: Decimal | None = None  # as the cell prints it, signed
    table_unit: str | None = None
    reason: Reason | None = None  # why it fell back

    @property
    def mapped(self) -> bool:
        return self.chunk_index is not None

    @property
    def source_id(self) -> str:
        """The cell, `rcept_no#chunk:rNcM` (as statement figures', ADR 0049), or `rcept_no#xbrlN`."""
        if self.mapped:
            return f"{self.rcept_no}#{self.chunk_index}:r{self.row_index}c{self.column_index}"
        return f"{self.rcept_no}#xbrl{self.fact_index}"


def _shows(fact: XbrlFact, number: Decimal, unit: str | None) -> str | None:
    """The unit at which the cell prints the fact's value (sign ignored), or None. Money at the table's
    unit; at every unit when the table states none (the caller then needs labels to agree). Shares and
    per-share amounts never in a table scaled to 천원 or more."""
    n = abs(number)
    if n == 0:
        return None
    if fact.unit == "KRW":
        if n != n.to_integral_value():
            return None
        for u in (unit,) if unit else tuple(SCALES):
            v = abs(fact.value) / SCALES[u]
            if any(n == v.quantize(Decimal(1), rounding=r) for r in (ROUND_HALF_UP, ROUND_DOWN)):
                return u
        return None
    if fact.unit == "PURE":  # a fraction (0.2318) or a percent (23.18), at the cell's own places
        return "%" if _ratio_scale(fact, n) is not None else None
    if unit and SCALES[unit] > 1:
        return None
    return UNITS[fact.unit] if n == abs(fact.value) else None


def _ratio_scale(fact: XbrlFact, n: Decimal) -> int | None:
    """1 when the cell prints the ratio as a fraction, 100 as a percent, None when it shows neither."""
    places = Decimal(1).scaleb(int(n.as_tuple().exponent))
    for m in (1, 100):
        if abs(n) == (abs(fact.value) * m).quantize(places, rounding=ROUND_HALF_UP):
            return m
    return None


def _bigrams(text: str) -> set[str]:
    s = re.sub(r"\s+", "", text.lower())
    return {s[i : i + 2] for i in range(len(s) - 1)}


def _agreement(fact: XbrlFact, cell: _Cell, caption: str) -> float:
    """The concept label's bigram share found in the cell's row label, column labels and the caption,
    plus the breakdown labels' mean share (ADR 0037's label check)."""
    text = _bigrams(f"{cell.row_label} {cell.column_label} {caption}")
    concept = _bigrams(fact.label)
    score = len(concept & text) / len(concept) if concept else 0.0
    members = [g for g in (_bigrams(m) for m in fact.members) if g]
    return score + (sum(len(g & text) / len(g) for g in members) / len(members) if members else 0.0)


Tables = Sequence[tuple[str, list[_Cell]]]


def cite(fact: XbrlFact, rcept_no: str, tables: Tables, basis: str) -> FactCitation:
    """The note table cell that shows the fact (a current fact: a cell of the prior period never), else
    the notes section for its basis."""
    loose = notes_section([cells[0].chunk for _, cells in tables if cells], basis)

    def fallback(reason: Reason) -> FactCitation:
        return FactCitation(rcept_no, loose, fact.index, reason=reason)

    found: list[tuple[_Cell, str, str, bool]] = []  # cell, caption, unit matched, unit stated
    for caption, cells in tables:
        if not cells or cells[0].chunk.basis != basis:
            continue
        unit = _table_unit(cells[0].chunk)
        for c in cells:
            if c.period_tag != 1 and (shown := _shows(fact, c.number, unit)):
                found.append((c, caption, shown, unit is not None or fact.unit != "KRW"))
    if not found:
        return fallback("no_match")
    scored = sorted(((_agreement(fact, c, cap), i) for i, (c, cap, _, _) in enumerate(found)), reverse=True)
    best, i = scored[0]
    cell, _, shown, stated = found[i]
    if len(found) == 1:
        large = stated and abs(cell.number) >= SMALL  # a small or unit-less match could be chance
        if best < (FLOOR if large else AGREE):
            return fallback("labels_disagree" if large else "small_value_unconfirmed")
    elif best < AGREE or scored[1][0] >= best:
        return fallback("no_clear_winner")
    c = cell.chunk
    return FactCitation(
        rcept_no,
        tuple(c.section_path),
        fact.index,
        chunk_index=c.chunk_index,
        row_index=cell.row_index,
        column_index=cell.column_index,
        row_label=cell.row_label,
        column_label=cell.column_label,
        shown_value=cell.number,
        table_unit=shown,
    )


# ---------------------------------------------------------------- finding facts


def _bigram_list(text: str) -> list[str]:
    s = re.sub(r"\s+", "", text.lower())
    return [s[i : i + 2] for i in range(len(s) - 1)]


def _bm25(docs: Sequence[str], query: str, k1: float = 1.2, b: float = 0.75) -> list[float]:
    toks = [Counter(_bigram_list(d)) for d in docs]
    avg = sum(sum(t.values()) for t in toks) / max(len(toks), 1) or 1.0
    df = Counter(g for t in toks for g in t)
    n = len(docs)
    q = set(_bigram_list(query))
    scores = []
    for t in toks:
        length = sum(t.values())
        s = 0.0
        for g in q & t.keys():
            idf = math.log(1 + (n - df[g] + 0.5) / (df[g] + 0.5))
            s += idf * t[g] * (k1 + 1) / (t[g] + k1 * (1 - b + b * length / avg))
        scores.append(s)
    return scores


def rank(texts: Sequence[str], queries: Sequence[str]) -> list[int]:
    """Indexes of the texts any query touches, best first: each query's BM25 ranking merged by RRF."""
    fused: dict[int, float] = defaultdict(float)
    for q in queries:
        scores = _bm25(texts, q)
        order = sorted((i for i, s in enumerate(scores) if s > 0), key=lambda i: -scores[i])
        for r, i in enumerate(order, 1):
            fused[i] += 1 / (RRF_K + r)
    return sorted(fused, key=lambda i: (-fused[i], i))


def _kind(fact: XbrlFact) -> Kind | None:
    if fact.start is None:
        return "balance"
    if fact.start == date(fact.end.year, 1, 1):
        return "ytd"
    months = round(((fact.end - fact.start).days + 1) / 30.44)
    return "three_month" if months == 3 else None


# ---------------------------------------------------------------- get_facts


@dataclass(frozen=True)
class Filing:
    rcept_no: str
    report_name: str | None = None


@dataclass(frozen=True)
class NoteFact:
    corp_code: str
    period: str  # as asked, e.g. "2025FY"
    rcept_no: str
    report_name: str | None
    label: str
    members: tuple[str, ...]
    basis: str
    kind: Kind
    value: Decimal  # in `unit`: 원 (money), 주, 원/주, or % (a ratio)
    unit: str
    citation: FactCitation
    concept: str

    @property
    def source_id(self) -> str:
        return self.citation.source_id


@dataclass(frozen=True)
class FactsMissing:
    corp_code: str
    period: str
    reason: MissingReason
    detail: str


@dataclass(frozen=True)
class FactsResult:
    facts: tuple[NoteFact, ...]
    missing: tuple[FactsMissing, ...]


FILING_SQL = """
select rcept_no, report_name from public.filings
where corp_code = %s and fiscal_year = %s and period = %s
  and (cardinality(%s::text[]) = 0 or rcept_no = any(%s::text[]))
"""
NOTE_CHUNKS_SQL = """
select chunk_index, section_path, unit, basis, content from public.chunks
where rcept_no = %s and kind = 'table' and section_path[2] like '%%주석%%'
order by chunk_index
"""
FilingFinder = Callable[[Any, str, int, str, Sequence[str]], Filing | None]
ChunkLoader = Callable[[Any, str], list[NoteChunk]]


def find_filing(conn: Any, corp_code: str, year: int, period: str, rcept_nos: Sequence[str]) -> Filing | None:
    row = conn.execute(FILING_SQL, (corp_code, year, period, list(rcept_nos), list(rcept_nos))).fetchone()
    return Filing(row[0], row[1]) if row else None


def load_note_chunks(conn: Any, rcept_no: str) -> list[NoteChunk]:
    rows = conn.execute(NOTE_CHUNKS_SQL, (rcept_no,)).fetchall()
    return [NoteChunk(i, tuple(p), u, b, c) for i, p, u, b, c in rows]


def _value(fact: XbrlFact, citation: FactCitation) -> Decimal:
    """What the answer shows (decision 7): the cell's number at its unit when one is cited, else the
    fact's; money in 원, a ratio in %."""
    if citation.mapped and citation.shown_value is not None:
        n = citation.shown_value
        if fact.unit == "KRW":
            return n * SCALES[citation.table_unit or "원"]
        if fact.unit == "PURE":
            return n * 100 if _ratio_scale(fact, n) == 1 else n
        return n
    return fact.value * 100 if fact.unit == "PURE" else fact.value


def get_facts(
    conn: Any,
    corp_code: str,
    period: str,
    queries: Sequence[str],
    basis: str | None,
    *,
    k: int = TOP_K,
    rcept_nos: Sequence[str] = (),
    cache: Path = CACHE,
    find_filing: FilingFinder = find_filing,
    load_chunks: ChunkLoader = load_note_chunks,
) -> FactsResult:
    """The notes facts of one company's report for `period` that the queries' words find, best first,
    each cited. `basis` None reads 연결 facts (the default basis, SPEC §10.3). `rcept_nos` limits the
    filings (the eval's corpus snapshot)."""
    queries = [q.strip()[:MAX_QUERY_CHARS] for q in queries if q.strip()][:MAX_QUERIES]
    if not queries:
        raise ValueError("get_facts needs a query")
    if basis is not None and basis not in BASES:
        raise ValueError(f"basis must be one of {BASES}: {basis!r}")
    m = PERIOD.match(period)
    if not m:
        raise ValueError(f"not a period label (e.g. 2025FY, 2026Q3): {period!r}")
    basis = basis or "연결"

    def missing(reason: MissingReason, detail: str) -> FactsResult:
        return FactsResult((), (FactsMissing(corp_code, period, reason, detail),))

    year, part = int(m.group(1)), m.group(2)
    if part not in PERIOD_END:
        return missing("not_reported", f"{period} has no report of its own")
    filing = find_filing(conn, corp_code, year, part, rcept_nos)
    if filing is None:
        return missing("no_filing", f"no {period} report stored")
    path = cache / f"{filing.rcept_no}.zip"
    if not path.is_file():
        return missing("no_xbrl", f"no XBRL cached for {filing.rcept_no}")
    parsed = parse_filing(str(path))
    if not parsed.has_notes:
        return missing("no_notes", "the XBRL holds the statements only")
    current = date(year, *PERIOD_END[part])  # only the current period: no cell of the prior one cites
    candidates = [
        f for f in parsed.facts if f.end == current and f.basis in (basis, None) and _kind(f) is not None
    ]
    order = rank([search_text(f.label, f.members) for f in candidates], queries)[:POOL]
    tables = [t for t in (_cells(c) for c in load_chunks(conn, filing.rcept_no)) if t[1]]
    # facts showing one amount for one kind are kept once, in rank order; a twin cited through a cell
    # stands in for one cited loosely (XBRL often tags one number under two concepts)
    groups: dict[tuple[Decimal, str, str], tuple[XbrlFact, FactCitation]] = {}
    for i in order:
        f = candidates[i]
        key = (abs(f.value), f.unit, str(_kind(f)))
        held = groups.get(key)
        if held is not None and held[1].mapped:
            continue
        citation = cite(f, filing.rcept_no, tables, basis)
        if held is None or citation.mapped:
            groups[key] = (f, citation)
    out = [
        NoteFact(
            corp_code,
            period,
            filing.rcept_no,
            filing.report_name,
            f.label,
            f.members,
            basis,
            kind,
            _value(f, citation),
            UNITS[f.unit],
            citation,
            f.concept,
        )
        for f, citation in list(groups.values())[:k]
        if (kind := _kind(f)) is not None
    ]
    if not out:
        return missing("no_match", "no notes fact matches the question's words")
    return FactsResult(tuple(out), ())
