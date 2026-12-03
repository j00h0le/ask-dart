"""Scoring: passage recall@k by quote containment, summaries with confidence intervals, and paired
comparisons between two runs (SPEC §12.3, ADR 0024). Pure functions: no database, no files.

- A source is found at rank r when the r-th retrieved chunk of the source's filing contains its
  quote, after whitespace is collapsed. A source with alternatives (`also`: the same fact in
  another filing) takes the best rank among them. A quote cut by a chunk boundary is found when both
  neighbouring chunks (consecutive `chunk_index` in the same filing) were retrieved; its rank is
  the lower of the two (the later one).
- A question's recall@k is the share of its sources found within the top k. Questions without
  sources (unanswerable, clarify) have no recall and are left out of the averages.
- Confidence intervals are percentile bootstraps over questions, seeded so a rerun prints the
  same numbers. Per-type intervals are description, not proof (ADR 0024); claims come from
  `paired`, on the same questions.
"""

from __future__ import annotations

import itertools
import math
import random
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from statistics import fmean

from evals.testset import Question, Source

BOOTSTRAP_RESAMPLES = 2000
SEED = 20261125
CONFIDENCE = 0.95


@dataclass(frozen=True)
class Retrieved:
    """What scoring needs from a ranked chunk."""

    rcept_no: str
    chunk_index: int
    content: str


def normalise(text: str) -> str:
    """Collapse every run of whitespace (newlines, tabs, NBSP included) to one space."""
    return " ".join(text.split())


def source_rank(source: Source, retrieved: Sequence[Retrieved]) -> int | None:
    """The 1-based rank at which `source`'s quote, or one of its alternatives (`also`), is first
    found in `retrieved`; None when none is."""
    ranks = [r for loc in (source, *source.also) if (r := _location_rank(loc, retrieved)) is not None]
    return min(ranks, default=None)


def _location_rank(source: Source, retrieved: Sequence[Retrieved]) -> int | None:
    quote = normalise(source.quote)
    texts: dict[int, tuple[int, str]] = {}  # chunk_index -> (rank, normalised content)
    for rank, chunk in enumerate(retrieved, start=1):
        if chunk.rcept_no == source.rcept_no and chunk.chunk_index not in texts:
            texts[chunk.chunk_index] = (rank, normalise(chunk.content))
    best = None
    for index, (rank, text) in texts.items():
        found = None
        if quote in text:
            found = rank
        elif index + 1 in texts:
            next_rank, next_text = texts[index + 1]
            if quote in f"{text} {next_text}":
                found = max(rank, next_rank)
        if found is not None and (best is None or found < best):
            best = found
    return best


def quote_in_chunks(quote: str, contents: Sequence[str]) -> bool:
    """Whether a filing's chunks (in chunk order) hold `quote`, in one chunk or across two
    consecutive ones: the same rule as ranking, applied to the whole filing."""
    quote = normalise(quote)
    texts = [normalise(c) for c in contents]
    pairs = (f"{a} {b}" for a, b in itertools.pairwise(texts))
    return any(quote in t for t in texts) or any(quote in pair for pair in pairs)


def recall_at_k(ranks: Sequence[int | None], k: int) -> float | None:
    """Share of sources found within the top k; None for a question with no sources."""
    if not ranks:
        return None
    return sum(r is not None and r <= k for r in ranks) / len(ranks)


def question_ranks(question: Question, retrieved: Sequence[Retrieved]) -> list[int | None]:
    return [source_rank(s, retrieved) for s in question.sources]


def bootstrap_ci(
    values: Sequence[float], resamples: int = BOOTSTRAP_RESAMPLES, confidence: float = CONFIDENCE
) -> tuple[float, float]:
    """Percentile bootstrap interval for the mean of `values` (95% unless `confidence` says otherwise;
    ADR 0060 reads later rounds at 99%)."""
    if not values:
        raise ValueError("no values to bootstrap")
    rng = random.Random(SEED)
    means = sorted(fmean(rng.choices(values, k=len(values))) for _ in range(resamples))
    tail = (1 - confidence) / 2
    return means[int(tail * resamples)], means[min(resamples - 1, int((1 - tail) * resamples))]


@dataclass(frozen=True)
class Summary:
    n: int  # questions with sources
    mean: float
    ci_low: float
    ci_high: float


def summarise(values: Sequence[float]) -> Summary:
    low, high = bootstrap_ci(values)
    return Summary(len(values), fmean(values), low, high)


def summarise_by_type(scores: Iterable[tuple[str, float | None]]) -> dict[str, Summary]:
    """Per question type and overall ("all"); questions with no recall are left out."""
    by_type: dict[str, list[float]] = {}
    for qtype, value in scores:
        if value is not None:
            by_type.setdefault(qtype, []).append(value)
            by_type.setdefault("all", []).append(value)
    return {t: summarise(v) for t, v in sorted(by_type.items())}


@dataclass(frozen=True)
class Paired:
    """Run B minus run A on the questions both scored."""

    n: int
    mean_difference: float
    ci_low: float
    ci_high: float
    better: list[str]  # question ids where B scored higher
    worse: list[str]
    same: int
    sign_test_p: float
    only_in_one: list[str]  # ids scored in one run but not the other: left out


def sign_test(wins: int, losses: int) -> float:
    """Exact two-sided sign test: how surprising this split is if neither run is better. Ties
    are dropped first."""
    n = wins + losses
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(wins, losses) + 1)) / 2**n
    return min(1.0, 2 * tail)


def paired(
    a: Mapping[str, float | None], b: Mapping[str, float | None], confidence: float = CONFIDENCE
) -> Paired:
    """Compare two runs question by question: per-question differences, a bootstrap interval for
    the mean difference, and a sign test over the questions that changed."""
    scored_a = {q for q, v in a.items() if v is not None}
    scored_b = {q for q, v in b.items() if v is not None}
    common = sorted(scored_a & scored_b)
    if not common:
        raise ValueError("the two runs share no scored questions")
    diffs = {q: b[q] - a[q] for q in common}
    low, high = bootstrap_ci(list(diffs.values()), confidence=confidence)
    better = [q for q, d in diffs.items() if d > 0]
    worse = [q for q, d in diffs.items() if d < 0]
    return Paired(
        n=len(common),
        mean_difference=fmean(diffs.values()),
        ci_low=low,
        ci_high=high,
        better=better,
        worse=worse,
        same=len(common) - len(better) - len(worse),
        sign_test_p=sign_test(len(better), len(worse)),
        only_in_one=sorted(scored_a ^ scored_b),
    )
