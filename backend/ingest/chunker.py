"""Turn a parsed report's blocks into chunks for search, with metadata.

Rules (SPEC 10.1, ADR 0007):
- A chunk never crosses a section boundary, so its section path is exact.
- Text: consecutive paragraphs in a section are packed up to TEXT_MAX_CHARS.
  A paragraph longer than that is split at sentence ends; a sentence longer
  than that is cut hard. Text is never merged across a table, so reading
  order and page numbers stay right.
- Tables: one chunk per table (its unit caption on top). A table over
  TABLE_MAX_CHARS is split by rows, with the caption and header row repeated
  on every piece, so each number keeps its labels and unit. A single row is
  never cut, even if it is over the limit on its own.
- Table titles: a short line right before a table in the same section
  ("[자기주식 보유현황]", "7. 매출채권 및 미수금", or an intro ending in
  "다음과 같습니다.") goes on top of the table's chunk instead of staying a
  tiny text chunk, so searching for the title finds the table. A finished
  sentence ("해당사항 없습니다.") stays text.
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
from backend.ingest.dart_xml import Block, ParsedReport

TEXT_MAX_CHARS = 1500  # real paragraphs: p99 ≈ 670, max ≈ 1,300 (Samsung FY2025)
TABLE_MAX_CHARS = 3000  # real tables: p90 ≈ 1,450; ~2% are larger and get split by rows

TITLE_MAX_CHARS = 150  # titles are mostly under 40; intros up to ~150

SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+")
TABLE_INTRO_ENDINGS = ("다음과 같습니다.", "다음과 같습니다")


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


def _table_texts(block: Block) -> list[str]:
    """The table as one text, or split by rows with caption + header repeated."""
    if len(block.text) <= TABLE_MAX_CHARS:
        return [block.text]
    lines = block.text.split("\n")
    first = next(i for i, line in enumerate(lines) if line.startswith("|"))
    head = "\n".join(lines[: first + 2]) + "\n"  # caption, header row, separator
    rows = lines[first + 2 :]
    texts: list[str] = []
    group: list[str] = []
    for row in rows:
        if group and len(head) + len("\n".join([*group, row])) > TABLE_MAX_CHARS:
            texts.append(head + "\n".join(group))
            group = []
        group.append(row)
    if group:
        texts.append(head + "\n".join(group))
    return texts


def _is_title(block: Block) -> bool:
    text = block.text
    if block.kind != "text" or len(text) > TITLE_MAX_CHARS:
        return False
    return text.endswith(TABLE_INTRO_ENDINGS) or not text.endswith(".")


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
            if len("\n\n".join(t.text for t in [out[-1], *titles])) > TITLE_MAX_CHARS:
                break
            titles.insert(0, out.pop())
        if titles:
            start, end = titles[0].page, block.page_end or block.page
            block = replace(
                block,
                text="\n\n".join([*(t.text for t in titles), block.text]),
                page=start,
                page_end=end if end != start else None,
            )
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

    def add(kind: str, text: str, block: Block, start: int, end: int) -> None:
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
            )
        )

    for run in _runs(_attach_titles(report.blocks)):
        first = run[0]
        if first.kind == "table":
            for text in _table_texts(first):
                add("table", text, first, first.page, first.page_end or first.page)
            continue
        pieces = [p for block in run for p in _text_pieces(block)]
        for piece in _pack(pieces, TEXT_MAX_CHARS):
            add("text", piece.text, first, piece.page_start, piece.page_end)
    return chunks
