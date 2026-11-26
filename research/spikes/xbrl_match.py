"""Spike (task 4.3a): do the XBRL notes facts match the filing's own note tables?

Not part of the app. Reads the cached XBRL ZIPs (data/raw/xbrl/, from xbrl_coverage.py; nothing is
downloaded) and the stored note-table chunks of the same filings (local stack up):

    uv run python -m research.spikes.xbrl_match

For 6 filings it measures:
- citation: each numeric fact is looked up in the note-table chunks of the same filing and basis
  (연결 / 별도) that show its value at the table's unit; the share that land in exactly one chunk;
- coverage: the share of numeric note-table cells that some fact explains;
- finding: whether a plain search over the facts' Korean labels (concept + breakdown members) ranks
  the right fact first for the 4 notes-number sources of the test set (num-007, cmp-005, un-006 x2);
- label quality of company-specific ids, 3-month vs. year-to-date facts in quarterly reports, and
  facts' `decimals` vs. the matched table's unit.
Results go to xbrl_match_results.json beside this file.

Format, checked 2026-11-26 against the specs:
- XBRL 2.1 (https://www.xbrl.org/Specification/XBRL-2.1/REC-2003-12-31/XBRL-2.1-REC-2003-12-31+corrected-errata-2013-02-20.html):
  §4.6.5 `decimals` is an integer or INF (-6 = accurate to millions); §4.7.2 a period is `instant` or
  `startDate`+`endDate`; §5.2.2 labels hang off concept locators via `concept-label` arcs, standard
  role http://www.xbrl.org/2003/role/label.
- XBRL Dimensions 1.0 §3.1.4.5 (https://www.xbrl.org/specification/dimensions/rec-2012-01-25/dimensions-rec-2006-09-18+corrected-errata-2012-01-25-clean.html):
  `xbrldi:explicitMember` carries the dimension QName in @dimension and the member QName as content.
"""

from __future__ import annotations

import json
import math
import random
import re
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from lxml import etree

from backend.ingest import store
from backend.ingest.dart_client import REPO_ROOT

CACHE = REPO_ROOT / "data" / "raw" / "xbrl"
RESULTS = Path(__file__).with_name("xbrl_match_results.json")
PARSER = etree.XMLParser(huge_tree=True, resolve_entities=False, no_network=True)

FILINGS = {
    "20260310002820": "삼성전자 2025 사업",
    "20261116001482": "삼성전자 2026 3분기",
    "20260619000667": "KB금융 2025 사업",
    "20261116000298": "클래시스 2026 3분기",
    "20260317000785": "현대위아 2025 사업",
    "20260313001195": "LG화학 2025 사업",
    # added after the doubt review, outside the task's six: an older year, a 반기, more companies
    "20250318000645": "NAVER 2024 사업",
    "20240320001078": "LIG디펜스앤에어로스페이스 2023 사업",
    "20260814002262": "롯데정밀화학 2026 반기",
}
TASK_FILINGS = list(FILINGS)[:6]

XBRLI = "{http://www.xbrl.org/2003/instance}"
XBRLDI = "{http://xbrl.org/2006/xbrldi}"
LINK = "{http://www.xbrl.org/2003/linkbase}"
XLINK = "{http://www.w3.org/1999/xlink}"
STANDARD_LABEL = "http://www.xbrl.org/2003/role/label"
BASIS_AXIS = "ifrs-full:ConsolidatedAndSeparateFinancialStatementsAxis"
BASIS_MEMBERS = {"ifrs-full:ConsolidatedMember": "연결", "ifrs-full:SeparateMember": "별도"}
SCALES = {"원": 1, "천원": 10**3, "백만원": 10**6, "억원": 10**8}
CURRENCY_SCALES = (1, 10**3, 10**6, 10**8)  # foreign-currency tables state units loosely (천USD ...)
NUMBER = re.compile(r"^\(?-?[\d,]*\d(\.\d+)?\)?%?$")

