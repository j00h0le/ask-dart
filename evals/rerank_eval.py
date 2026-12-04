"""The reranker's side of the retrieval eval (tasks 5.2-5.4), used by `evals.run --rerank`.

`Reorder` reranks each search's pool (eval-only retries, so every search is really reranked, with
first-try fallbacks counted as the request path would see them) and keeps each call's timing,
fallback and scores; `expected_scores` turns one search's scores into what the result file saves;
`cutoff_report` sets the provisional score cutoff from them (ADR 0041 decision 5) and `print_cutoff`
prints it. `final_cutoff` is ADR 0055's rule; `main` applies it to two `evals.run` results (pipeline
mode) or, with `--agent`, to two agent-mode answer runs, whose searches `agent_scores` records (task 6b.9,
ADR 0055 decision 8).

**Agent mode's searches** are the research loop's own: its model's queries, reranked against the loop's
question, as many per target as the loop made (evidence retries included). Each is one unit, scored on
its top 5 only (the passages kept and dropped by the cutoff; a search keeps nothing past rank 5), so a
gold source past rank 5 counts as "not reranked" here. Gold sources are expected in a search when its
target covers their filing (`evals.resolved.covers`), as in the pipeline's resolved runs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.search import rerank
from evals.scoring import Retrieved, source_rank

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
        searches = [
            s
            for r in records
            if r["language"] == language and r["sources"]
            for s in r.get("rerank_scores", [])
        ]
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


MIN_PAIRS = 8  # English duplicate searches needed for the paired offset (ADR 0055 decision 4)
MARGIN = 0.001  # under the percentile value: about 5x Voyage's run-to-run movement (ADR 0055 decision 3)
REFUSAL_SHARE = 0.05  # answerable questions the cutoff alone may leave with nothing (ADR 0055 decision 5)
MIN_BOUND_QUESTIONS = 20  # under this, 5% allows no question: the bound is reported, not applied
UNDERSTAND_RUN = "evals/results/2026-11-30T152750_understand_development-probe.json"  # ADR 0055 decision 1
UNDERSTAND_SHA256 = "759eda74a3b3956bb27e9b75c0fe662e2c76f8c6b5bc303f120b6c993b200cec"


def _language(record: dict) -> str:
    """The language of the text the record's searches were reranked against (ADR 0055 decision 2)."""
    return record.get("rerank_language") or record["language"]


def _live(record: dict) -> list[dict]:
    return [s for s in record.get("rerank_scores", []) if not s["fallback"]]


def _check_tuning_only(records: Sequence[dict]) -> None:
    for r in records:
        if r.get("split") == "judging":
            raise ValueError(f"{r['id']}: the judging half is never tuned on (ADR 0047, 0055)")
        if r.get("set") == "held_out":
            raise ValueError(f"{r['id']}: the held_out set is never tuned on (ADR 0020, 0055)")


def _units(records: Sequence[dict], keep: float, k: int) -> dict:
    """One language's answerable side: searches with an expected source in the top k (their best
    expected score each, with the question id), the percentile value less the margin, and the
    counts kept apart."""
    searches = [(r["id"], s) for r in records for s in r.get("rerank_scores", []) if s["ranks"]]
    live = [(i, s) for i, s in searches if not s["fallback"]]
    best = sorted((max(top), i) for i, s in live if (top := _in_top(s, k)))
    in_depth = sum(1 for _, s in live if any(x is not None for x in s["expected"]))
    value = rerank.provisional_cutoff([b for b, _ in best], keep) if best else None
    return {
        "units": len(best),
        "past_top_k": in_depth - len(best),
        "outside_depth": len(live) - in_depth,
        "fallbacks_left_out": len(searches) - len(live),
        "percentile_value": value,
        "cutoff": round_down(value - MARGIN) if value is not None else None,
        "best": best,
    }


