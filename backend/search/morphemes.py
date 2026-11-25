"""Cut Korean text into the words keyword search matches on: Kiwi morphemes (ADR 0027).

Chunks (at ingest) and questions (at search time) go through the same cut, so 매출액은 and
매출액이 both become 매출액. Particles, endings and punctuation are dropped.

Kiwi loads once per process (~0.8 s, ~600 MB of memory) on first use.
Docs (kiwipiepy 0.25): https://github.com/bab2min/kiwipiepy (Kiwi.tokenize takes a string, or an
iterable of strings to cut them on several threads; tag set in the README's 품사 태그 table).
"""

from __future__ import annotations

from collections.abc import Iterable
from functools import cache

from kiwipiepy import Kiwi

# Nouns, proper nouns, numerals, numbers, foreign words, hanja, roots, verb and adjective stems.
KEEP_TAGS = frozenset({"NNG", "NNP", "NR", "SN", "SL", "SH", "XR", "VV", "VA"})


@cache
def _kiwi() -> Kiwi:
    return Kiwi(num_workers=-1)  # -1: every core, for batches at ingest


def _keep(tokens) -> list[str]:
    return [t.form.lower() for t in tokens if t.tag in KEEP_TAGS]


def morphemes(text: str) -> list[str]:
    """The searchable words of one text, in order (repeats kept: they count for BM25)."""
    return _keep(_kiwi().tokenize(text))


def morphemes_many(texts: Iterable[str]) -> list[list[str]]:
    """`morphemes` for many texts at once, cut in parallel."""
    return [_keep(tokens) for tokens in _kiwi().tokenize(iter(texts))]


def token_text(words: list[str]) -> str:
    """Words as stored in `chunks.tokens` (and sent with a query): space-separated."""
    return " ".join(words)
