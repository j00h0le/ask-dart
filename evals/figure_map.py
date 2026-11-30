"""Figure map hit rate and wrong-cell controls (task 6a.5, ADR 0049).

    uv run python -m evals.figure_map        (local stack up; no model calls)

- **Development set:** each expected `figures` entry in a money unit is looked up in the `financials`
  rows of its question's gold filings (the amount as the figure's unit prints it, or within DART's
  천원 rounding of a won figure; labels break ties; a row outside the 자본변동표 first): those are the
  figures `get_financials` would return. Each is mapped; the cited cell (row and column) is listed for
  reading by hand, and checked against the gold quotes: the cited chunk holds the gold quote showing
  the value, the gold quoted that value from another passage, or no gold quote shows it as printed.
  Counted per figure and per distinct figure (the English duplicates and repeats removed).
- **Corpus:** every amount of every filing's `financials` rows, by statement and amount kind.
- **Controls** (a wrong amount should map almost never; any map is a wrong citation):
  `nudge` moves the amount by 3 printed units (chance); `rotate` gives each figure another account's
  amount of the same filing, statement and kind (the same number in another row); `swap` gives a
  quarterly income figure its other column's amount (3개월 ↔ 누적); `prior` gives an annual figure the
  same account's amount from the company's previous annual report (the comparative column).
Results in `evals/results/<time>_figure_map.json`.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.agent.figure_map import (
    SCALES,
    SECTION,
    StatementFigure,
    TableChunk,
    figures_for_filing,
    load_statement_chunks,
    map_figure,
    normal_label,
    shown_values,
    table_scale,
)
from backend.ingest import store
from backend.llm.record import git_state
from evals.testset import Figure, Question, load_testset

EVALS = Path(__file__).parent
RESULTS_DIR = EVALS / "results"
NUDGE = 3  # printed units added by the chance control
MONEY = frozenset(SCALES)


def wilson4(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """Wilson 95% interval to 4 decimals (the corpus counts are large)."""
    if n == 0:
        return None
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)


def _rate(k: int, n: int) -> dict[str, Any]:
    return {"k": k, "n": n, "rate": round(k / n, 4) if n else None, "wilson95": wilson4(k, n)}


def _squash(text: str) -> str:
    return re.sub(r"[\s|]", "", text)


def bigrams(s: str) -> set[str]:
    return {s[i : i + 2] for i in range(len(s) - 1)}


def label_score(figure_label: str, account: str) -> float:
    a, b = bigrams(normal_label(figure_label)), bigrams(normal_label(account))
    return 2 * len(a & b) / (len(a) + len(b)) if a and b else 0.0


def backing(figure: Figure, rows: list[StatementFigure]) -> StatementFigure | None:
    """The `financials` amount a gold figure states, if any: printed value equal at the figure's unit
    (or within DART's 천원 rounding of a won figure); rows outside the 자본변동표 first, then the best
    label overlap; a printed value under 1,000 needs some label overlap."""
    if figure.unit not in MONEY or figure.value != int(figure.value):
        return None
    value = abs(int(figure.value))
    won = value * SCALES[figure.unit]
    found = [
        r for r in rows if value in shown_values(r.amount, figure.unit) or abs(abs(r.amount) - won) < 1000
    ]
    if not found:
        return None
    best = max(found, key=lambda r: (r.statement != "SCE", label_score(figure.label, r.account_name)))
    if value < 1000 and label_score(figure.label, best.account_name) == 0:
        return None
    return best


def _control_scale(chunks: list[TableChunk], f: StatementFigure) -> int:
    """The unit the figure prints in: 원 for per-share figures, else its basis's statement tables'."""
    if "주당" in f.account_name:
        return 1
    for c in chunks:
        if c.basis == f.basis and len(c.section_path) > 1 and SECTION[f.basis].match(c.section_path[1]):
            return table_scale(c.unit, c.content)
    return 1


def development(conn: Any, questions: list[Question]) -> dict[str, Any]:
    rows_cache: dict[str, list[StatementFigure]] = {}
    chunks_cache: dict[str, list[TableChunk]] = {}
    counts: Counter[str] = Counter()
    distinct: dict[tuple, bool] = {}
    details = []
    for q in questions:
        if q.set != "development" or not q.figures:
            continue
        filings = sorted({s.rcept_no for s in q.sources} | {a.rcept_no for s in q.sources for a in s.also})
        for r in filings:
            if r not in rows_cache:
                rows_cache[r] = figures_for_filing(conn, r)
                chunks_cache[r] = load_statement_chunks(conn, r)
        quotes = [_squash(s.quote) for s in q.sources]
        for fig in q.figures:
            counts["figures"] += 1
            if fig.unit not in MONEY:
                counts["excluded_not_money"] += 1
                continue
            row = backing(fig, [x for r in filings for x in rows_cache[r]])
            if row is None:
                counts["excluded_no_financials_row"] += 1
                continue
            counts["backed"] += 1
            counts["backed_sce"] += row.statement == "SCE"
            chunks = chunks_cache[row.rcept_no]
            cite = map_figure(row, chunks)
            control = map_figure(
                replace(row, amount=row.amount + NUDGE * _control_scale(chunks, row)), chunks
            )
            counts["control_mapped"] += control.mapped
            counts["mapped"] += cite.mapped
            distinct[(row.rcept_no, row.statement, row.account_name, row.kind, row.amount)] = cite.mapped
            outcome = "fallback"
            if cite.mapped:
                value = f"{abs(int(fig.value)):,}"
                content = _squash(next(c.content for c in chunks if c.chunk_index == cite.chunk_index))
                shown = [qt for qt in quotes if value in qt]
                if not shown:
                    outcome = "no_gold_quote_with_value"  # gold quoted it another way (won, a sentence)
                elif any(qt in content for qt in shown):
                    outcome = "gold_quote_in_cited_chunk"
                else:
                    outcome = "gold_quoted_elsewhere"
                counts[outcome] += 1
            details.append(
                {
                    "id": q.id,
                    "figure": fig.label,
                    "value": fig.value,
                    "unit": fig.unit,
                    "account": row.account_name,
                    "statement": row.statement,
                    "kind": row.kind,
                    "basis": row.basis,
                    "outcome": outcome,
                    "source_id": cite.source_id,
                    "shown_value": cite.shown_value,
                    "shown_unit": cite.unit,
                    "row_label": cite.row_label,
                    "column_label": cite.column_label,
                    "control_mapped": control.mapped,
                }
            )
    return {
        "figures": counts["figures"],
        "excluded_not_money": counts["excluded_not_money"],
        "excluded_no_financials_row": counts["excluded_no_financials_row"],
        "backed_by_financials": counts["backed"],
        "backed_only_by_sce": counts["backed_sce"],
        "hit_rate": _rate(counts["mapped"], counts["backed"]),
        "hit_rate_distinct": _rate(sum(distinct.values()), len(distinct)),
        "gold_quote_in_cited_chunk": counts["gold_quote_in_cited_chunk"],
        "gold_quoted_elsewhere": counts["gold_quoted_elsewhere"],
        "no_gold_quote_with_value": counts["no_gold_quote_with_value"],
        "control_nudge": _rate(counts["control_mapped"], counts["backed"]),
        "details": details,
    }


def _wrong_amounts(
    f: StatementFigure,
    chunks: list[TableChunk],
    group: list[StatementFigure],
    by_account: dict[tuple, int],
    prior: dict[tuple, int],
) -> dict[str, int]:
    """For each control, an amount the figure must not be cited with (left out when there is none)."""
    out = {"nudge": f.amount + NUDGE * _control_scale(chunks, f)}
    others = [g.amount for g in group if g.account_name != f.account_name and abs(g.amount) != abs(f.amount)]
    if others:
        out["rotate"] = others[(group.index(f) + 7) % len(others)]
    other_kind = {"ytd": "three_month", "three_month": "ytd"}.get(f.kind)
    swapped = by_account.get((f.basis, f.statement, f.account_name, other_kind)) if other_kind else None
    if swapped is not None and abs(swapped) != abs(f.amount):
        out["swap"] = swapped
    before = prior.get((f.basis, f.statement, f.account_name, f.kind))
    if before is not None and abs(before) != abs(f.amount):
        out["prior"] = before
    return out


def corpus(conn: Any) -> dict[str, Any]:
    total: Counter[str] = Counter()
    hit: Counter[str] = Counter()
    controls: dict[str, Counter[str]] = {c: Counter() for c in ("nudge", "rotate", "swap", "prior")}
    filings = conn.execute(
        "select rcept_no, corp_code, fiscal_year, period from public.filings"
        " where rcept_no in (select distinct rcept_no from public.financials) order by rcept_no"
    ).fetchall()
    annual = {(corp, year): r for r, corp, year, period in filings if period == "FY"}
    for r, corp, year, period in filings:
        chunks = load_statement_chunks(conn, r)
        figures = figures_for_filing(conn, r)
        groups: dict[tuple, list[StatementFigure]] = defaultdict(list)
        by_account: dict[tuple, int] = {}
        names = Counter((f.basis, f.statement, f.account_name, f.kind) for f in figures)
        for f in figures:
            groups[(f.basis, f.statement, f.kind)].append(f)
            if names[(f.basis, f.statement, f.account_name, f.kind)] == 1:  # twins would mix rows
                by_account[(f.basis, f.statement, f.account_name, f.kind)] = f.amount
        prior: dict[tuple, int] = {}
        if period == "FY" and (corp, year - 1) in annual:
            for f in figures_for_filing(conn, annual[(corp, year - 1)]):
                prior[(f.basis, f.statement, f.account_name, f.kind)] = f.amount
        for f in figures:
            key = f"{f.statement}/{f.kind}"
            total[key] += 1
            hit[key] += map_figure(f, chunks).mapped
            if f.statement == "SCE":
                continue
            group = groups[(f.basis, f.statement, f.kind)]
            for name, amount in _wrong_amounts(f, chunks, group, by_account, prior).items():
                controls[name][key + "/n"] += 1
                controls[name][key] += map_figure(replace(f, amount=amount), chunks).mapped
    flows = [k for k in total if not k.startswith("SCE")]
    out: dict[str, Any] = {
        "filings": len(filings),
        "by_statement": {k: {"n": total[k], "mapped": hit[k]} for k in sorted(total)},
        "hit_rate_without_sce": _rate(sum(hit[k] for k in flows), sum(total[k] for k in flows)),
    }
    for name, c in controls.items():
        out[f"control_{name}"] = _rate(sum(c[k] for k in flows), sum(c[k + "/n"] for k in flows))
    return out


def main() -> None:
    questions = load_testset(EVALS / "testset.jsonl")
    with store.connect() as conn:
        result = {"git": git_state(), "development": development(conn, questions), "corpus": corpus(conn)}
    RESULTS_DIR.mkdir(exist_ok=True)
    path = RESULTS_DIR / f"{datetime.now():%Y-%m-%dT%H%M%S}_figure_map.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps({k: v for k, v in result["development"].items() if k != "details"}, ensure_ascii=False))
    print(json.dumps(result["corpus"], ensure_ascii=False, indent=1))
    print(f"saved {path.relative_to(EVALS.parent)}")


if __name__ == "__main__":
    main()
