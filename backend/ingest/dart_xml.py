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
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from lxml import etree

CELL_TAGS = {"TD", "TH", "TE", "TU"}
SECTION_RE = re.compile(r"^SECTION-(\d+)$")


@dataclass
class Section:
    level: int
    title: str
    chars: int = 0
    tables: int = 0


@dataclass
class ParsedReport:
    document_name: str
    company_name: str
    markdown: str
    sections: list[Section] = field(default_factory=list)
    page_breaks: int = 0
    table_count: int = 0


def _text(el) -> str:
    """All text inside an element, with whitespace collapsed."""
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip()


def _span(cell, attr: str) -> int:
    try:
        return max(1, int(cell.get(attr) or cell.get(attr.lower()) or 1))
    except ValueError:
        return 1


def _table_to_markdown(table) -> str:
    """Lay cells out on a grid so merged cells (ROWSPAN/COLSPAN) don't shift
    values into the wrong column. A merged cell's text is repeated in every
    position it covers, so each number keeps its row and column labels."""
    rows: list[list[str]] = []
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
            rspan, cspan = _span(cell, "ROWSPAN"), _span(cell, "COLSPAN")
            for i in range(cspan):
                row.append(text)
                if rspan > 1:
                    carry[col + i] = (text, rspan - 1)
            col += cspan
        while row and row[-1] == "" and len(row) > 1:
            row.pop()
        if any(row):
            rows.append(row)
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * width]
    lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(lines)


def parse_report(xml_bytes: bytes) -> ParsedReport:
    # A bare "&" (e.g. "R&D") is invalid XML and recover mode would silently
    # drop it, so escape any "&" that doesn't start a real entity.
    xml_bytes = re.sub(rb"&(?!#?\w+;)", b"&amp;", xml_bytes)
    parser = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)
    root = etree.fromstring(xml_bytes, parser)
    if root is None:
        raise ValueError("Could not parse the XML at all")

    out: list[str] = []
    sections: list[Section] = []
    state = {"page": 1, "breaks": 0, "tables": 0}

    def current() -> Section | None:
        return sections[-1] if sections else None

    def emit(text: str) -> None:
        if text:
            out.append(text)
            if current():
                current().chars += len(text)

    def walk(el) -> None:
        if not isinstance(el.tag, str):  # comments, processing instructions
            return
        tag = el.tag.upper()
        sec = SECTION_RE.match(tag)
        if sec:
            level = int(sec.group(1))
            title_el = el.find("TITLE")
            title = _text(title_el) if title_el is not None else f"(untitled section {level})"
            sections.append(Section(level=level, title=title))
            out.append("#" * min(level + 1, 6) + " " + title)
            for child in el:
                if child is not title_el:
                    walk(child)
            return
        if tag == "PGBRK":
            state["breaks"] += 1
            state["page"] += 1
            out.append(f"<!-- page {state['page']} -->")
            return
        if tag == "TABLE":
            md = _table_to_markdown(el)
            if md:
                state["tables"] += 1
                if current():
                    current().tables += 1
                emit(md)
            return
        if tag in {"P", "TITLE"} or (len(el) == 0 and _text(el)):
            emit(_text(el))
            return
        for child in el:
            walk(child)

    body = root.find(".//BODY")
    walk(body if body is not None else root)

    return ParsedReport(
        document_name=(root.findtext(".//DOCUMENT-NAME") or "").strip(),
        company_name=(root.findtext(".//COMPANY-NAME") or "").strip(),
        markdown="\n\n".join(out) + "\n",
        sections=sections,
        page_breaks=state["breaks"],
        table_count=state["tables"],
    )
