"""Convert a DART report XML (dart4 format) into markdown, keeping tables.

DART XML is structured like this (simplified):

    <DOCUMENT>
      <DOCUMENT-NAME>사업보고서</DOCUMENT-NAME>
      <COMPANY-NAME>삼성전자</COMPANY-NAME>
      <BODY>
        <SECTION-1><TITLE>I. 회사의 개요</TITLE>
          <SECTION-2><TITLE>1. 회사의 개요</TITLE>
            <P>...</P>
            <TABLE><TBODY><TR><TD>...</TD></TR></TBODY></TABLE>
        ...
        <PGBRK/>   (page break, when present)

The files are often not perfectly valid XML (stray `&`, unclosed tags), so
we parse in lxml's "recover" mode instead of failing.

Besides the markdown, the parser returns a list of blocks (a paragraph or a
table), each with its section path and page number, so later steps can chunk
and cite without re-parsing.

Layout tables (a borderless table whose cell holds paragraphs and other
tables, as in the notes to the financial statements) are walked into, not
drawn as one grid.

Unit tables: DART puts a table's unit in a small borderless table right
before it, e.g. "(단위 : 억원)", sometimes with a date or statement title
("연결 재무상태표 / 제 57 기 ... / (단위 : 백만원)"). These are treated as the
caption of the next table: their text goes on top of that table's block and
the unit is stored on it. One that isn't followed by a table in the same
section stays as plain text, so nothing is lost. A paragraph that is only a
unit ("(단위 : 백만원)", or with a prefix: "(원화 단위 : 백만원)") works the same way,
and so does a row at the top of the table itself that only holds a unit
("| (단위:천원) | (단위:천원) |"): it moves into the caption, so it can't become
the header row.

Header rows (task 3.0, ADR 0017): every <THEAD> row is the table's header, and
the block records how many there are, so a split table can repeat all of them.
A table without <THEAD> uses its first row, as markdown needs one, unless that
row is over HEADER_MAX_CHARS: then it's prose, not labels, and the header row
is left empty so nothing long gets repeated.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from lxml import etree

CELL_TAGS = {"TD", "TH", "TE", "TU"}
SECTION_RE = re.compile(r"^SECTION-(\d+)$")
# Every tag name found in the 180 cached corpus filings (task 2.8). Anything else after a "<"
# is a label in the text, e.g. "<ESG>" or "<A사>".
# fmt: off
DART_TAGS = [
    "A", "BODY", "COL", "COLGROUP", "COMPANY-NAME", "CORRECTION", "COVER", "COVER-TITLE",
    "DOCUMENT", "DOCUMENT-NAME", "EXTRACTION", "FORMULA-VERSION", "IMAGE", "IMG", "IMG-CAPTION",
    "LIBRARY", "P", "PGBRK", "SPAN", "SUMMARY", "TABLE", "TABLE-GROUP", "TBODY", "TD", "TE",
    "TH", "THEAD", "TITLE", "TR", "TU",
]
# fmt: on
DART_TAG_LT_RE = re.compile(
    rb"<(?![!?]|/?(?:SECTION-\d+|" + b"|".join(t.encode() for t in DART_TAGS) + rb")[\s/>])"
)
UNIT_RE = re.compile(r"단위\s*[:：]\s*([^)]+?)\s*\)")
# A paragraph or table row that is only a unit; a short prefix is allowed: "(원화 단위: 백만원)".
UNIT_LINE_RE = re.compile(r"\(\s*[^()]{0,10}?단위\s*[:：]\s*([^)]+?)\s*\)")
CAPTION_MAX_ROWS = 5  # unit/caption tables seen in real filings have 1-5 rows
# A merged cell's text is repeated in every position it covers only up to this length
# (labels and numbers). Longer prose is written once, so a split row doesn't carry it twice.
MERGE_REPEAT_MAX_CHARS = 100
# A first row longer than this, in a table without <THEAD>, is a data row, not a header.
HEADER_MAX_CHARS = 300


@dataclass
class Section:
    level: int
    title: str
    chars: int = 0
    tables: int = 0


@dataclass(frozen=True)
class Block:
    """One paragraph or table, where it sits in the report, and its unit."""

    kind: str  # "text" or "table"
    text: str  # plain text, or a markdown table (with its caption on top)
    section_path: tuple[str, ...]  # section titles from the top level down
    page: int  # page the block starts on (1 = cover page)
    unit: str | None = None  # tables only, from their unit caption, e.g. "억원"
    page_end: int | None = None  # page it ends on, when that's a later page
    # Tables only: how many markdown rows form the header, counting the one above "| --- |"
    # (a multi-row <THEAD> keeps its other rows right below it).
    header_rows: int = 1


@dataclass
class ParsedReport:
    document_name: str
    company_name: str
    markdown: str
    sections: list[Section] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
    page_breaks: int = 0
    table_count: int = 0
    # Raw <SECTION-n>/<TABLE> tags in <BODY> that the walk never reached, e.g. "sections: 4 of 56
    # reached". Empty when the parse is complete; the ingest command refuses a filing otherwise.
    coverage_gaps: list[str] = field(default_factory=list)


def _text(el) -> str:
    """All text inside an element, with whitespace collapsed."""
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip()


def _span(cell, attr: str) -> int:
    try:
        return max(1, int(cell.get(attr) or cell.get(attr.lower()) or 1))
    except ValueError:
        return 1


def _caption_unit(table) -> str | None:
    """If `table` is a unit caption (small, borderless, mentions 단위), return
    the unit; otherwise None. Bordered tables that mention a unit in a cell
    ("보유주식수(단위: 주)") are real data tables."""
    if (table.get("BORDER") or "0") != "0" or table.find(".//TABLE") is not None:
        return None
    if len(list(table.iter("TR"))) > CAPTION_MAX_ROWS:
        return None
    match = UNIT_RE.search(_text(table))
    return match.group(1) if match else None


@dataclass
class _Grid:
    markdown: str
    header_rows: int
    unit: str | None = None  # from a unit row at the top of the table
    unit_text: str | None = None  # that row's text, which goes into the caption


def _unit_row(row: list[str]) -> re.Match | None:
    """A row whose only text (repeated across merged cells) is a unit."""
    values = {cell for cell in row if cell}
    return UNIT_LINE_RE.fullmatch(values.pop()) if len(values) == 1 else None


def _table_to_markdown(table) -> _Grid | None:
    """Lay cells out on a grid so merged cells (ROWSPAN/COLSPAN) don't shift
    values into the wrong column. A merged cell's text is repeated in every
    position it covers, so each number keeps its row and column labels; text
    over MERGE_REPEAT_MAX_CHARS is written once and the other positions stay
    empty."""
    rows: list[list[str]] = []
    in_head: list[bool] = []
    carry: dict[int, tuple[str, int]] = {}  # column -> (text, rows still to fill)
    for tr in table.iter("TR"):
        cells = [c for c in tr if isinstance(c.tag, str) and c.tag.upper() in CELL_TAGS]
        if not cells and not carry:
            continue
        row: list[str] = []
        col = 0
        queue = list(cells)
        while queue or any(c >= col for c in carry):
            if col in carry:
                text, left = carry[col]
                row.append(text)
                if left > 1:
                    carry[col] = (text, left - 1)
                else:
                    del carry[col]
                col += 1
                continue
            if not queue:
                col += 1
                row.append("")
                continue
            cell = queue.pop(0)
            text = _text(cell).replace("|", "\\|")
            repeat = text if len(text) <= MERGE_REPEAT_MAX_CHARS else ""
            rspan, cspan = _span(cell, "ROWSPAN"), _span(cell, "COLSPAN")
            for i in range(cspan):
                row.append(text if i == 0 else repeat)
                if rspan > 1:
                    carry[col + i] = (repeat, rspan - 1)
            col += cspan
        while row and row[-1] == "" and len(row) > 1:
            row.pop()
        if any(row):
            rows.append(row)
            parent = tr.getparent()
            in_head.append(isinstance(parent.tag, str) and parent.tag.upper() == "THEAD")
    if not rows:
        return None
    grid = _Grid("", 1)
    while len(rows) > 1 and (match := _unit_row(rows[0])):
        if grid.unit is None:
            grid.unit, grid.unit_text = match.group(1), match.group(0)
        rows.pop(0)
        in_head.pop(0)
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    thead = next((i for i, head in enumerate(in_head) if not head), len(in_head))
    if thead:
        grid.header_rows = thead
    elif len(" | ".join(rows[0])) > HEADER_MAX_CHARS:
        rows.insert(0, [""] * width)
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * width]
    lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    grid.markdown = "\n".join(lines)
    return grid


def _to_markdown(blocks: list[Block], sections: list[Section]) -> str:
    """Headings when the section path changes, page markers when the page
    changes, then each block's text."""
    out: list[str] = []
    path: tuple[str, ...] = ()
    page = 1
    for block in blocks:
        if block.page != page:
            page = block.page
            out.append(f"<!-- page {page} -->")
        if block.section_path != path:
            # Emit a heading for each level that changed.
            common = 0
            while (
                common < min(len(path), len(block.section_path))
                and path[common] == block.section_path[common]
            ):
                common += 1
            for level, title in enumerate(block.section_path[common:], start=common + 1):
                out.append("#" * min(level + 1, 6) + " " + title)
            path = block.section_path
        out.append(block.text)
    return "\n\n".join(out) + "\n"