def paired_offset(records: Sequence[dict], k: int = CUTOFF_TOP_K) -> tuple[float | None, int, list[str]]:
    """The median gap (Korean − English) in best expected score within the top k, search by search,
    between each English duplicate and its Korean original, over searches with the same target (in a
    resolved run each search records its company, period and basis; without targets, the same
    number of searches in order) where both have an expected source in the top k. Returns the gap,
    the number of pairs and the English duplicates that gave none (Korean reranked text included)."""
    by_id = {r["id"]: r for r in records}
    gaps, unpaired = [], []
    for r in records:
        if r["language"] != "en" or not (original := by_id.get(r.get("duplicate_of") or "")):
            continue
        before = len(gaps)
        en, ko = r.get("rerank_scores", []), original.get("rerank_scores", [])
        if _language(r) == "en" and _language(original) == "ko":
            if all("target" in x for x in (*en, *ko)):
                by_target = {o["target"]: o for o in ko}
                matched = [(e, by_target[e["target"]]) for e in en if e["target"] in by_target]
            else:
                matched = list(zip(en, ko, strict=True)) if len(en) == len(ko) else []
            for e, o in matched:
                if e["fallback"] or o["fallback"]:
                    continue
                if (te := _in_top(e, k)) and (to := _in_top(o, k)):
                    gaps.append(max(to) - max(te))
        if len(gaps) == before:
            unpaired.append(r["id"])
    return (statistics.median(gaps) if gaps else None), len(gaps), unpaired


def _cutoff_refusals(records: Sequence[dict]) -> tuple[list[tuple[float, str]], list[str]]:
    """Each answerable question's best top-k score over its searches, with its id, for questions the
    cutoff alone could leave with nothing (every search live; a fallback search keeps its passages);
    and apart, the questions whose searches found no passage at all (resolution or recall, not the
    cutoff)."""
    out, empty = [], []
    for r in records:
        searches = r.get("rerank_scores", [])
        if not r["sources"] or not searches or any(s["fallback"] for s in searches):
            continue
        top = max(_top_max(s) for s in searches)
        if top == float("-inf"):
            empty.append(r["id"])
        else:
            out.append((top, r["id"]))
    return sorted(out), empty


def _bound_refusals(cutoff: float, tops: Sequence[tuple[float, str]], share: float) -> tuple[float, bool]:
    """Lower `cutoff` until at most `share` of the questions have no passage clearing it; not applied
    under MIN_BOUND_QUESTIONS questions, where the share rounds down to none."""
    allowed = math.floor(share * len(tops))
    if len(tops) < MIN_BOUND_QUESTIONS or sum(1 for t, _ in tops if t < cutoff) <= allowed:
        return cutoff, False
    return min(cutoff, round_down(tops[allowed][0] - MARGIN)), True


