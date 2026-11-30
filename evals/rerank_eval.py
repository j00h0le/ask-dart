"""The reranker's side of the retrieval eval (tasks 5.2-5.4), used by `evals.run --rerank`.

`Reorder` reranks each search's pool (eval-only retries, so every search is really reranked, with
first-try fallbacks counted as the request path would see them) and keeps each call's timing,
fallback and scores; `expected_scores` turns one search's scores into what the result file saves;
`cutoff_report` sets the provisional score cutoff from them (ADR 0041 decision 5) and `print_cutoff`
prints it.
"""

from __future__ import annotations

import math
import statistics
import time
from collections import Counter
from collections.abc import Callable, Sequence

from backend.search import rerank
from evals.scoring import Retrieved

RETRY_WAIT_S = 5.0  # eval only: first wait before retrying a failed rerank call, doubling each time
EVAL_RERANK_RETRIES = (
    3  # --rerank-retries default (task 5.3, owner); on top of the request path's one (ADR 0048)
)


def _error_type(out: rerank.Reranked) -> str | None:
    return out.error.split(":", 1)[0] if out.error else None


class Reorder:
    """Reranks the top `depth` of each search's pool against the question text; the rest of the pool
    follows in its own order, so recall is scored before any cutoff and R@100 stays the pool's.
    A call that falls back is retried up to `retries` times after a doubling wait (eval only, so
    every search is really reranked; the first try's fallbacks are counted as the request path would
    see them). Keeps each search's milliseconds (the last try), fallback flags, served model, tokens
    and scores (aligned with the reranked head; None on a fallback)."""

    def __init__(
        self,
        reranker: rerank.Reranker,
        depth: int,
        retries: int = 0,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.reranker = reranker
        self.depth = depth
        self.retries = retries
        self._sleep = sleep
        self.calls: list[dict] = []

    def __call__(self, query: str, pool: Sequence[Retrieved]) -> list[Retrieved]:
        out = first = rerank.rerank(query, pool[: self.depth], k=self.depth, reranker=self.reranker)
        for attempt in range(self.retries):
            if not out.fallback:
                break
            self._sleep(RETRY_WAIT_S * 2**attempt)
            out = rerank.rerank(query, pool[: self.depth], k=self.depth, reranker=self.reranker)
        self.calls.append(
            {
                "ms": out.ms,
                "fallback": out.fallback,
                "error_type": _error_type(out),
                "first_try_fallback": first.fallback,
                "first_try_error_type": _error_type(first),
                "retried": first.retried,  # the request path's own retry served or failed the first try
                "model": out.model,
                "total_tokens": out.total_tokens,
                "scores": [r.score for r in out.hits],
            }
        )
        return [r.hit for r in out.hits] + list(pool[self.depth :])

    def settings(self) -> dict:
        return rerank.settings(self.reranker, self.depth) | {
            "eval_retries": self.retries,
            "served_models": sorted({c["model"] for c in self.calls if c["model"]}),
            "total_tokens": sum(c["total_tokens"] or 0 for c in self.calls),
            "calls": len(self.calls),
            "request_path_retries": sum(c["retried"] for c in self.calls),
            "first_try_fallbacks": sum(c["first_try_fallback"] for c in self.calls),
            "first_try_errors": dict(
                Counter(c["first_try_error_type"] for c in self.calls if c["first_try_fallback"])
            ),
            "fallbacks": sum(c["fallback"] for c in self.calls),
            "fallback_errors": dict(Counter(c["error_type"] for c in self.calls if c["fallback"])),
        }


def expected_scores(scores: Sequence[float | None], fallback: bool, ranks: Sequence[int | None]) -> dict:
    """One search's rerank scores (task 5.4): each expected source's rank and the score at that rank
    (None past the reranked depth or not found; for a quote split over two chunks, the rank and score
    of the later one), the top 5 scores, and whether the call fell back (then nothing is scored)."""
    return {
        "ranks": list(ranks),
        "expected": [scores[r - 1] if r is not None and r <= len(scores) else None for r in ranks],
        "top5": list(scores[:5]),
        "fallback": fallback,
    }


CUTOFF_KEEP = 0.95  # ADR 0041 decision 5
CUTOFF_TOP_K = 5  # step 6a reads the reranked top 5 (SPEC §3's default k); the cutoff splits those
CUTOFF_NOTE = (
    "tied to the reranker instruction (ADR 0043): changing it shifts scores; step 6a's probe set"
    " sets the final value and the refusal side"
)


def _percentile(values: Sequence[float], p: float) -> float:
    """Nearest-rank percentile of sorted `values`."""
    return values[max(0, math.ceil(p / 100 * len(values)) - 1)]


def _in_top(search: dict, k: int) -> list[float]:
    """The scores of a search's expected sources ranked within the top k."""
    return [x for r, x in zip(search["ranks"], search["expected"], strict=True) if r is not None and r <= k]


def _top_max(search: dict) -> float:
    return max((x for x in search["top5"] if x is not None), default=float("-inf"))


def round_down(x: float, places: int = 4) -> float:
    """`x` rounded down to `places`, never above `x` (floating point can round x * 10**places up)."""
    step = 10**places
    out = math.floor(x * step) / step
    return out if out <= x else round(out - 1 / step, places)


def cutoff_report(records: Sequence[dict], keep: float = CUTOFF_KEEP, k: int = CUTOFF_TOP_K) -> dict | None:
    """The provisional cutoff per language (task 5.4, ADR 0041 decision 5). Each search is a
    sub-question; fallback searches are left out (unscored). Only a sub-question with an expected
    source in the top k can lose it to the cutoff: one whose sources never reached the reranker is a
    recall miss, one whose best source ranks below k is lost by k; both are counted apart. The cutoff
    is the highest that keeps an expected source for `keep` of the sub-questions in the top k (their
    best expected score each). Also reported: how many may fall below it, the share of all scored
    sub-questions it keeps, how many keep every expected source (the answer-not-partial view), the
    evidence check's view (searches with no top-k passage clearing it; searches passing only on
    passages that hold no expected source), the scores' spread, and the top-k passages it would drop.
    The Korean value is the row's cutoff, rounded down to 4 places. None for a run without a rerank."""
    if not any("rerank_scores" in r for r in records):
        return None
    out: dict = {"keep": keep, "top_k": k, "provisional": CUTOFF_NOTE}
    for language in ("ko", "en"):
        searches = [s for r in records if r["language"] == language for s in r.get("rerank_scores", [])]
        out[language] = _language_cutoff(searches, keep, k)
    ko_cutoff = (out["ko"] or {}).get("cutoff")
    out["row_cutoff"] = round_down(ko_cutoff) if ko_cutoff is not None else None
    out["no_source_questions"] = [r["id"] for r in records if not r["sources"]]
    return out


def _language_cutoff(searches: Sequence[dict], keep: float, k: int) -> dict | None:
    """`cutoff_report`'s numbers for one language's searches; None when every search fell back."""
    live = [s for s in searches if not s["fallback"]]
    if not live:
        return None
    in_top = [_in_top(s, k) for s in live]  # each search's expected-source scores within the top k
    in_depth = sum(1 for s in live if any(x is not None for x in s["expected"]))
    best = sorted(max(top) for top in in_top if top)
    cutoff = rerank.provisional_cutoff(best, keep) if best else None

    def clears(score: float) -> bool:
        return cutoff is not None and score >= cutoff

    kept = sum(1 for b in best if clears(b))
    top5 = [x for s in live for x in s["top5"] if x is not None]
    return {
        "sub_questions": len(live),
        "fallbacks_left_out": len(searches) - len(live),
        "outside_depth": len(live) - in_depth,
        "past_top_k": in_depth - len(best),
        "in_top_k": len(best),
        "cutoff": cutoff,
        "kept": kept,
        "allowed_below": len(best) - rerank.kept_needed(len(best), keep) if best else 0,
        "kept_of_answerable": round(kept / len(live), 4),
        "evidence_check": {
            "fails": sum(1 for s in live if cutoff is not None and not clears(_top_max(s))),
            "passes_without_evidence": sum(
                1
                for s, top in zip(live, in_top, strict=True)
                if clears(_top_max(s)) and not any(map(clears, top))
            ),
        },
        "all_sources_kept": sum(
            1
            for s, top in zip(live, in_top, strict=True)
            if top and len(top) == len(s["ranks"]) and all(map(clears, top))
        ),
        "best_expected": {
            "min": best[0],
            "p5": _percentile(best, 5),
            "p10": _percentile(best, 10),
            "p25": _percentile(best, 25),
            "median": statistics.median(best),
            "max": best[-1],
        }
        if best
        else None,
        "top5_below_cutoff": {
            "passages": len(top5),
            "below": sum(1 for x in top5 if cutoff is not None and not clears(x)),
        },
    }


def print_cutoff(report: dict) -> None:
    for language in ("ko", "en"):
        if not (row := report[language]):
            continue
        counts = (
            f"{row['outside_depth']} with no expected source reranked, {row['past_top_k']} with it below"
            f" the top {report['top_k']}, {row['fallbacks_left_out']} fallbacks left out"
        )
        if row["cutoff"] is None:
            print(
                f"Provisional cutoff ({language}): not set ({row['in_top_k']} of {row['sub_questions']}"
                f" sub-questions have an expected source in the top {report['top_k']}); {counts}"
            )
            continue
        spread = row["best_expected"]
        print(
            f"Provisional cutoff ({language}, {report['keep']:.0%} of {row['in_top_k']} sub-questions with an"
            f" expected source in the top {report['top_k']}): {row['cutoff']}; kept {row['kept']}"
            f" ({row['allowed_below']} may fall below; {row['kept_of_answerable']:.0%} of all scored"
            f" sub-questions), every expected source kept {row['all_sources_kept']};"
            f" evidence check: {row['evidence_check']['fails']} with no top-{report['top_k']} passage"
            f" clearing it, {row['evidence_check']['passes_without_evidence']} pass on other passages only;"
            f" {counts}; best expected score min {spread['min']:.4f}, p5 {spread['p5']:.4f},"
            f" median {spread['median']:.4f}; top-5 passages below it {row['top5_below_cutoff']['below']}"
            f" of {row['top5_below_cutoff']['passages']}"
        )
    print(f"Row cutoff (Korean, rounded down; provisional, {report['provisional']}): {report['row_cutoff']}")
    print(f"No-source questions (not searched, description only): {', '.join(report['no_source_questions'])}")