def parse_report(xml_bytes: bytes) -> ParsedReport:
    raw_xml = xml_bytes
    # A bare "&" (e.g. "R&D") is invalid XML and recover mode would silently
    # drop it, so escape any "&" that doesn't start a real entity.
    xml_bytes = re.sub(rb"&(?!#?\w+;)", b"&amp;", xml_bytes)
    # Text labels like "<기후변화>", "<JB금융지주>" or "<Ataturk>" would parse as unclosed elements
    # and swallow everything after them. DART uses a fixed set of tags, so a "<" that doesn't
    # start one of them is text.
    xml_bytes = DART_TAG_LT_RE.sub(b"&lt;", xml_bytes)
    # ENG="..." (a cell's English name, unused here) sometimes has stray quotes, e.g.
    # ENG=""Snow Corporation". Enough of those make lxml give up and drop the rest of the
    # document, so the attribute goes: up to the quote that the next attribute or the tag end follows.
    xml_bytes = re.sub(rb'\sENG="[^<>]*?"(?=\s+[A-Za-z-]+=|\s*/?>)', b"", xml_bytes)
    parser = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)
    root = etree.fromstring(xml_bytes, parser)
    if root is None:
        raise ValueError("Could not parse the XML at all")

    blocks: list[Block] = []
    sections: list[Section] = []
    path: list[str] = []
    state = {"page": 1, "breaks": 0, "tables": 0, "tables_reached": 0}
    # A unit caption waiting for its table: (text, unit, page).
    pending: list[tuple[str, str, int]] = []

    def add(
        kind: str, text: str, unit: str | None = None, page: int | None = None, header_rows: int = 1
    ) -> None:
        start = page or state["page"]
        end = state["page"] if state["page"] != start else None
        blocks.append(Block(kind, text, tuple(path), start, unit, end, header_rows))
        if sections:
            sections[-1].chars += len(text)

    def flush_caption() -> None:
        """A caption with no table after it is kept as a text block."""
        if pending:
            text, _, page = pending.pop()
            add("text", text, page=page)

    def walk(el) -> None:
        if not isinstance(el.tag, str):  # comments, processing instructions
            return
        tag = el.tag.upper()
        sec = SECTION_RE.match(tag)
        if sec:
            flush_caption()
            level = int(sec.group(1))
            title_el = el.find("TITLE")
            title = _text(title_el) if title_el is not None else f"(untitled section {level})"
            sections.append(Section(level=level, title=title))
            outer = path[:]
            path[:] = path[: level - 1] + [title]
            for child in el:
                if child is not title_el:
                    walk(child)
            flush_caption()
            path[:] = outer
            return
        if tag == "PGBRK":  # doesn't break a caption from its table
            state["breaks"] += 1
            state["page"] += 1
            return
        if tag == "TABLE":
            state["tables_reached"] += 1  # unit, layout and data tables alike
        if tag == "TABLE" and el.find(".//TABLE") is not None:
            # A layout table (the notes put paragraphs and real tables in one
            # borderless cell): walk into it instead of drawing it as a grid.
            for child in el:
                walk(child)
            return
        if tag == "TABLE":
            unit = _caption_unit(el)
            if unit is not None:
                flush_caption()
                cells = (_text(c) for c in el.iter() if isinstance(c.tag, str) and c.tag.upper() in CELL_TAGS)
                pending.append((" ".join(c for c in cells if c), unit, state["page"]))
                return
            grid = _table_to_markdown(el)
            if grid:
                state["tables"] += 1
                if sections:
                    sections[-1].tables += 1
                caption, unit, page = pending.pop() if pending else ("", None, None)
                caption = " ".join(t for t in (caption, grid.unit_text) if t)
                text = f"{caption}\n\n{grid.markdown}" if caption else grid.markdown
                add("table", text, unit=unit or grid.unit, page=page, header_rows=grid.header_rows)
            return
        if tag in {"P", "TITLE"} or (len(el) == 0 and _text(el)):
            text = _text(el)
            if not text:
                return
            flush_caption()
            line = UNIT_LINE_RE.fullmatch(text)
            if line:
                pending.append((text, line.group(1), state["page"]))
            else:
                add("text", text)
            return
        for child in el:
            walk(child)

    body = root.find(".//BODY")
    walk(body if body is not None else root)
    flush_caption()
    gaps = _coverage_gaps(raw_xml, len(sections), state["tables_reached"])

    return ParsedReport(
        document_name=(root.findtext(".//DOCUMENT-NAME") or "").strip(),
        company_name=(root.findtext(".//COMPANY-NAME") or "").strip(),
        markdown=_to_markdown(blocks, sections),
        sections=sections,
        blocks=blocks,
        page_breaks=state["breaks"],
        table_count=state["tables"],
        coverage_gaps=gaps,
    )


RAW_SECTION_RE = re.compile(rb"<SECTION-\d+[\s>]")
RAW_TABLE_RE = re.compile(rb"<TABLE[\s>]")


def _coverage_gaps(raw_xml: bytes, sections: int, tables: int) -> list[str]:
    """Compare the raw tags inside <BODY> (the cover page's tables sit outside it) with what the walk
    reached. A tag swallowed by a broken element (tasks 2.6, 2.8) still parses, nested inside text
    the walk doesn't descend into, so counting lxml's tree isn't enough."""
    start, end = raw_xml.find(b"<BODY"), raw_xml.rfind(b"</BODY>")
    body = raw_xml[max(start, 0) : end if end > start else len(raw_xml)]
    gaps = []
    for name, raw, reached in (
        ("sections", len(RAW_SECTION_RE.findall(body)), sections),
        ("tables", len(RAW_TABLE_RE.findall(body)), tables),
    ):
        if reached != raw:
            gaps.append(f"{name}: {reached} of {raw} reached")
    return gaps