def final_cutoff(
    records: Sequence[dict],
    keep: float = CUTOFF_KEEP,
    k: int = CUTOFF_TOP_K,
    min_pairs: int = MIN_PAIRS,
    refusal_share: float = REFUSAL_SHARE,
) -> dict:
    """ADR 0055's rule over the development set and the probes' tuning half, taken together (refuses
    anything else). Languages are those of the reranked text.
    Korean: the highest score keeping an expected source for `keep` of the Korean searches with one
    in the top k, less MARGIN, rounded down; then lowered, if needed, so the cutoff alone leaves at
    most `refusal_share` of the answerable questions with no passage. English: the same value if it
    keeps `keep` of the English searches, else the lower of (Korean − median paired gap, needing
    `min_pairs` pairs) and English's own value, bounded the same way, never above the Korean one.
    Floor (6b's evidence check): the lowest Korean unit less MARGIN, English shifted by the gap
    between the cutoffs. The refusal side (searches covering no source in questions expected to be
    refused or partial) is only read."""
    _check_tuning_only(records)
    by_language = {lang: [r for r in records if _language(r) == lang] for lang in ("ko", "en")}
    ko = _units(by_language["ko"], keep, k)
    if ko["cutoff"] is None:
        raise ValueError("no Korean search with an expected source in the top k to set the cutoff on")
    en = _units(by_language["en"], keep, k)
    (ko_tops, ko_empty), (en_tops, en_empty) = (_cutoff_refusals(by_language[lang]) for lang in ("ko", "en"))
    ko["cutoff"], ko["lowered_for_refusals"] = _bound_refusals(ko["cutoff"], ko_tops, refusal_share)
    kept_by_ko = sum(1 for b, _ in en["best"] if b >= ko["cutoff"])
    one_value = not en["best"] or kept_by_ko >= rerank.kept_needed(len(en["best"]), keep)
    offset, n_pairs, unpaired = paired_offset(records, k)
    en |= {
        "own_value": en["cutoff"],
        "kept_by_korean_value": kept_by_ko,
        "pairs": n_pairs,
        "unpaired_duplicates": unpaired,
        "offset": offset,
    }
    if one_value:
        en |= {"cutoff": ko["cutoff"], "by": "one value"}
    else:
        candidates = {"own value": en["cutoff"]}
        if n_pairs >= min_pairs and offset is not None:
            candidates["paired offset"] = round_down(ko["cutoff"] - offset)
        by = min(candidates, key=candidates.__getitem__)
        en |= {"cutoff": min(ko["cutoff"], candidates[by]), "by": by}
    en["cutoff"], en["lowered_for_refusals"] = _bound_refusals(en["cutoff"], en_tops, refusal_share)
    en["cutoff"] = min(en["cutoff"], ko["cutoff"])
    ko["floor"] = min(ko["cutoff"], round_down(ko["best"][0][0] - MARGIN))
    # all three are 4-place values, so round() only clears float noise here
    en["floor"] = min(en["cutoff"], round(ko["floor"] - (ko["cutoff"] - en["cutoff"]), 4))
    cutoffs = {"ko": ko["cutoff"], "en": en["cutoff"]}
    for lang, side, tops, empty in (("ko", ko, ko_tops, ko_empty), ("en", en, en_tops, en_empty)):
        best = side.pop("best")
        side["kept"] = sum(1 for b, _ in best if b >= cutoffs[lang])
        side["lost"] = [{"id": i, "score": b} for b, i in best if b < cutoffs[lang]]
        side["questions"] = len(tops)
        side["bound_applies"] = len(tops) >= MIN_BOUND_QUESTIONS
        side["cutoff_refusals"] = [i for t, i in tops if t < cutoffs[lang]]
        side["no_passages"] = empty
    refusal_side = [
        {
            "id": r["id"],
            "language": _language(r),
            "top": _top_max(s),
            "clears": _top_max(s) >= cutoffs[_language(r)],
        }
        for r in records
        if r.get("outcome") in ("refuse", "partial")
        for s in _live(r)
        if not s["ranks"]
    ]
    return {
        "rule": "ADR 0055",
        "keep": keep,
        "top_k": k,
        "margin": MARGIN,
        "refusal_share": refusal_share,
        "understand_run": UNDERSTAND_RUN,
        "one_value": one_value,
        "ko": ko,
        "en": en,
        "refusal_side": refusal_side,
        "refusal_cleared": sum(x["clears"] for x in refusal_side),
        "fallback_searches": sum(s["fallback"] for r in records for s in r.get("rerank_scores", [])),
        "searches": sum(len(r.get("rerank_scores", [])) for r in records),
    }


