# ADR 0017: Chunking rules (sizes, tables, titles, unit captions)

Date: 2026-11-23 · Status: accepted (owner, tasks 2.2–2.4) · Table splitting amended by ADR 0026; caption-only tables join their table, ADR 0032

## Context
Search quality depends on what a chunk holds. DART reports mix short paragraphs, small and very large tables (Samsung FY2025: 919 tables, the largest ~119k characters), unit captions in separate tiny tables, table titles in separate paragraphs, and notes wrapped in borderless layout tables. Citations need an exact section path and page (ADR 0007), and every number needs its unit (SPEC §10.1). The embedding model isn't chosen yet (step 4).

## Decision
Parser (`backend/ingest/dart_xml.py`) returns blocks (text or table) with section path, start/end page and unit:
- **Unit captions** (a small borderless table or a paragraph that is only "(단위 : …)", sometimes with a date or statement title) go on top of the next table, and the unit is stored on it. With no table after it in the same section, the caption stays text.
- **Layout tables** (a borderless table whose cell holds paragraphs and real tables, as in the notes) are walked into, not drawn as one grid.

Chunker (`backend/ingest/chunker.py`):
- A chunk **never crosses a section boundary**; text is **never merged across a table**.
- **Sizes in characters, not tokens**, so they don't depend on the embedding model: text up to 1,500 (split at sentence ends, then hard); tables up to 3,000, split by rows with the caption and header row repeated. A single row is never cut, even if it's over the limit.
- **Table titles** (lines up to 150 characters right before a table that aren't a finished sentence, or an intro ending in "다음과 같습니다.") go on top of the table's chunk. Several title lines attach together while they fit in 150 characters.
- **Metadata** on every chunk: filing fields, section path, page start–end, statement basis (연결/별도 from the deepest title naming 재무제표, otherwise none), unit (tables) and a **contextual header** (`[회사 · FY2025 사업보고서 · 섹션 경로]`) stored apart from the raw text.

## Alternatives
- **Token-based sizes**: more exact for one model, but tie chunking to a model we haven't picked.
- **Tables merged with the surrounding text**: fewer, larger chunks, but a table's numbers get diluted and page ranges blur.
- **Titles left as their own chunks**: faithful to the layout, but a search for "자기주식 소각현황" then finds a 15-character chunk instead of the table.
- **Overlap between text chunks**: common in RAG; left out because chunks follow section and paragraph boundaries. Revisit if the eval shows answers cut at chunk edges.

## Consequences
- Samsung FY2025: 1,216 chunks; 67 are under 40 characters (mostly genuinely tiny tables or "해당사항 없습니다."). One chunk is over its limit: a single 2,935-character row.
- Only the first markdown header row repeats when a table is split; a two-row merged header keeps its second row only in the first piece.
- ADR 0006 said very wide tables would be tidied while chunking; that is not done. Revisit only if the eval shows wide tables hurting retrieval.
- Embedding and keyword search read `header` + `content`; citations show `content` only.