# The 4 notes-number sources (evals/testset.jsonl). Query 1 is the question as asked; query 2 is the
# report-term query that step 6a's query understanding is meant to write.
TARGETS = [
    {
        "id": "num-007",
        "rcept_no": "20261116001482",
        "basis": "연결",
        "value": Decimal(127670794),
        "queries": ["삼성전자가 직접 들고 있는 자기 회사 주식은 몇 주인가요?", "자기주식수 보통주"],
    },
    {
        "id": "cmp-005",
        "rcept_no": "20260313001195",
        "basis": "연결",
        "value": Decimal("1.1450"),
        "queries": ["LG화학과 롯데정밀화학의 2025년 말 빚 부담(부채비율) 비교해 주세요", "부채비율"],
    },
    {
        "id": "un-006 북미",
        "rcept_no": "20260317000785",
        "basis": "연결",
        "value": Decimal(631573) * 10**6,
        "queries": ["현대위아의 2025년 미국 매출은?", "지역 북미 매출액"],
    },
    {
        "id": "un-006 Alabama",
        "rcept_no": "20260317000785",
        "basis": "연결",
        "value": Decimal(154449) * 10**6,
        "queries": ["현대위아의 2025년 미국 매출은?", "종속기업 Hyundai-Wia Alabama 매출액"],
    },
]


@dataclass
class Fact:
    concept: str  # QName, e.g. dart:AcquisitionOfTreasuryShares
    value: Decimal
    unit: str
    decimals: str
    period: tuple  # ("instant", d) or ("duration", start, end)
    dims: dict[str, str] = field(default_factory=dict)

    @property
    def basis(self) -> str | None:
        return BASIS_MEMBERS.get(self.dims.get(BASIS_AXIS, ""))

    @property
    def company_specific(self) -> bool:
        return self.concept.startswith("entity")


@dataclass
class Chunk:
    id: int
    basis: str
    unit: str | None
    table_no: int | None
    cells: list[tuple[str, Decimal]]  # (row label, number) for each numeric body cell
    context: str  # caption and header rows: column labels and the table's title

    @property
    def numbers(self) -> list[Decimal]:
        return [n for _, n in self.cells]


# ---------- XBRL ----------


def _members(z: zipfile.ZipFile, suffix: str) -> bytes:
    return z.read(next(n for n in z.namelist() if n.endswith(suffix)))


def parse_instance(xml: bytes) -> list[Fact]:
    """Numeric facts with their period and breakdown (XBRL 2.1 §4.7, Dimensions §3.1.4.5)."""
    root = etree.fromstring(xml, PARSER)
    contexts: dict[str, tuple[tuple, dict[str, str]]] = {}
    for ctx in root.iter(f"{XBRLI}context"):
        period = ctx.find(f"{XBRLI}period")
        instant = period.findtext(f"{XBRLI}instant")
        if instant:
            p: tuple = ("instant", date.fromisoformat(instant.strip()))
        else:
            p = (
                "duration",
                date.fromisoformat(period.findtext(f"{XBRLI}startDate").strip()),
                date.fromisoformat(period.findtext(f"{XBRLI}endDate").strip()),
            )
        dims = {m.get("dimension"): (m.text or "").strip() for m in ctx.iter(f"{XBRLDI}explicitMember")}
        contexts[ctx.get("id")] = (p, dims)
    facts = []
    for el in root:
        unit, ctx = el.get("unitRef"), el.get("contextRef")
        if not unit or not ctx or not (el.text or "").strip():
            continue
        try:
            value = Decimal(el.text.strip())
        except InvalidOperation:
            continue
        prefix = el.prefix or ""
        local = etree.QName(el).localname
        period, dims = contexts[ctx]
        facts.append(Fact(f"{prefix}:{local}", value, unit, el.get("decimals", ""), period, dims))
    return facts


