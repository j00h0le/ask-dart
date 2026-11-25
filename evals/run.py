"""Run the retrieval eval: search every question on the corpus snapshot, score passage recall@k by
quote containment, and save a dated result to `evals/results/` (SPEC §12.3, §12.5).

    uv run python -m evals.run                       # development set, evals/testset.jsonl
    uv run python -m evals.run --set held_out        # only at the step 7 and step 9 runs (ADR 0020)
    uv run python -m evals.run --testset evals/sample_questions.jsonl

Each question is searched as written; a follow-up is searched with its earlier user turns in
front. Search is limited to the snapshot's filings and the question's expected companies
(perfect query understanding, so the layer table measures search alone). English duplicates
are summarised separately from the Korean questions. Compare two runs with `evals.compare`.

The result records what produced it: git commit (and whether the tree had uncommitted changes),
test set and snapshot hashes, corpus size, and the search settings.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import psycopg

from backend.ingest import store
from backend.ingest.dart_client import REPO_ROOT
from backend.search import keyword
from backend.search.keyword import SearchFilters
from evals.scoring import Retrieved, question_ranks, recall_at_k, summarise_by_type
from evals.snapshot import SNAPSHOT_PATH, Snapshot, load_snapshot, missing_filings
from evals.testset import Question, load_testset

TESTSET_PATH = REPO_ROOT / "evals" / "testset.jsonl"
RESULTS_DIR = REPO_ROOT / "evals" / "results"
K_VALUES = (5, 10, 20)

Search = Callable[[str, SearchFilters, int], Sequence[Retrieved]]


def search_text(question: Question) -> str:
    """What gets searched: the question, after any earlier user turns (follow-ups)."""
    return " ".join([t.text for t in question.turns if t.role == "user"] + [question.question])


def filters_for(question: Question, snapshot: Snapshot) -> SearchFilters:
    """The snapshot's filings, narrowed to the expected companies that are in it (an uncovered
    company in a partial question narrows nothing)."""
    codes = snapshot.corp_codes
    return SearchFilters(
        rcept_nos=snapshot.rcept_nos,
        corp_codes=tuple(codes[c] for c in question.query.companies if c in codes),
    )


def score_questions(
    questions: Sequence[Question], snapshot: Snapshot, search: Search, k_values: Sequence[int] = K_VALUES
) -> list[dict]:
    """One record per question: each source's rank, recall at each k, the top chunks, latency."""
    records = []
    for q in questions:
        start = time.monotonic()
        retrieved = search(search_text(q), filters_for(q, snapshot), max(k_values)) if q.sources else []
        ms = round((time.monotonic() - start) * 1000, 1)
        ranks = question_ranks(q, retrieved)
        records.append(
            {
                "id": q.id,
                "type": q.type,
                "language": q.language,
                "title_overlap": q.title_overlap,
                "tags": sorted(q.tags),
                "sources": len(q.sources),
                "ranks": ranks,
                "recall": {str(k): recall_at_k(ranks, k) for k in k_values},
                "top": [f"{r.rcept_no}#{r.chunk_index}" for r in retrieved[:5]],
                "ms": ms,
            }
        )
    return records


def summaries(records: Sequence[dict], k_values: Sequence[int] = K_VALUES) -> dict:
    """Recall@k per type and overall, Korean questions and English duplicates apart."""
    out = {}
    for language in ("ko", "en"):
        group = [r for r in records if r["language"] == language]
        out[language] = {
            str(k): {
                t: asdict(s)
                for t, s in summarise_by_type((r["type"], r["recall"][str(k)]) for r in group).items()
            }
            for k in k_values
        }
    return out


def _shown(path: Path) -> str:
    path = path.resolve()
    return str(path.relative_to(REPO_ROOT)) if path.is_relative_to(REPO_ROOT) else str(path)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_state() -> dict:
    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], capture_output=True, text=True, cwd=REPO_ROOT, check=True
        ).stdout

    return {"commit": git("rev-parse", "HEAD").strip(), "dirty": bool(git("status", "--porcelain").strip())}


def corpus_size(conn: psycopg.Connection, snapshot: Snapshot) -> dict:
    """Chunks in the snapshot, and in the whole store: BM25 word statistics count the whole store,
    so a later ingest can shift keyword scores slightly even on the same snapshot."""
    in_snapshot = conn.execute(
        "select count(*) from public.chunks where rcept_no = any(%s)", (list(snapshot.rcept_nos),)
    ).fetchone()[0]
    stored = conn.execute("select n from public.keyword_corpus").fetchone()[0]
    return {"snapshot_chunks": in_snapshot, "stored_chunks_for_bm25": stored}


def keyword_settings() -> dict:
    return {
        "layer": "keyword",
        "bm25": {"k1": keyword.K1, "b": keyword.B},
        "filters": "snapshot filings + expected companies",
        "follow_up_query": "earlier user turns + question",
        "quote_match": "same filing, whitespace collapsed, may span two consecutive chunks",
        "k": list(K_VALUES),
        "embedding_model": None,
        "reranker": None,
    }


def print_table(result: dict) -> None:
    ko = result["summary"]["ko"]
    print(f"{'type':<22}{'n':>4}" + "".join(f"{'R@' + k:>18}" for k in ko))
    first = next(iter(ko.values()))
    for qtype, s in first.items():
        cells = "".join(
            f"{ko[k][qtype]['mean']:>7.2f} [{ko[k][qtype]['ci_low']:.2f}–{ko[k][qtype]['ci_high']:.2f}]"
            for k in ko
        )
        print(f"{qtype:<22}{s['n']:>4}{cells}")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.run", description=__doc__.split("\n")[0])
    parser.add_argument("--set", choices=["development", "held_out", "all"], default="development")
    parser.add_argument("--testset", type=Path, default=TESTSET_PATH)
    parser.add_argument("--out", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)

    questions = [q for q in load_testset(args.testset) if args.set in ("all", q.set)]
    if not questions:
        print(f"No {args.set} questions in {args.testset}", file=sys.stderr)
        return 1
    snapshot = load_snapshot()
    with store.connect() as conn:
        if missing := missing_filings(conn, snapshot):
            print(f"{len(missing)} snapshot filings are not stored, e.g. {missing[:3]}", file=sys.stderr)
            return 1

        def search(query: str, filters: SearchFilters, k: int) -> list[keyword.Hit]:
            return keyword.search_keyword(conn, query, filters, k)

        records = score_questions(questions, snapshot, search)
        corpus = corpus_size(conn, snapshot)

    created = datetime.now().astimezone()
    result = {
        "created_at": created.isoformat(timespec="seconds"),
        "set": args.set,
        "git": git_state(),
        "testset": {"path": _shown(args.testset), "sha256": _sha256(args.testset)},
        "snapshot": {
            "as_of": snapshot.as_of.isoformat(),
            "filings": len(snapshot.filings),
            "sha256": _sha256(SNAPSHOT_PATH),
        },
        "corpus": corpus,
        "settings": keyword_settings(),
        "summary": summaries(records),
        "questions": records,
    }
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"{created:%Y-%m-%dT%H%M%S}_keyword_{args.set}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print_table(result)
    print(f"\nSaved {_shown(path)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
