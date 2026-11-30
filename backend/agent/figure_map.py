"""Figure map (task 6a.5, ADR 0049): a statement figure → the statement table chunk that shows it.

    from backend.agent.figure_map import StatementFigure, map_filing
    cites = map_filing(conn, rcept_no, figures)   # one FigureCitation per figure, in order
    c.source_id                                   # "rcept_no#chunk_index" when mapped, else None
    c.source                                      # "chunk", or "dart_structured_data" (the fallback)
    c.section_path, c.row_label, c.column_label   # what the citation shows (and row/column index)

DART's structured financials (the `financials` table, ADR 0023) carry no location in the filing, so a
figure `get_financials` returns is cited through the statement table cell that prints it (ADR 0035,
ADR 0049). A wrong citation is worse than a fallback, so every rule narrows:
1. tables: the same filing and basis, statement section only (`N. 연결재무제표` for 연결,
   `N. 재무제표` for 별도; never the notes), whose title (read without spaces) names the figure's
   statement; a title naming none is not read, nor are 이익잉여금처분계산서 / 결손금처리계산서;
   자본변동표 figures are not mapped (its columns are equity components, not periods);
2. label: the row's label equals the account's once normalised (spaces, note references, ordinals
   and parentheses dropped, 분기/반기/연결 net income and 순손익 read as 당기순이익); no near
   matches, since accounts a syllable apart are opposites; labels gate the match, never just break
   ties;
3. value: the amount as the table prints it at its own unit (half-up or truncated, sign ignored;
   per-share figures always in 원);
4. period: only a current-period column (those sharing the first column's period label), and in a
   quarterly income statement the 3개월 or 누적 column the figure's kind names;
5. one winner: a CIS line prefers the 포괄손익계산서 and an IS line the separate 손익계산서; twin
   rows (one label printed twice, as 지배기업 소유주지분 under net income and comprehensive
   income) are told apart by the value; several cells left → none.
No match → the statement section and the filing, marked as DART's structured data (A1 counts these
apart). Citations key on `(rcept_no, chunk_index)`, never the chunk id, which re-ingest changes.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Any, Literal

Kind = Literal["balance", "ytd", "three_month"]

STATEMENT_WORDS = {
    "BS": ("재무상태표", "대차대조표"),
    "IS": ("손익계산서",),
    "CIS": ("손익계산서",),
    "CF": ("현금흐름표",),
    "SCE": ("자본변동표",),
}
EXCLUDED_TITLES = ("이익잉여금처분계산서", "결손금처리계산서")  # prior year's, in a quarterly report too
SECTION = {"연결": re.compile(r"^\d+\.\s*연결재무제표$"), "별도": re.compile(r"^\d+\.\s*재무제표$")}
DEFAULT_SECTION = {"연결": "2. 연결재무제표", "별도": "4. 재무제표"}  # 사업보고서 standard numbering
TOP = "III. 재무에 관한 사항"
SCALES = {"원": 1, "천원": 10**3, "백만원": 10**6, "억원": 10**8}
UNIT_IN_TEXT = re.compile(r"단위\s*[:：]\s*(억원|백만원|천원|원)")
NUMBER = re.compile(r"^\(?-?[\d,]*\d(\.\d+)?\)?$")
SEPARATOR = re.compile(r"^\|(\s*:?-{3,}:?\s*\|)+\s*$")
SUB_FOR_KIND = {"three_month": "3개월", "ytd": "누적"}


@dataclass(frozen=True)
class StatementFigure:
    """One amount from the `financials` table, in won."""

    rcept_no: str
    basis: str  # 연결 | 별도
    statement: str  # BS | IS | CIS | CF | SCE
    account_name: str
    amount: int
    kind: Kind


@dataclass(frozen=True)
class TableChunk:
    """The columns of a stored table chunk the map reads."""

    chunk_index: int
    section_path: tuple[str, ...]
    unit: str | None
    basis: str
    content: str


@dataclass(frozen=True)
class FigureCitation:
    rcept_no: str
    section_path: tuple[str, ...]
    chunk_index: int | None = None  # None: not mapped, cite the section and the filing
    row_label: str | None = None
    row_index: int | None = None  # the row's place among the chunk's table body rows, from 0
    column_index: int | None = None  # the column after the label column, from 0
    column_label: str | None = None  # e.g. "제 51 기 반기 3개월"

    @property
    def mapped(self) -> bool:
        return self.chunk_index is not None

    @property
    def source(self) -> str:
        return "chunk" if self.mapped else "dart_structured_data"

    @property
    def source_id(self) -> str | None:
        return f"{self.rcept_no}#{self.chunk_index}" if self.mapped else None


@dataclass
class Column:
    period: str
    sub: str = ""


@dataclass
class Row:
    label: str
    values: list[Decimal | None]


@dataclass
class Table:
    title: str
    columns: list[Column] = field(default_factory=list)
    rows: list[Row] = field(default_factory=list)

    @property
    def current(self) -> list[int]:
        if not self.columns:
            return []
        first = self.columns[0].period
        return [i for i, c in enumerate(self.columns) if c.period == first]


def _cell_number(cell: str) -> Decimal | None:
    s = cell.strip().replace(" ", "")
    if not s or not NUMBER.match(s):
        return None
    negative = s.startswith(("(", "-"))
    n = Decimal(s.strip("()").lstrip("-").replace(",", ""))  # NUMBER guarantees the shape
    return -n if negative else n


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_table(content: str) -> Table:
    """The first markdown table of a chunk: column period labels (top header row), sub-labels (later
    header rows, and body rows with an empty label and no numbers, such as `| | 3개월 | 누적 |`) and
    body rows with their numbers per column."""
    lines = content.splitlines()
    table = Table(title=lines[0].strip() if lines else "")
    header: list[list[str]] = []
    in_body = False
    for line in lines:
        if not line.startswith("|"):
            if in_body:
                break
            continue
        if SEPARATOR.match(line):
            in_body = True
            if header:
                table.columns = [Column(period=p) for p in header[0][1:]]
                for extra in header[1:]:
                    _add_sub(table, extra)
            continue
        cells = _cells(line)
        if not in_body:
            header.append(cells)
            continue
        numbers = [_cell_number(c) for c in cells[1:]]
        if not cells[0] and all(n is None for n in numbers) and any(cells[1:]):
            _add_sub(table, cells)
            continue
        table.rows.append(Row(label=cells[0], values=numbers))
    return table


def _add_sub(table: Table, cells: list[str]) -> None:
    for col, text in zip(table.columns, cells[1:], strict=False):
        if text and text != col.period:
            col.sub = f"{col.sub} {text}".strip()


def table_scale(unit: str | None, content: str) -> int:
    """The table's money unit: the chunk's own, else the one its caption states, else the won."""
    for u in (unit or "").split(","):
        if u.strip() in SCALES:
            return SCALES[u.strip()]
    m = UNIT_IN_TEXT.search(content)
    return SCALES[m.group(1)] if m else 1


def shown_values(amount: int, unit: str | None, content: str = "") -> set[int]:
    """How a won amount can print in a table: rounded half-up or truncated at its unit, unsigned."""
    scale = Decimal(table_scale(unit, content))
    v = abs(Decimal(amount)) / scale
    return {int(v.quantize(Decimal(1), rounding=r)) for r in (ROUND_HALF_UP, ROUND_DOWN)}


NOTE_REF = re.compile(r"\((주석?|Note)[^)]*\)")
PARENS = re.compile(r"\([^)]*\)")
ORDINAL = re.compile(r"^([ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫIVXL]+|\d+|[가-하])[.)]\s*|^\(\d+\)\s*")
# The same account named by period or presentation: 분기순이익 / 반기순이익 / 연결당기순이익 → 당기순이익,
# 당기순손익 → 당기순이익
SYNONYMS = (
    (re.compile(r"^연결"), ""),
    (re.compile(r"(분기|반기)순"), "당기순"),
    (re.compile(r"순손익"), "순이익"),
)


def normal_label(label: str) -> str:
    """A row or account label without spaces, note references, ordinals, parentheses or period words."""
    s = NOTE_REF.sub("", label).strip()
    s = ORDINAL.sub("", s)
    bare = PARENS.sub("", s)
    s = re.sub(r"[\s·ㆍ.,]", "", bare if bare.strip() else s)
    for pattern, replacement in SYNONYMS:
        s = pattern.sub(replacement, s)
    return s


def bigrams(s: str) -> set[str]:
    return {s[i : i + 2] for i in range(len(s) - 1)}


def labels_agree(row_label: str, account_name: str) -> bool:
    """The row is the account: equal once normalised. No near matches: accounts that differ by a
    syllable are opposites (유동 / 비유동, 유입 / 유출, 유형 / 무형, 장기 / 단기)."""
    a = normal_label(row_label)
    return bool(a) and a == normal_label(account_name)


def title_rank(title: str, statement: str) -> int | None:
    """How well a table title fits the figure's statement: 0 its own table, 1 the other income
    statement (a CIS line in the separate 손익계산서, or the reverse), None not a candidate. Titles are
    read without spaces (`연 결 재 무 상 태 표`); a title naming no statement is never a candidate."""
    t = re.sub(r"\s", "", title)
    if any(w in t for w in EXCLUDED_TITLES) or not any(w in t for w in STATEMENT_WORDS[statement]):
        return None
    if statement in ("IS", "CIS"):
        comprehensive = "포괄손익계산서" in t
        return 0 if comprehensive == (statement == "CIS") else 1
    return 0


def _columns_for(table: Table, kind: Kind) -> list[int]:
    current = table.current
    wanted = SUB_FOR_KIND.get(kind)
    if wanted and any(table.columns[i].sub for i in current):
        return [i for i in current if wanted in table.columns[i].sub]
    return current


def statement_section(chunks: Sequence[TableChunk], basis: str) -> tuple[str, ...]:
    for c in chunks:
        if len(c.section_path) >= 2 and SECTION[basis].match(c.section_path[1]):
            return tuple(c.section_path[:2])
    return (TOP, DEFAULT_SECTION[basis])


@dataclass(frozen=True)
class _Match:
    rank: int
    chunk: TableChunk
    row_index: int
    row_label: str
    column_index: int
    column_label: str


def _candidates(figure: StatementFigure, chunks: Sequence[TableChunk]) -> list[_Match]:
    """Every current-period cell of the figure's statement tables that prints its amount under a row
    whose label agrees with the account."""
    out = []
    per_share = "주당" in figure.account_name  # EPS prints in 원 whatever the table's unit
    for c in sorted(chunks, key=lambda c: c.chunk_index):
        if c.basis != figure.basis or len(c.section_path) < 2:
            continue
        if not SECTION[figure.basis].match(c.section_path[1]):
            continue
        table = parse_table(c.content)
        rank = title_rank(table.title, figure.statement)
        if rank is None or not table.rows:
            continue
        wanted = shown_values(figure.amount, "원" if per_share else c.unit, c.content)
        for r, row in enumerate(table.rows):
            if not labels_agree(row.label, figure.account_name):
                continue
            for i in _columns_for(table, figure.kind):
                v = row.values[i] if i < len(row.values) else None
                if v is not None and v == v.to_integral_value() and int(abs(v)) in wanted:
                    col = table.columns[i]
                    label = f"{col.period} {col.sub}".strip()
                    out.append(_Match(rank, c, r, row.label, i, label))
                    break
    return out


def map_figure(figure: StatementFigure, chunks: Sequence[TableChunk]) -> FigureCitation:
    """Cite one figure from its filing's table chunks (any order; only statement tables are read)."""
    fallback = FigureCitation(figure.rcept_no, statement_section(chunks, figure.basis))
    if figure.statement == "SCE":
        return fallback
    found = _candidates(figure, chunks)
    if not found:
        return fallback
    best = min(m.rank for m in found)
    found = [m for m in found if m.rank == best]
    if len(found) != 1:
        return fallback  # several cells fit equally well: no clear winner (ADR 0037)
    m = found[0]
    return FigureCitation(
        figure.rcept_no,
        tuple(m.chunk.section_path),
        m.chunk.chunk_index,
        m.row_label,
        m.row_index,
        m.column_index,
        m.column_label,
    )


