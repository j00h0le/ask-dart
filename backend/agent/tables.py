"""What `get_table` shows (task 6b.13, ADR 0042): a split table's pieces rejoined, and the labelled
render. Pure text work on stored chunk content; the read itself is `sections.table`.

    from backend.agent import tables
    tables.rejoin([piece.content for piece in pieces])   # each piece's text, the repeated head dropped
    tables.labelled(piece.content)                       # each value beside its row and column labels

- **The stored text is the chunker's** (`backend.ingest.chunker`): caption lines, then a markdown table
  (header row, separator, other header rows, data rows), then notes. A split table repeats its caption
  and header rows on every piece, so each piece still stands alone; `rejoin` shows that head once.
- **Header rows aren't stored** (only the chunker knew them). The first row always is one; a row right
  after the separator counts as one more while every value cell in it is filled and none is a number,
  at most `MAX_EXTRA_HEADER_ROWS` (DART's XBRL notes tables have up to five in all). A category row
  ("유동자산" with empty values) is a data row.
- **The labelled render** writes each data row as `- <row label> | <column label>: <value>; ...`. The row
  label is the leading label columns (up to the chunker's `LABEL_MAX_COLUMNS`, those holding no number);
  a column's label joins its header cells top to bottom, a cell repeated by a merge written once; a
  header row that is one cell over every value column ("유형자산") is written once, as an `(all
  columns: ...)` line above the rows, instead of beside every value. Empty
  cells are left out; a row off the grid (another width) stays as it was; caption lines (the unit) and
  notes stay where they were. Numbers are copied as written, so the number checks read them unchanged.
- The stored index is untouched: the render is made at read time.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from backend.ingest.chunker import CELL_SPLIT_RE, LABEL_MAX_COLUMNS, NUMBER_RE

MAX_TABLE_PIECES = 10  # pieces one get_table call reads; the rest are named as unread
MAX_EXTRA_HEADER_ROWS = 5  # header rows below the first one (XBRL notes tables go to 5 in all)

SEPARATOR_RE = re.compile(r"\|( --- \|)+")


@dataclass(frozen=True)
class Parsed:
    prefix: tuple[str, ...]  # caption lines above the table
    header: tuple[tuple[str, ...], ...]  # header rows' cells, the first row first
    head_lines: tuple[str, ...]  # prefix, header row, separator and other header rows, as written
    rows: tuple[str, ...]  # data rows as written
    notes: tuple[str, ...]  # lines under the table


def _cells(line: str) -> tuple[str, ...]:
    return tuple(c.strip() for c in CELL_SPLIT_RE.split(line[2:-2]))


def _is_row(line: str) -> bool:
    return line.startswith("| ") and line.endswith(" |") or line in ("||", "| |")


def _is_value(cell: str) -> bool:
    return bool(cell) and NUMBER_RE.fullmatch(cell) is not None


def parse(content: str) -> Parsed | None:
    """The piece's caption, header, rows and notes; None when it holds no table we laid out."""
    lines = content.split("\n")
    first = next((i for i, line in enumerate(lines) if _is_row(line)), None)
    if first is None or first + 1 >= len(lines) or not SEPARATOR_RE.fullmatch(lines[first + 1]):
        return None
    end = first + 2
    while end < len(lines) and _is_row(lines[end]):
        end += 1
    header = [_cells(lines[first])]
    body = [_cells(line) for line in lines[first + 2 : end]]
    extra = 0
    numbers_below = [any(_is_value(c) for c in cells[1:]) for cells in body]
    while (
        extra < min(MAX_EXTRA_HEADER_ROWS, len(body))
        and len(body[extra]) == len(header[0])
        and all(c and not _is_value(c) for c in body[extra][1:])
        and any(numbers_below[extra + 1 :])
    ):
        header.append(body[extra])
        extra += 1
    split = first + 2 + extra
    return Parsed(
        prefix=tuple(lines[:first]),
        header=tuple(header),
        head_lines=tuple(lines[:split]),
        rows=tuple(lines[split:end]),
        notes=tuple(lines[end:]),
    )


def rejoin(contents: Sequence[str]) -> list[str]:
    """Each piece's text in order: the first whole, a later one without the head (caption and header
    rows) it repeats from the piece before. A piece whose head differs (a column group) keeps its own."""
    shown: list[str] = []
    before: Parsed | None = None
    for content in contents:
        parsed = parse(content)
        if parsed and before and parsed.head_lines == before.head_lines:
            shown.append("\n".join((*parsed.rows, *parsed.notes)))
        else:
            shown.append(content)
        before = parsed or before
    return shown


def _labels(parsed: Parsed) -> int:
    """Leading label columns: those with no number in any data row, at least one, never every column."""
    width = len(parsed.header[0])
    rows = [_cells(line) for line in parsed.rows]
    n = 1
    while n < min(LABEL_MAX_COLUMNS, width - 1) and not any(
        len(r) == width and _is_value(r[n]) for r in rows
    ):
        n += 1
    return n


def _join(cells: Sequence[str], sep: str) -> str:
    return sep.join(dict.fromkeys(c for c in cells if c))


def labelled(content: str) -> str:
    """The piece with each data row written as its row label and each value beside its column label."""
    parsed = parse(content)
    if parsed is None:
        return content
    width = len(parsed.header[0])
    labels = _labels(parsed)
    spanning = [row for row in parsed.header if width - labels > 1 and len(set(row[labels:])) == 1]
    levels = [row for row in parsed.header if row not in spanning]
    columns = [_join([row[j] for row in levels], " / ") for j in range(width)]
    out = [f"(all columns: {_join([row[labels] for row in spanning], ' / ')})"] if spanning else []
    for line in parsed.rows:
        cells = _cells(line)
        if len(cells) != width:
            out.append(line)
            continue
        values = "; ".join(
            f"{columns[j]}: {cells[j]}" if columns[j] else cells[j] for j in range(labels, width) if cells[j]
        )
        out.append(" ".join(filter(None, ("-", _join(cells[:labels], " · "), "|", values))))
    return "\n".join((*parsed.prefix, *out, *parsed.notes))
