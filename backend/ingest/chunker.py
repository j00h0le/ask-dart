"""Turn a parsed report's blocks into chunks for search, with metadata.

Rules (SPEC 10.1, ADR 0007):
- A chunk never crosses a section boundary, so its section path is exact.
- Text: consecutive paragraphs in a section are packed up to TEXT_MAX_CHARS.
  A paragraph longer than that is split at sentence ends; a sentence longer
  than that is cut hard. Text is never merged across a table, so reading
  order and page numbers stay right.
- Tables: one chunk per table (its unit caption on top). A table over
  TABLE_MAX_CHARS is split by rows, with the caption and every header row
  (Block.header_rows) repeated on every piece, so each number keeps its labels
  and unit.
- A row that doesn't fit on its own (with caption and header) is split inside
  its long cells (over MERGE_REPEAT_MAX_CHARS), one long cell at a time, at
  sentence ends; a hard cut only for a single sentence over the room left.
  Every piece repeats the caption, header and the row's short cells (its
  labels), so it still says which row it belongs to. A row of only short cells
  can't be split this way and stays whole (task 3.0, ADR 0026).
- A wide table (caption + header rows over HEAD_MAX_CHARS, or a row of short
  values that can't fit beside them, as in the XBRL notes tables with 40+
  columns and 3 header rows) is first cut into column groups. Each group keeps
  the leading label columns (up to LABEL_MAX_COLUMNS) and a slice of the other
  columns, with every header row sliced to match, so each value keeps its row
  labels and all its column labels.
- Every table chunk records its table (`table_no`, the table's order in the
  filing) and, for pieces of a split row, the row (`row_no`, from 0 below the
  header), so the whole row or table can be read back later ("search small,
  read big", SPEC §15).
- Table titles: a short line right before a table in the same section
  ("[자기주식 보유현황]", "7. 매출채권 및 미수금", or an intro ending in
  "다음과 같습니다.") goes on top of the table's chunk instead of staying a
  tiny text chunk, so searching for the title finds the table. A finished
  sentence ("해당사항 없습니다.") stays text.
- Caption-only tables: DART often lays out a title ("[주요 사업장 현황]",
  "【자기주식 취득금액 한도】", "전기") or a note ("※ 연결 기준입니다.",
  "(*) ...", "[△는 부(-)의 값임]") as a <TABLE> of one row. Alone they make
  tiny chunks that crowd the top of keyword search (task 3.6: 26% of the
  baseline's top-10 slots). A note joins the table right before it, a title
  the table right after it, each falling back to the other side; one with no
  table beside it in its section stays its own chunk. The viewer's
  "☞ 본문 위치로 이동" link is dropped.
- Notes-only tables (ADR 0059): a <TABLE> that holds only notes, one per row
  ("※ 직원수는 … 본사 재직자 기준"), each note at most CAPTION_MAX_CHARS, joins
  the table before it as note lines, like a one-row note. With no table before,
  it goes on top of the table after only when short; a longer cell is often a
  note glued to body text and stays alone.
- Bracketed titles past headings (ADR 0059): a one-row bracketed title
  ("<보수지급금액 5억원 이상 중 상위 5명의 개인별 보수현황>") followed by short
  heading lines ("1) 개인별 보수지급금액") moves onto the data table after
  them, even when a table comes right before it, instead of becoming a "note"
  of that table. Above a moved title only plain headings join; a note or a
  "해당사항 없음" line stays with the item it belongs to.
- Every chunk carries the filing's metadata, its section path, the pages it
  spans, its statement basis (연결/별도/none, from the section path; always
  none for a 주요사항보고서) and, for tables, its unit.
- Every chunk also gets a contextual header, e.g.
  "[삼성전자 · FY2025 사업보고서 · II. 사업의 내용 › 4. 매출 및 수주상황]", so a
  passage like "매출액이 전년 대비 12% 증가" still says whose and which period
  it is. An event filing is named by its date and event instead:
  "[삼성전자 · 2026-08-21 주요사항보고서(자기주식취득결정) · 자기주식 취득 결정]".
  The header is stored apart from the text: search embeds header + text,
  while citations show the raw passage.

Sizes are in characters, not model tokens, so they don't depend on which
embedding model is picked; 1,500 characters of Korean is well under the input
limit of either candidate (Solar, BGE-M3).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from backend.ingest.dart_client import Filing, event_label
from backend.ingest.dart_xml import MERGE_REPEAT_MAX_CHARS, UNIT_RE, Block, ParsedReport

TEXT_MAX_CHARS = 1500  # real paragraphs: p99 ≈ 670, max ≈ 1,300 (Samsung FY2025)
TABLE_MAX_CHARS = 3000  # real tables: p90 ≈ 1,450; ~2% are larger and get split by rows

HEAD_MAX_CHARS = TABLE_MAX_CHARS // 2  # caption + header rows; more and a table splits by columns
LABEL_MAX_COLUMNS = 2  # leading label columns kept in every column group ("구분 | 세부")
NUMBER_RE = re.compile(r"[-+(]?[\d,.]+%?\)?|-")  # a value cell, not a label: "1,000", "(3.5)", "-"

TITLE_MAX_CHARS = 150  # titles are mostly under 40; intros up to ~150

SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+")
# Inside a table cell, sentences also end in "다." with the next item glued on:
# "...합니다.①", "...합니다.(2)". The separator is captured so the text joins back exactly.
CELL_SENTENCE_END_RE = re.compile(r"((?<=[.!?])\s+|(?<=다\.)(?=[^\s.,)\d]))")
CELL_SPLIT_RE = re.compile(r"(?<!\\) \| ")  # between markdown cells; "\|" is a pipe in the text
# "…은 다음과/아래와 같습니다.": a line that introduces the table after it (task 3.8).
TABLE_INTRO_ENDINGS = ("다음과 같습니다.", "다음과 같습니다", "아래와 같습니다.", "아래와 같습니다")
CAPTION_MAX_CHARS = 300  # a one-row table this short is a title or a note, not data
NOTES_MAX_CHARS = TABLE_MAX_CHARS // 2  # a notes-only table of several rows this short is notes
NOTE_STARTS = ("※", "*", "(*", "주)", "(주)", "[△")
BRACKETS = {"<": ">", "[": "]", "【": "】", "〈": "〉", "《": "》"}
VIEWER_LINKS = {"☞ 본문 위치로 이동"}


@dataclass(frozen=True)
class Chunk:
    # The filing
    corp_code: str
    company: str
    fiscal_year: int | None  # regular reports only
    period: str | None  # Q1 | H1 | Q3 | FY; regular reports only
    filing_date: str  # YYYY-MM-DD
    report_type: str  # 사업보고서 | 반기보고서 | 분기보고서 | 주요사항보고서
    rcept_no: str
    # The passage
    index: int  # order within the filing, from 0
    kind: str  # "text" or "table"
    text: str
    section_path: tuple[str, ...]
    page_start: int
    page_end: int
    basis: str  # 연결 | 별도 | none
    unit: str | None  # tables only
    header: str  # "[company · report · section path]", kept apart from `text`
    event_type: str | None = None  # 주요사항보고서 only, e.g. "자기주식취득결정"
    table_no: int | None = None  # tables only: the table's order in the filing, from 0
    row_no: int | None = None  # pieces of a split row only: the row, from 0 below the header


# How each period's report is named in the header.
REPORT_LABELS = {
    "FY": "FY{year} 사업보고서",
    "H1": "{year} 반기보고서",
    "Q1": "{year} 1분기보고서",
    "Q3": "{year} 3분기보고서",
}


def contextual_header(filing: Filing, section_path: tuple[str, ...]) -> str:
    if filing.event_type is not None:  # an event has a date, not a period (ADR 0019)
        report = f"{filing.filing_date} {event_label(filing.report_name)}"
    else:
        report = REPORT_LABELS[filing.period].format(year=filing.fiscal_year)
    parts = [filing.corp_name, report]
    if section_path:
        parts.append(" › ".join(section_path))
    return "[" + " · ".join(parts) + "]"


def statement_basis(section_path: tuple[str, ...]) -> str:
    """연결 (consolidated) or 별도 (separate) for the financial statement
    sections and their notes, from the deepest title naming 재무제표;
    "none" elsewhere (요약재무정보 covers both, so it's none too)."""
    for title in reversed(section_path):
        if "재무제표" in title:
            return "연결" if "연결" in title else "별도"
    return "none"


@dataclass
class _Piece:
    text: str
    sep: str  # what joins it to the piece before it in the same chunk
    page_start: int
    page_end: int


def _text_pieces(block: Block) -> list[_Piece]:
    """A paragraph as one piece, or split at sentence ends (then hard) when
    it's over the limit."""
    start, end = block.page, block.page_end or block.page
    if len(block.text) <= TEXT_MAX_CHARS:
        return [_Piece(block.text, "\n\n", start, end)]
    pieces: list[_Piece] = []
    for sentence in SENTENCE_END_RE.split(block.text):
        if len(sentence) <= TEXT_MAX_CHARS:
            pieces.append(_Piece(sentence, " ", start, end))
        else:
            cuts = range(0, len(sentence), TEXT_MAX_CHARS)
            pieces += [_Piece(sentence[i : i + TEXT_MAX_CHARS], "", start, end) for i in cuts]
    pieces[0].sep = "\n\n"
    return pieces


def _pack(pieces: list[_Piece], limit: int) -> list[_Piece]:
    """Greedily join pieces (with their separators) into runs up to `limit`."""
    packed: list[_Piece] = []
    for piece in pieces:
        last = packed[-1] if packed else None
        if last and len(last.text) + len(piece.sep) + len(piece.text) <= limit:
            last.text += piece.sep + piece.text
            last.page_end = max(last.page_end, piece.page_end)
        else:
            packed.append(_Piece(piece.text, "", piece.page_start, piece.page_end))
    return packed


def _cell_segments(text: str, room: int) -> list[str]:
    """A cell's text in runs up to `room`, cut at sentence ends (hard only
    inside a sentence that is longer than `room` on its own)."""
    parts = CELL_SENTENCE_END_RE.split(text)  # sentence, separator, sentence, ...
    segments: list[str] = []
    for i in range(0, len(parts), 2):
        sep = parts[i - 1] if i else ""
        for j in range(0, len(parts[i]), room):
            piece = parts[i][j : j + room]
            if segments and len(segments[-1]) + len(sep) + len(piece) <= room:
                segments[-1] += sep + piece
            else:
                segments.append(piece)
            sep = ""  # hard-cut pieces of one sentence join with nothing
    return segments


def _render(cells: list[str]) -> str:
    return "| " + " | ".join(cells) + " |"


def _split_row(cells: list[str], room: int) -> list[str]:
    """Split a row that doesn't fit in `room`, one long cell at a time; the
    other long cells are left empty in that piece and the short cells repeat.
    A row with no long cell, or whose short cells fill the room, stays whole."""
    long = [i for i, cell in enumerate(cells) if len(cell) > MERGE_REPEAT_MAX_CHARS]
    base = ["" if i in long else cell for i, cell in enumerate(cells)]
    space = room - len(_render(base))
    if not long or space <= 0:
        return [_render(cells)]
    pieces = []
    for i in long:
        for segment in _cell_segments(cells[i], space):
            piece = base.copy()
            piece[i] = segment
            pieces.append(_render(piece))
    return pieces


def _head(prefix: str, header: list[list[str]]) -> str:
    """Caption lines, the header row, the separator and the other header rows."""
    lines = [_render(header[0]), "|" + " --- |" * len(header[0]), *map(_render, header[1:])]
    return prefix + "\n".join(lines) + "\n"


def _short(cells: list[str]) -> list[str]:
    return ["" if len(cell) > MERGE_REPEAT_MAX_CHARS else cell for cell in cells]


def _row_texts(prefix: str, header: list[list[str]], rows: list[list[str]]) -> list[tuple[str, int | None]]:
    """Rows packed under a repeated head; a row too big on its own is split (_split_row)."""
    head = _head(prefix, header)
    texts: list[tuple[str, int | None]] = []
    group: list[str] = []
    for row_no, cells in enumerate(rows):
        row = _render(cells)
        if len(head) + len(row) > TABLE_MAX_CHARS:
            if group:
                texts.append((head + "\n".join(group), None))
                group = []
            texts += [(head + piece, row_no) for piece in _split_row(cells, TABLE_MAX_CHARS - len(head))]
            continue
        if group and len(head) + len("\n".join([*group, row])) > TABLE_MAX_CHARS:
            texts.append((head + "\n".join(group), None))
            group = []
        group.append(row)
    if group:
        texts.append((head + "\n".join(group), None))
    return texts


def _label_columns(rows: list[list[str]], width: int) -> int:
    """Leading columns that hold labels, not values (at least the first)."""
    n = 1
    while n < min(LABEL_MAX_COLUMNS, width - 1):
        column = [row[n] for row in rows if row[n]]
        if not column or any(NUMBER_RE.fullmatch(cell) for cell in column):
            break
        n += 1
    return n


def _column_groups(
    prefix: str, header: list[list[str]], rows: list[list[str]], labels: int
) -> list[list[int]]:
    """Value columns in groups whose head stays under HEAD_MAX_CHARS and whose
    rows of short cells fit beside it; every group starts with the label columns."""

    def fits(cols: list[int]) -> bool:
        pick = [*range(labels), *cols]
        head = len(_head(prefix, [[r[c] for c in pick] for r in header]))
        row = max((len(_render(_short([r[c] for c in pick]))) for r in rows), default=0)
        return head <= HEAD_MAX_CHARS and head + row <= TABLE_MAX_CHARS

    groups: list[list[int]] = [[]]
    for col in range(labels, len(header[0])):
        if groups[-1] and not fits([*groups[-1], col]):
            groups.append([])
        groups[-1].append(col)
    return groups


def _table_texts(block: Block) -> list[tuple[str, int | None]]:
    """The table as one text, or split: by column groups when it's wide, then
    by rows with caption + header rows repeated. Each text comes with its row
    number when it is a piece of a split row."""
    if len(block.text) <= TABLE_MAX_CHARS:
        return [(block.text, None)]
    lines = block.text.split("\n")
    last = max(i for i, line in enumerate(lines) if line.startswith("|"))
    notes = "\n".join(line for line in lines[last + 1 :] if line.strip())
    if notes:  # notes under the table (task 3.6) ride on its last piece
        texts = _table_texts(replace(block, text="\n".join(lines[: last + 1])))
        text, row_no = texts[-1]
        if len(text) + 2 + len(notes) <= TABLE_MAX_CHARS:
            return [*texts[:-1], (f"{text}\n\n{notes}", row_no)]
        return [*texts, (notes, None)]
    first = next(i for i, line in enumerate(lines) if line.startswith("|"))
    end = first + 1 + block.header_rows  # caption, header row, separator, other header rows
    prefix = "".join(line + "\n" for line in lines[:first])
    header = [CELL_SPLIT_RE.split(line[2:-2]) for line in [lines[first], *lines[first + 2 : end]]]
    rows = [CELL_SPLIT_RE.split(line[2:-2]) for line in lines[end:]]
    width = len(header[0])
    if any(len(r) != width for r in [*header, *rows]):  # not a grid we laid out: rows only
        return _row_texts(prefix, header, rows)
    head = len(_head(prefix, header))
    wide = head > HEAD_MAX_CHARS or any(head + len(_render(_short(r))) > TABLE_MAX_CHARS for r in rows)
    labels = _label_columns(rows, width)
    if not wide or width <= labels + 1:
        return _row_texts(prefix, header, rows)
    texts: list[tuple[str, int | None]] = []
    for cols in _column_groups(prefix, header, rows, labels):
        pick = [*range(labels), *cols]
        texts += _row_texts(
            prefix, [[r[c] for c in pick] for r in header], [[r[c] for c in pick] for r in rows]
        )
    return texts


def _is_title(block: Block) -> bool:
    text = block.text
    if block.kind != "text" or len(text) > TITLE_MAX_CHARS:
        return False
    return text.endswith(TABLE_INTRO_ENDINGS) or not text.endswith(".")


def _with_titles(titles: list[str], start_page: int, block: Block) -> Block:
    """`block` (a table) with title lines on top, starting on the first title's page; a title
    ending in its unit ("나. 연결 손익계산서 (단위 : 백만원)") gives the table its unit when it has
    none from a caption."""
    end = block.page_end or block.page
    units = [m.group(1) for t in titles if (m := UNIT_RE.search(t))]
    return replace(
        block,
        text="\n\n".join([*titles, block.text]),
        page=start_page,
        page_end=end if end != start_page else None,
        unit=block.unit or (units[-1] if units else None),
    )


def _with_note(block: Block, note: str, page: int) -> Block:
    """`block` (a table) with a note line under it, ending on the note's page."""
    end = max(page, block.page_end or block.page)
    return replace(block, text=f"{block.text}\n\n{note}", page_end=end if end != block.page else None)


def _caption_text(block: Block) -> str | None:
    """The text of a one-row table short enough to be a title or a note, on one line; None for
    any other block."""
    if block.kind != "table":
        return None
    lines = [line for line in block.text.split("\n") if line.strip()]
    rows = [line for line in lines if line.startswith("|")]
    if len(rows) != 2:  # the row and its "| --- |" line
        return None
    cells = [c.strip() for c in CELL_SPLIT_RE.split(rows[0][2:-2])]
    prefix = [line.strip() for line in lines if not line.startswith("|")]
    text = " ".join([*prefix, *(c for c in cells if c)]).replace("\\|", "|")
    return text if 0 < len(text) <= CAPTION_MAX_CHARS else None


def _notes_text(block: Block) -> str | None:
    """The notes of a table that holds only notes (ADR 0032 amendment): rows of one text each
    (merged cells repeat it; empty rows skipped), every text starting with a note marker, no
    caption line, each note at most CAPTION_MAX_CHARS (a longer cell is often a note glued to body
    text) and NOTES_MAX_CHARS in all. One note per line; None for any other block."""
    if block.kind != "table":
        return None
    lines = [line for line in block.text.split("\n") if line.strip()]
    if any(not line.startswith("|") for line in lines):  # a caption or unit line: a real table
        return None
    notes: list[str] = []
    for line in lines[:1] + lines[2:]:  # the "| --- |" line skipped
        cells = {c.strip().replace("\\|", "|") for c in CELL_SPLIT_RE.split(line[2:-2])} - {""}
        if len(cells) > 1:
            return None
        notes += cells
    if not notes or not all(n.startswith(NOTE_STARTS) and len(n) <= CAPTION_MAX_CHARS for n in notes):
        return None
    text = "\n".join(notes)
    return text if len(text) <= NOTES_MAX_CHARS else None


@dataclass(frozen=True)
class _MovedTitle(Block):
    """A bracketed caption that rule 2 turned into a title line, so `_attach_titles` takes only
    plain headings above it."""


def _is_bracketed(text: str) -> bool:
    close = BRACKETS.get(text[:1])
    return close is not None and len(text) > 1 and text.endswith(close) and text.count(close) == 1


# A finished sentence inside a line: "…없습니다.나. 채무증권 현황", "…실적임.주2) …"
SENTENCE_INSIDE_RE = re.compile(r"(?<=[가-힣])[다음임함됨]\.\s*\S")
NUMBERED_NOTE_RE = re.compile(r"\(?주\d+\)")  # "주1)", "(주3)"
MARKED_HEADING_MAX_CHARS = (
    25  # "- 평가보상위원회", "(*) 2023년 12월 31일 기준": a marked line this short names its table
)


def _is_heading(block: Block) -> bool:
    """A title line that is only a heading: not a note, an item mark or a "none" statement, which
    belong to the item before it."""
    text = block.text
    if not _is_title(block) or "해당사항" in text.replace(" ", "") or SENTENCE_INSIDE_RE.search(text):
        return False
    if text.startswith((*NOTE_STARTS, "-", "*", "·")) or NUMBERED_NOTE_RE.match(text):
        # judged by what it says: a short noun phrase names its table; a statement belongs above
        return len(text) <= MARKED_HEADING_MAX_CHARS and not re.search(r"[다음임함됨]$|[:=]", text)
    return True


def _is_movable_title(text: str) -> bool:
    """A bracketed title that may travel past heading lines to its table: one bracketed span,
    not a note, a sign convention ("[( )는 음(-)의 수치임]") or a unit."""
    return _is_bracketed(text) and not _is_note(text) and "(-)" not in text and not UNIT_RE.search(text)


def _reaches_table_past_titles(blocks: list[Block], j: int, caption: str, same: tuple[str, ...]) -> bool:
    """From blocks[j] on: short title lines in the section, then a table, with the caption and the
    lines together inside TITLE_MAX_CHARS, so `_attach_titles` carries them all onto the table."""
    texts = [caption]
    for block in blocks[j:]:
        if _caption_text(block) in VIEWER_LINKS:
            continue
        if block.section_path != same:
            return False
        if block.kind == "table":  # a data table: not a caption, and two columns or more
            first = next((line for line in block.text.split("\n") if line.startswith("|")), "")
            columns = len(CELL_SPLIT_RE.split(first[2:-2]))
            return (
                len(texts) > 1 and _caption_text(block) is None and _notes_text(block) is None and columns > 1
            )
        texts.append(block.text)
        if not _is_heading(block) or len("\n\n".join(texts)) > TITLE_MAX_CHARS:
            return False
    return False


def _is_note(text: str) -> bool:
    """A note on the table before it; an intro to the next table never is, even when it starts
    with a note marker ("(*) …계산내용은 다음과 같습니다.")."""
    if text.endswith(TABLE_INTRO_ENDINGS):
        return False
    return text.startswith(NOTE_STARTS) or text.endswith((".", "다"))


def _absorb_captions(blocks: list[Block]) -> list[Block]:
    """Join each caption-only table to the table beside it in its section: a note to the one
    before, a title to the one after, else the other side. Consecutive captions travel together."""
    notes_tables = {i for i, b in enumerate(blocks) if _notes_text(b) is not None}
    captions = [_notes_text(b) if i in notes_tables else _caption_text(b) for i, b in enumerate(blocks)]
    out: list[Block] = []
    waiting: list[tuple[str, Block]] = []  # captions bound for the next table, with their block
    for i, block in enumerate(blocks):
        text = captions[i]
        if text in VIEWER_LINKS:
            continue
        if text is None:
            if waiting:
                if block.kind == "table" and block.section_path == waiting[0][1].section_path:
                    block = _with_titles([t for t, _ in waiting], waiting[0][1].page, block)
                else:
                    out += [b for _, b in waiting]
                waiting = []
            out.append(block)
            continue
        same = block.section_path
        before = not waiting and out and out[-1].kind == "table" and out[-1].section_path == same
        j = next((k for k in range(i + 1, len(blocks)) if captions[k] is None), None)
        after = j is not None and blocks[j].kind == "table" and blocks[j].section_path == same
        if i in notes_tables and len(text) > CAPTION_MAX_CHARS:
            after = False  # long notes never become a title repeated on every piece of a table
        several_notes = i in notes_tables and "\n" in text  # never sent on as one intro
        if (
            not waiting
            and j == i + 1
            and _is_movable_title(text)
            and _reaches_table_past_titles(blocks, j, text, same)
        ):  # a title line now: `_attach_titles` takes it onto the table with the lines after it
            out.append(
                _MovedTitle(**{**vars(block), "kind": "text", "text": text, "header_rows": 1, "unit": None})
            )
        elif before and (_is_note(text) or several_notes or not after):
            out[-1] = _with_note(out[-1], text, block.page_end or block.page)
        elif after and all(b.section_path == same for b in blocks[i + 1 : j]):
            waiting.append((text, block))
        else:
            out += [b for _, b in waiting]
            waiting = []
            out.append(block)
    out += [b for _, b in waiting]
    return out


def _attach_titles(blocks: list[Block]) -> list[Block]:
    """Move the title lines right before a table (same section) into it:
    one line, or several ("31. 특수관계자와의 거래", "가. 당기 거래내역") while
    together they fit in TITLE_MAX_CHARS."""
    out: list[Block] = []
    for block in blocks:
        if block.kind != "table":
            out.append(block)
            continue
        titles: list[Block] = []
        while out and _is_title(out[-1]) and out[-1].section_path == block.section_path:
            if any(isinstance(t, _MovedTitle) for t in titles) and not _is_heading(out[-1]):
                break  # above a moved title only headings: notes and "none" lines stay with their item
            if len("\n\n".join(t.text for t in [out[-1], *titles])) > TITLE_MAX_CHARS:
                break
            titles.insert(0, out.pop())
        if titles:
            block = _with_titles([t.text for t in titles], titles[0].page, block)
        out.append(block)
    return out


def _runs(blocks: list[Block]) -> list[list[Block]]:
    """Split blocks into runs that share a section and a kind; every table
    is a run of its own."""
    runs: list[list[Block]] = []
    for block in blocks:
        last = runs[-1][-1] if runs else None
        if last and block.kind == "text" and last.kind == "text" and block.section_path == last.section_path:
            runs[-1].append(block)
        else:
            runs.append([block])
    return runs


def chunk_report(report: ParsedReport, filing: Filing) -> list[Chunk]:
    chunks: list[Chunk] = []

    tables = 0

    def add(kind: str, text: str, block: Block, start: int, end: int, row_no: int | None = None) -> None:
        chunks.append(
            Chunk(
                corp_code=filing.corp_code,
                company=filing.corp_name,
                fiscal_year=filing.fiscal_year,
                period=filing.period,
                filing_date=filing.filing_date,
                report_type=filing.report_type,
                rcept_no=filing.rcept_no,
                index=len(chunks),
                kind=kind,
                text=text,
                section_path=block.section_path,
                page_start=start,
                page_end=end,
                basis="none" if filing.event_type else statement_basis(block.section_path),
                unit=block.unit if kind == "table" else None,
                header=contextual_header(filing, block.section_path),
                event_type=filing.event_type,
                table_no=tables if kind == "table" else None,
                row_no=row_no,
            )
        )

    for run in _runs(_attach_titles(_absorb_captions(report.blocks))):
        first = run[0]
        if first.kind == "table":
            for text, row_no in _table_texts(first):
                add("table", text, first, first.page, first.page_end or first.page, row_no)
            tables += 1
            continue
        pieces = [p for block in run for p in _text_pieces(block)]
        for piece in _pack(pieces, TEXT_MAX_CHARS):
            add("text", piece.text, first, piece.page_start, piece.page_end)
    return chunks