def agent_scores(question: Any, results: Sequence[Any], snapshot: Any) -> list[dict]:
    """One record per agent search (`retrieve.SearchResult`; section reads skipped), in `expected_scores`'
    form: the ranks and scores of the gold sources its target covers, within its top 5, its top-5 scores
    and its target."""
    from evals.resolved import covers
    from evals.run import target_key

    by_receipt = {f.rcept_no: f for f in snapshot.filings}
    out = []
    for r in results:
        if r.read:  # a section read whole (task 6b.12): no search, no scores to set a cutoff on
            continue
        top = sorted((*r.passages, *r.dropped), key=lambda p: p.rank)[:CUTOFF_TOP_K]
        hits = [p.hit for p in top]
        covered = [
            s
            for s in question.sources
            if s.rcept_no in by_receipt and covers(r.target, by_receipt[s.rcept_no])
        ]
        ranks = [source_rank(s, hits) for s in covered]
        scores = [p.rerank_score for p in top]
        out.append(expected_scores(scores, r.fallback, ranks) | {"target": target_key(r.target.filters())})
    return out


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


RESULTS_DIR = Path(__file__).resolve().parent / "results"


def _run_problem(name: str, data: dict, want_set: str, want_half: str | None) -> str | None:
    """Why a saved `evals.run` result can't feed ADR 0055's rule, or None."""
    settings = data.get("settings") or {}
    if data.get("set") != want_set or data.get("half") != want_half:
        return f"{name} must be a --set {want_set}{f' --half {want_half}' if want_half else ''} run"
    if not settings.get("resolved"):
        return f"{name} must search with the understand run's filters (--resolved)"
    if settings["resolved"].get("sha256") != UNDERSTAND_SHA256:
        return f"{name} must use the understand run ADR 0055 pins (--resolved {UNDERSTAND_RUN})"
    if not settings.get("reranker"):
        return f"{name} must be reranked (--rerank)"
    if settings.get("companies") or (settings.get("embedding_model") or {}).get("variant", "full") != "full":
        return f"{name} must cover every company with the full table variant (no --companies, --variant)"
    return None


def _agent_run_problem(name: str, data: dict, want_set: str, want_half: str | None) -> str | None:
    """Why a saved answer run can't feed ADR 0055's rule for agent mode (decision 8), or None."""
    if data.get("kind") != "answer" or data.get("mode") != "agent":
        return f"{name} must be an agent-mode answer run (evals.answer --agent)"
    if data.get("sets") != [want_set] or data.get("half") != want_half:
        return f"{name} must be a --set {want_set}{f' --half {want_half}' if want_half else ''} run"
    if data.get("oracle") or not data.get("complete"):
        return f"{name} must be a complete run on the system's own searches (no --oracle)"
    if data.get("ids") or data.get("limit") is not None:
        return f"{name} must cover the whole set (no --ids, --limit)"
    return None