def parse_labels(xml: bytes) -> dict[str, str]:
    """Concept id (prefix_Local, the locator's fragment) -> its Korean standard label (§5.2.2)."""
    root = etree.fromstring(xml, PARSER)
    labels: dict[str, str] = {}
    for link in root.iter(f"{LINK}labelLink"):
        locs = {
            loc.get(f"{XLINK}label"): loc.get(f"{XLINK}href").split("#")[-1]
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


def label_of(qname: str, labels: dict[str, str]) -> str:
    return labels.get(qname.replace(":", "_"), "")


def notes_concepts(xml: bytes) -> set[str]:
    """Concept ids placed in a notes section of the presentation linkbase.

    DART role codes: D2-D6 (DX2-DX6 for banks) are the statements, D8/DX8/U8 the notes. A concept in
    both (revenue, say) counts as a notes concept.
    """
    root = etree.fromstring(xml, PARSER)
    out: set[str] = set()
    for link in root.iter(f"{LINK}presentationLink"):
        if re.search(r"role-[A-Z]*8", link.get(f"{XLINK}role") or ""):
            out |= {loc.get(f"{XLINK}href").split("#")[-1] for loc in link.iter(f"{LINK}loc")}
    return out


# ---------- chunks ----------


def cell_number(cell: str) -> Decimal | None:
    """A table cell as a number: 1,234 / (1,234) negative / 12.5% / -1.2; None for anything else."""
    s = cell.strip().replace(" ", "")
    if not s or not NUMBER.match(s):
        return None
    negative = s.startswith("(") or s.startswith("-")
    s = s.strip("()%").lstrip("-").replace(",", "")
    try:
        n = Decimal(s)
    except InvalidOperation:
        return None
    return -n if negative else n


def table_cells(content: str) -> tuple[list[tuple[str, Decimal]], str]:
    """Numeric body cells with their row label, and the chunk's other text (caption, header rows).

    Header rows are the ones above `| --- |`; a row label is the row's non-numeric cells joined.
    """
    cells: list[tuple[str, Decimal]] = []
    context: list[str] = []
    in_body = False
    for line in content.splitlines():
        if not line.startswith("|"):
            in_body = False
            context.append(line)
            continue
        if re.match(r"^\|(\s*-{3,}\s*\|)+\s*$", line):
            in_body = True
            continue
        parts = [c.strip() for c in line.strip("|").split("|")]
        if not in_body:
            context.append(" ".join(parts))
            continue
        numbers = [cell_number(c) for c in parts]
        label = " ".join(c for c, n in zip(parts, numbers, strict=True) if n is None and c not in ("", "-"))
        cells += [(label, n) for i, n in enumerate(numbers) if n is not None and i > 0]
    return cells, "\n".join(context)


def chunk_scales(unit: str | None) -> list[int]:
    if not unit:
        return [1]
    return [SCALES[u.strip()] for u in unit.split(",") if u.strip() in SCALES] or [1]


def load_chunks(conn, rcept_no: str) -> list[Chunk]:
    rows = conn.execute(
        "select id, basis, unit, table_no, content from public.chunks"
        " where rcept_no = %s and kind = 'table' and section_path[2] like '%%주석%%'",
        (rcept_no,),
    ).fetchall()
    return [Chunk(i, b, u, t, *table_cells(c)) for i, b, u, t, c in rows]


# ---------- matching ----------


def rounded(value: Decimal, scale: int) -> Decimal:
    return (value / scale).quantize(Decimal(1), rounding=ROUND_HALF_UP)


def displays(fact: Fact) -> list[tuple[str, int, Decimal]]:
    """The ways a fact can appear in a table: (lookup kind, scale, number)."""
    if fact.unit == "KRW":
        return [("KRW", s, rounded(fact.value, s)) for s in SCALES.values()]
    if fact.unit == "PURE":
        return [("RAW", 1, fact.value.normalize()), ("RAW", 1, (fact.value * 100).normalize())]
    if fact.unit in ("SHARES", "KRWEPS"):
        return [("RAW", 1, fact.value.normalize())]
    return [("RAW", 1, rounded(fact.value, s)) for s in CURRENCY_SCALES]  # foreign currency


def index_chunks(chunks: list[Chunk]) -> dict[tuple, set[int]]:
    """(basis, lookup kind, scale, |number|) -> chunk ids. KRW lookups only at the chunk's own unit.

    Sign-insensitive: XBRL stores outflows and decreases as positive values with a negated label
    (사용된 충당부채), while the tables show them in parentheses.
    """
    idx: dict[tuple, set[int]] = defaultdict(set)
    for c in chunks:
        for n in set(c.numbers):
            key = abs(n).normalize()
            idx[(c.basis, "RAW", 1, key)].add(c.id)
            for s in chunk_scales(c.unit):
                idx[(c.basis, "KRW", s, key)].add(c.id)
    return idx


def fact_chunks(fact: Fact, idx: dict[tuple, set[int]]) -> set[int]:
    bases = [fact.basis] if fact.basis else ["연결", "별도"]
    hits: set[int] = set()
    for basis in bases:
        for kind, scale, n in displays(fact):
            hits |= idx.get((basis, kind, scale, abs(n).normalize()), set())
    return hits


def shown_values(fact: Fact, chunk: Chunk) -> set[Decimal]:
    """The fact's value as this chunk would print it (signed)."""
    scales = chunk_scales(chunk.unit)
    return {n.normalize() for kind, s, n in displays(fact) if kind == "RAW" or s in scales}


def label_overlap(fact: Fact, labels: dict[str, str], chunk: Chunk) -> float:
    """Best share of a fact label's bigrams (concept or a member) found in the row labels that show its
    value, plus the chunk's caption and column headers."""
    wanted = shown_values(fact, chunk) | {-v for v in shown_values(fact, chunk)}
    rows = " ".join(label for label, n in chunk.cells if n.normalize() in wanted)
    text = set(bigrams(rows + " " + chunk.context))
    names = [label_of(fact.concept, labels)] + [
        label_of(m, labels).replace("[구성요소]", "") for d, m in fact.dims.items() if d != BASIS_AXIS
    ]
    grams = [set(bigrams(n)) for n in names if n]
    concept = len(grams[0] & text) / len(grams[0]) if grams and grams[0] else 0.0
    members = [len(g & text) / len(g) for g in grams[1:] if g]
    return concept + (sum(members) / len(members) if members else 0.0)


PERIOD_WORD = re.compile(
    r"(?<![가-힣])(당기|당기말|당분기|당분기말|당반기|당반기말|전기|전기말|전분기|전분기말|전반기|전반기말|전년동기)(?![가-힣])"
)


def chunk_period(chunk: Chunk) -> int | None:
    """0 for a table captioned as the current period (당기, 당분기말 ...), 1 for the prior one, None if
    the caption names neither or both."""
    words = {m.group(1)[0] for m in PERIOD_WORD.finditer(chunk.context)}
    return {frozenset("당"): 0, frozenset("전"): 1}.get(frozenset(words))


def fact_age(fact: Fact, current_end: date) -> int:
    """0 for the filing's current period, 1 for the prior year, 2 for anything older."""
    days = (current_end - fact.period[-1]).days
    return 0 if days < 100 else 1 if days < 470 else 2


def period_fits(fact: Fact, chunk: Chunk, current_end: date) -> bool:
    """A table captioned for one period can't show another period's figure, except an opening balance
    (a prior-period-end instant in the current table)."""
    tag = chunk_period(chunk)
    if tag is None:
        return True
    age = fact_age(fact, current_end)
    return age == tag or (fact.period[0] == "instant" and age == tag + 1)


def nudged(fact: Fact) -> Fact:
    """The fact moved by a few units of what the table prints: a control for coincidental matches.

    KRW moves by 3 백만원 (10억원 if tagged coarser), so the printed value changes in a 원, 천원 or
    백만원 table alike: a fact tagged to the won and printed in 천원 would hide a 3-won move.
    """
    if fact.unit == "KRW":
        coarse = -int(fact.decimals) if fact.decimals.lstrip("-").isdigit() else 0
        step = Decimal(3) * Decimal(10) ** max(6, coarse)
    elif fact.unit == "PURE":
        step = Decimal("0.0137")
    elif fact.decimals.lstrip("-").isdigit():
        step = Decimal(3) * Decimal(10) ** -int(fact.decimals)
    else:
        step = Decimal(3)
    return Fact(fact.concept, fact.value + step, fact.unit, fact.decimals, fact.period, fact.dims)


def settle(fact: Fact, labels: dict[str, str], candidates: list[Chunk]) -> Chunk | None:
    """The one candidate whose labels fit the fact clearly best, as a citation mapper would pick it."""
    scored = sorted(((label_overlap(fact, labels, c), c.id, c) for c in candidates), reverse=True)
    if scored[0][0] >= 0.5 and scored[0][0] > scored[1][0]:
        return scored[0][2]
    return None


def band(fact: Fact) -> str:
    """How likely a value is to match by coincidence: by its digits as displayed in a 백만원 table."""
    shown = abs(rounded(fact.value, 10**6)) if fact.unit == "KRW" else abs(fact.value)
    if shown == 0:
        return "zero"
    return "small (<1,000)" if shown < 1000 else "large (>=1,000)"


def months(period: tuple) -> int | None:
    if period[0] != "duration":
        return None
    start, end = period[1], period[2]
    return round(((end - start).days + 1) / 30.44)


# ---------- finding: plain BM25 over fact labels ----------


def bigrams(text: str) -> list[str]:
    s = re.sub(r"\s+", "", text.lower())
    return [s[i : i + 2] for i in range(len(s) - 1)]


def bm25_rank(docs: list[str], query: str, k1: float = 1.2, b: float = 0.75) -> list[int]:
    toks = [Counter(bigrams(d)) for d in docs]
    avg = sum(sum(t.values()) for t in toks) / max(len(toks), 1)
    df = Counter(g for t in toks for g in t)
    n = len(docs)
    q = set(bigrams(query))
    scores = []
    for t in toks:
        length = sum(t.values())
        s = 0.0
        for g in q:
            if g in t:
                idf = math.log(1 + (n - df[g] + 0.5) / (df[g] + 0.5))
                s += idf * t[g] * (k1 + 1) / (t[g] + k1 * (1 - b + b * length / avg))
        scores.append(s)
    return sorted(range(n), key=lambda i: -scores[i])


def fact_text(fact: Fact, labels: dict[str, str]) -> str:
    members = [label_of(m, labels) or m.split(":")[-1] for d, m in fact.dims.items() if d != BASIS_AXIS]
    return " ".join([label_of(fact.concept, labels) or fact.concept.split(":")[-1], *members])


def row_labels(
    fact: Fact, labels: dict[str, str], idx: dict[tuple, set[int]], by_id: dict[int, Chunk]
) -> str:
    """The filing's own row labels for the fact's cited chunk (one match, or settled by labels)."""
    hits = fact_chunks(fact, idx)
    chunk = (
        by_id[next(iter(hits))]
        if len(hits) == 1
        else settle(fact, labels, [by_id[h] for h in hits])
        if hits
        else None
    )
    if chunk is None:
        return ""
    wanted = {abs(v) for v in shown_values(fact, chunk)}
    return " ".join(dict.fromkeys(label for label, n in chunk.cells if abs(n).normalize() in wanted))


def find_target(
    target: dict,
    facts: list[Fact],
    labels: dict[str, str],
    idx: dict[tuple, set[int]],
    by_id: dict[int, Chunk],
) -> dict:
    pool = [f for f in facts if f.basis in (target["basis"], None)]
    latest = max(f.period[-1] for f in pool)
    pool = [f for f in pool if f.period[-1] == latest]  # the current period, as the agent would ask
    right = [i for i, f in enumerate(pool) if f.value == target["value"]]
    out = {
        "id": target["id"],
        "facts_searched": len(pool),
        "right_facts": [fact_text(pool[i], labels) for i in right],
        "ranks": {},
    }
    if not right:
        return out
    docs = [fact_text(f, labels) for f in pool]
    enriched = [d + " " + row_labels(f, labels, idx, by_id) for d, f in zip(docs, pool, strict=True)]
    for q in target["queries"]:
        order = bm25_rank(docs, q)
        rank = min(order.index(i) for i in right) + 1
        order2 = bm25_rank(enriched, q)
        out["ranks"][q] = {
            "rank": rank,
            "top3": [docs[i] for i in order[:3]],
            "rank_with_row_labels": min(order2.index(i) for i in right) + 1,
        }
    return out


# ---------- per filing ----------


def analyse(rcept_no: str, conn) -> tuple[dict, tuple]:
    with zipfile.ZipFile(CACHE / f"{rcept_no}.zip") as z:
        facts = parse_instance(_members(z, ".xbrl"))
        labels = parse_labels(_members(z, "_lab-ko.xml"))
        in_notes = notes_concepts(_members(z, "_pre.xml"))
    chunks = load_chunks(conn, rcept_no)
    by_id = {c.id: c for c in chunks}
    idx = index_chunks(chunks)
    notes_facts = [f for f in facts if f.concept.replace(":", "_") in in_notes]
    current_end = max(f.period[-1] for f in facts)

    def candidates(fact: Fact) -> list[Chunk]:
        return [by_id[h] for h in fact_chunks(fact, idx) if period_fits(fact, by_id[h], current_end)]

    def cite(fact: Fact) -> tuple[str, Chunk | None]:
        cands = candidates(fact)
        if not cands:
            return "none", None
        if len(cands) == 1:
            return "one chunk", cands[0]
        chosen = settle(fact, labels, cands)
        return ("settled by labels", chosen) if chosen else ("ambiguous", None)

    citation: dict[str, Counter] = defaultdict(Counter)
    chance: dict[str, Counter] = defaultdict(Counter)
    decimals_vs_unit: Counter = Counter()
    signs: Counter = Counter()
    weak_single = 0
    cited: list[tuple[str, Fact, Chunk]] = []
    for f in notes_facts:
        outcome, chunk = cite(f)
        citation[band(f)][outcome] += 1
        if band(f) != "zero":
            chance[band(f)][cite(nudged(f))[0]] += 1
        if chunk is not None and f.value != 0:
            cited.append((outcome, f, chunk))
        if outcome == "one chunk" and f.value != 0:
            weak_single += label_overlap(f, labels, chunk) < 0.2
            signs["same sign" if set(chunk.numbers) & shown_values(f, chunk) else "sign flipped"] += 1
            if f.unit == "KRW":
                expected = {"-6": "백만원", "-3": "천원", "0": "원", "-8": "억원"}.get(f.decimals)
                key = "agree" if expected == chunk.unit else f"decimals {f.decimals} in a {chunk.unit} table"
                decimals_vs_unit[key] += 1

    # coverage: numeric note-table cells explained by a fact, per basis and the chunk's unit
    explained: set[tuple] = set()
    for f in facts:
        for basis in [f.basis] if f.basis else ["연결", "별도"]:
            for kind, scale, n in displays(f):
                explained.add((basis, kind, scale, abs(n).normalize()))
    cells = covered = 0
    tables: dict[int | None, list[int]] = defaultdict(lambda: [0, 0])
    for c in chunks:
        for n in c.numbers:
            if n == 0:
                continue
            key = abs(n).normalize()
            hit = (c.basis, "RAW", 1, key) in explained or any(
                (c.basis, "KRW", s, key) in explained for s in chunk_scales(c.unit)
            )
            cells += 1
            covered += hit
            t = tables[(c.basis, c.table_no)]
            t[0] += 1
            t[1] += hit
    table_shares = [hit / total for total, hit in tables.values() if total]

    company = [f for f in facts if f.company_specific]
    concepts = {f.concept for f in company}
    unlabelled = sorted(c for c in concepts if not label_of(c, labels))
    rng = random.Random(4)
    sample = rng.sample(sorted(concepts), min(12, len(concepts)))
    spot = []
    for outcome, f, c in random.Random(7).sample(cited, min(6, len(cited))):
        wanted = {abs(v) for v in shown_values(f, c)}
        rows = list(dict.fromkeys(label for label, n in c.cells if abs(n).normalize() in wanted))[:2]
        spot.append(
            {
                "outcome": outcome,
                "fact": fact_text(f, labels),
                "value": str(f.value),
                "period_end": str(f.period[-1]),
                "caption": c.context.splitlines()[0][:80] if c.context else "",
                "rows": rows,
            }
        )

    durations = Counter(months(f.period) for f in facts if f.period[0] == "duration")
    result = {
        "filing": FILINGS[rcept_no],
        "rcept_no": rcept_no,
        "numeric_facts": len(facts),
        "notes_facts": len(notes_facts),
        "note_table_chunks": len(chunks),
        "citation_by_band": {k: dict(v) for k, v in sorted(citation.items())},
        "chance_control_by_band": {k: dict(v) for k, v in sorted(chance.items())},
        "single_matches_with_weak_labels": weak_single,
        "spot_check_sample": spot,
        "sign_of_single_matches": dict(signs),
        "coverage": {
            "nonzero_cells": cells,
            "cells_with_a_fact": covered,
            "share": round(covered / cells, 3) if cells else None,
            "tables": len(table_shares),
            "tables_80pct_or_more": sum(s >= 0.8 for s in table_shares),
            "tables_none": sum(s == 0 for s in table_shares),
        },
        "company_specific": {
            "facts": len(company),
            "share_of_facts": round(len(company) / len(facts), 3),
            "concepts": len(concepts),
            "concepts_without_korean_label": len(unlabelled),
            "sample_labels": {c: label_of(c, labels) for c in sample},
        },
        "duration_months": {str(k): v for k, v in sorted(durations.items(), key=lambda kv: kv[0] or 0)},
        "decimals_vs_table_unit": dict(decimals_vs_unit),
    }
    return result, (facts, labels, idx, by_id)


def pooled(results: list[dict], key: str, rcept_nos: list[str]) -> dict:
    """Outcome shares pooled over filings: all bands, without zeros, and large values only."""
    out = {}
    for name, keep in (
        ("all", lambda b: True),
        ("nonzero", lambda b: b != "zero"),
        ("large", lambda b: b.startswith("large")),
    ):
        total: Counter = Counter()
        for r in results:
            if r["rcept_no"] in rcept_nos:
                for b, v in r[key].items():
                    if keep(b):
                        total.update(v)
        n = sum(total.values())
        out[name] = {"facts": n, **{k: round(v / n, 3) for k, v in sorted(total.items())}} if n else {}
    return out


def main() -> None:
    results = []
    loaded: dict[str, tuple] = {}
    with store.connect() as conn:
        for rcept_no in FILINGS:
            r, loaded[rcept_no] = analyse(rcept_no, conn)
            results.append(r)
            print(
                f"{r['filing']}: {r['numeric_facts']} facts, coverage {r['coverage']['share']}, "
                f"citation {r['citation_by_band']}"
            )
    finding = [find_target(t, *loaded[t["rcept_no"]]) for t in TARGETS]
    for f in finding:
        ranks = {q: (v["rank"], v["rank_with_row_labels"]) for q, v in f["ranks"].items()}
        print(f["id"], ranks or "no fact with that value")
    summary = {
        name: {
            "citation": pooled(results, "citation_by_band", ids),
            "chance": pooled(results, "chance_control_by_band", ids),
        }
        for name, ids in (("task six", TASK_FILINGS), ("all nine", list(FILINGS)))
    }
    print(json.dumps(summary, ensure_ascii=False))
    RESULTS.write_text(
        json.dumps(
            {"summary": summary, "filings": results, "finding": finding},
            ensure_ascii=False,
            indent=1,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
