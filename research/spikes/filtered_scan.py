"""Filtered vector search on the full corpus: exact scan vs. HNSW iterative scan (task 4.7). Not
part of the app.

Search shapes, each with every development question's text (Korean and English):
- `ps`: the eval's row-2ps searches (company + period or event, one per sub-question)
- `company`: one company, every period
- `year`: one fiscal year, every company
- `none`: no filter but the snapshot (the whole corpus)

Per search, the question is embedded once (outside the timer); each scan then runs at k = 100
(hybrid search's depth) after one warm-up, and the median of 3 timed runs is kept. Recorded: the
slice size (chunks with a vector that pass the filters), rows returned, milliseconds, and the HNSW
top 50's overlap with the exact top 50 (the exact scan is the reference). Also the plan's scan node
for one search of each shape.

Each scan runs through `vector._fetch` (the production statement and settings) without
`search_vector`'s exact fallback, so a short HNSW result shows as short (`hnsw_short`, the times
the fallback would fire) instead of being redone, and HNSW times never include an exact rerun.
Rerun it on the hosted database at step 7 (ADR 0039).

    uv run --group embed python -m research.spikes.filtered_scan
"""

from __future__ import annotations

import json
import time
from dataclasses import replace
from pathlib import Path
from statistics import median, quantiles

from psycopg import sql

from backend.ingest import store
from backend.search import embed
from backend.search.embed import ACTIVE, halfvec_literal
from backend.search.keyword import SearchFilters, build_filters
from backend.search.vector import _fetch, _query
from evals.run import TESTSET_PATH, CachedEmbedder, search_text, split_filters
from evals.snapshot import load_snapshot
from evals.testset import load_testset

OUT = Path(__file__).with_name("filtered_scan_results.json")
K = 100
POOL = 50
RUNS = 3


def _statement(filters, vector, scan, prefix=""):
    where, params = build_filters(filters)
    params |= {"q": halfvec_literal(vector), "k": K}
    return sql.SQL(prefix) + _query(scan, where, ACTIVE), params


def timed(conn, filters, vector, scan):
    """Median milliseconds over RUNS after a warm-up, and the chunk ids of the last run, best first.
    No fallback: the HNSW scan's own rows."""
    statement, params = _statement(filters, vector, scan)
    _fetch(conn, scan, statement, params)  # warm-up
    times, rows = [], []
    for _ in range(RUNS):
        start = time.perf_counter()
        rows = _fetch(conn, scan, statement, params)
        times.append((time.perf_counter() - start) * 1000)
    return median(times), [r[0] for r in rows]


def slice_size(conn, filters):
    where, params = build_filters(filters)
    statement = (
        sql.SQL(
            "select count(*) from public.chunk_embeddings e join public.chunks c on c.id = e.chunk_id"
            " join public.filings f on f.rcept_no = c.rcept_no"
            " where e.model_id = {m} and e.variant = {v} and "
        ).format(m=sql.Literal(ACTIVE.model_id), v=sql.Literal(ACTIVE.variant))
        + where
    )
    return conn.execute(statement, params).fetchone()[0]


def plan(conn, filters, vector, scan):
    """The plan's scan nodes, under the same settings as the search (all three HNSW settings)."""
    statement, params = _statement(filters, vector, scan, "explain (analyze, buffers off, timing off) ")
    rows = _fetch(conn, scan, statement, params)
    return [r[0] for r in rows if "Scan" in r[0] or "Execution" in r[0]]


def searches(questions, snapshot):
    base = SearchFilters(rcept_nos=snapshot.rcept_nos)
    out = []
    for q in questions:
        if not q.sources:
            continue
        text = search_text(q)
        groups = split_filters(q, snapshot, periods=True)
        for filters, _ in groups:
            out.append(("ps", q.id, text, filters))
        first = groups[0][0]
        out.append(("company", q.id, text, replace(base, corp_codes=first.corp_codes)))
        year = first.fiscal_years or (2025,)
        out.append(("year", q.id, text, replace(base, fiscal_years=year)))
        out.append(("none", q.id, text, base))
    return out


def summary(rows):
    def stats(values):
        values = sorted(values)
        p95 = quantiles(values, n=20, method="inclusive")[-1] if len(values) > 1 else values[0]
        return {"median": round(median(values), 1), "p95": round(p95, 1), "max": round(values[-1], 1)}

    out = {}
    for shape in ("ps", "company", "year", "none"):
        group = [r for r in rows if r["shape"] == shape]
        out[shape] = {
            "n": len(group),
            "slice_median": median(r["slice"] for r in group),
            "slice_min": min(r["slice"] for r in group),
            "exact_ms": stats([r["exact_ms"] for r in group]),
            "hnsw_ms": stats([r["hnsw_ms"] for r in group]),
            "hnsw_short": sum(r["hnsw_rows"] < min(K, r["slice"]) for r in group),
            "exact_short": sum(r["exact_rows"] < min(K, r["slice"]) for r in group),
            "overlap_at_50_mean": round(sum(r["overlap50"] for r in group) / len(group), 3),
            "overlap_at_50_min": min(r["overlap50"] for r in group),
        }
    return out


def main():
    snapshot = load_snapshot()
    questions = [q for q in load_testset(TESTSET_PATH) if q.set == "development"]
    embedder = CachedEmbedder(lambda: embed.load_embedder(ACTIVE))
    rows, plans = [], {}
    with store.connect() as conn:
        for shape, qid, text, filters in searches(questions, snapshot):
            vector = embedder.embed([text])[0]
            size = slice_size(conn, filters)
            exact_ms, exact = timed(conn, filters, vector, "exact")
            hnsw_ms, hnsw = timed(conn, filters, vector, "hnsw")
            ref = set(exact[:POOL])
            overlap = len(ref & set(hnsw[:POOL])) / len(ref) if ref else 1.0
            rows.append(
                {
                    "shape": shape,
                    "id": qid,
                    "slice": size,
                    "exact_ms": round(exact_ms, 1),
                    "hnsw_ms": round(hnsw_ms, 1),
                    "exact_rows": len(exact),
                    "hnsw_rows": len(hnsw),
                    "overlap50": round(overlap, 3),
                }
            )
            if shape not in plans:
                plans[shape] = {s: plan(conn, filters, vector, s) for s in ("exact", "hnsw")}
    result = {"k": K, "runs": RUNS, "summary": summary(rows), "plans": plans, "searches": rows}
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"summary": result["summary"], "plans": plans}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