def agent_main(args: argparse.Namespace) -> int:
    """ADR 0055's rule on the agent's own searches: an agent development run and a tuning-half run."""
    runs = [(path, json.loads(path.read_bytes())) for path in (args.development, args.probes)]
    problems = [
        _agent_run_problem("the first run", runs[0][1], "development", None),
        _agent_run_problem("the second run", runs[1][1], "probe", "tuning"),
    ]
    if not any(problems) and runs[0][1].get("snapshot") != runs[1][1].get("snapshot"):
        problems.append("the runs searched different corpus snapshots")
    commits = {((d.get("record") or {}).get("git") or {}).get("commit") for _, d in runs}
    if not any(problems) and (len(commits) > 1 or None in commits):
        problems.append("the runs must come from the same recorded commit")
    if problems := [p for p in problems if p]:
        print("Can't apply the cutoff rule: " + "; ".join(problems), file=sys.stderr)
        return 1
    records = [q["rerank"] for _, d in runs for q in d["questions"] if q.get("rerank")]
    try:
        result = final_cutoff(records)
    except ValueError as exc:
        print(f"Can't apply the cutoff rule: {exc}", file=sys.stderr)
        return 1
    result |= {"mode": "agent", "understand_run": None}  # the agent's own understanding, not ADR 0055's pin
    result["runs"] = [
        {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()} for path, _ in runs
    ]
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"{datetime.now().astimezone():%Y-%m-%dT%H%M%S}_cutoff_agent.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print_final(result)
    print(f"Saved {path}")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m evals.rerank_eval",
        description="Apply ADR 0055's score cutoff rule to a resolved, reranked development run and a"
        " probe tuning-half run (evals.run --layer hybrid --resolved --rerank [--set probe --half tuning]);"
        " with --agent, to two agent-mode answer runs (evals.answer --agent --no-judge --set development,"
        " and --set probe --half tuning; task 6b.9).",
    )
    parser.add_argument("development", type=Path)
    parser.add_argument("probes", type=Path)
    parser.add_argument("--agent", action="store_true", help="agent mode's own searches (answer runs)")
    parser.add_argument("--out", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)
    if args.agent:
        return agent_main(args)
    runs = [(path, json.loads(path.read_bytes())) for path in (args.development, args.probes)]
    problems = [
        _run_problem("the first run", runs[0][1], "development", None),
        _run_problem("the second run", runs[1][1], "probe", "tuning"),
    ]
    rerankers = [
        {k: (d["settings"].get("reranker") or {}).get(k) for k in ("id", "instruction")} for _, d in runs
    ]
    if not any(problems) and rerankers[0] != rerankers[1]:
        problems.append("the runs were reranked by different models or instructions (ADR 0043)")
    if not any(problems) and len({json.dumps(d.get("snapshot"), sort_keys=True) for _, d in runs}) > 1:
        problems.append("the runs searched different corpus snapshots")
    if problems := [p for p in problems if p]:
        print("Can't apply the cutoff rule: " + "; ".join(problems), file=sys.stderr)
        return 1
    try:
        result = final_cutoff([r for _, d in runs for r in d["questions"]])
    except ValueError as exc:
        print(f"Can't apply the cutoff rule: {exc}", file=sys.stderr)
        return 1
    result["runs"] = [
        {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()} for path, _ in runs
    ]
    result["reranker"] = rerankers[0]
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"{datetime.now().astimezone():%Y-%m-%dT%H%M%S}_cutoff.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print_final(result)
    print(f"Saved {path}")
    return 0


def print_final(result: dict) -> None:
    for lang, name in (("ko", "Korean"), ("en", "English")):
        row = result[lang]
        how = (
            ""
            if lang == "ko"
            else f"; set by {row['by']} (own value {row['own_value']}, {row['pairs']} pairs)"
        )
        print(
            f"{name} cutoff {row['cutoff']}{how}: keeps {row['kept']} of {row['units']} searches with an"
            f" expected source in the top {result['top_k']} ({row['past_top_k']} below it,"
            f" {row['outside_depth']} not reranked, {row['fallbacks_left_out']} fallbacks left out);"
            f" floor {row['floor']}; the cutoff alone leaves {len(row['cutoff_refusals'])} of"
            f" {row['questions']} answerable questions with nothing"
            f"{' (lowered for that)' if row['lowered_for_refusals'] else ''}"
            f"{'' if row['bound_applies'] else ' (too few questions: the bound is reported, not applied)'}"
        )
        if row["lost"]:
            print(f"  lost under it: {', '.join(f'{x["id"]} {x["score"]:.4f}' for x in row['lost'])}")
        if row["no_passages"]:
            print(f"  no passage at all (not the cutoff's): {', '.join(row['no_passages'])}")
    if result["fallback_searches"]:
        print(
            f"Warning: {result['fallback_searches']} of {result['searches']} searches fell back"
            " and are left out"
        )
    side = result["refusal_side"]
    print(
        f"Refusal side (read, not tuned): {result['refusal_cleared']} of {len(side)} searches covering no"
        " source in refuse or partial questions have a passage clearing the cutoff: "
        + ", ".join(f"{x['id']} {x['top']:.4f}{' clears' if x['clears'] else ''}" for x in side)
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
