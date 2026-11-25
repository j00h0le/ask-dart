# ADR 0006: Merged table cells are laid out on a grid, with their text repeated

Date: 2026-11-23 · Status: accepted (build step 1) · Long merged cells amended by ADR 0026

## Context
DART tables use `ROWSPAN`/`COLSPAN`. Ignoring them shifted numbers into the wrong year columns: Samsung's revenue total landed two columns left of its header.

## Decision
Place cells on a grid; a merged cell's text is repeated in every position it covers.

## Alternatives
- Leave the covered positions blank: alignment is right, but rows lose their labels (a "DX 부문" row group would show the label only once).

## Consequences
- Every number keeps its row and column labels, which keyword search, chunking and the LLM rely on.
- Very wide tables (one header spans 40 columns) repeat a lot of header text; tidy this when chunking in step 2.