# ---------- the database (local stack or the deployed one; server-only, ADR 0016) ----------

STATEMENT_CHUNKS = """
select chunk_index, section_path, unit, basis, content from public.chunks
where rcept_no = %s and kind = 'table' and section_path[2] ~ '^[0-9]+\\.\\s*(연결)?재무제표$'
order by chunk_index
"""
FINANCIAL_ROWS = """
select basis, statement, account_name, balance, ytd_amount, three_month_amount
from public.financials where rcept_no = %s order by line_no
"""


def load_statement_chunks(conn: Any, rcept_no: str) -> list[TableChunk]:
    rows = conn.execute(STATEMENT_CHUNKS, (rcept_no,)).fetchall()
    return [TableChunk(i, tuple(p), u, b, c) for i, p, u, b, c in rows]


def figures_for_filing(conn: Any, rcept_no: str) -> list[StatementFigure]:
    """Every amount of a filing's `financials` rows, one figure per filled amount column."""
    out = []
    for basis, statement, name, balance, ytd, three in conn.execute(FINANCIAL_ROWS, (rcept_no,)):
        for kind, amount in (("balance", balance), ("ytd", ytd), ("three_month", three)):
            if amount is not None:
                out.append(StatementFigure(rcept_no, basis, statement, name, amount, kind))
    return out


def map_filing(conn: Any, rcept_no: str, figures: Sequence[StatementFigure]) -> list[FigureCitation]:
    """Cite figures of one filing, reading its statement chunks once."""
    chunks = load_statement_chunks(conn, rcept_no)
    return [map_figure(f, chunks) for f in figures]
