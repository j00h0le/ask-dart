"""Chunk and question embeddings: which model is active, what text it embeds, and the vector checks.

The active model and text variant are one setting (`ACTIVE`, ADR 0028), read by the embed job
(backend/ingest/embed.py) and, from task 4.4, by vector search to embed the question. It must match
the `embedding_models` row its `model_id` names; the job checks that before it writes anything.

BGE-M3 at a pinned revision (ADR 0036), dense output, normalised, full 8,192-token input; questions
and passages are embedded the same way, with no instruction. The model runs in-process, so there is
no network call to time out or rate limit (ADR 0029 covers API calls); the job retries a failed
batch once and then isolates the chunk that fails.

Docs checked 2026-11-26:
  sentence-transformers: https://sbert.net/docs/package_reference/sentence_transformer/SentenceTransformer.html
    (SentenceTransformer(model_id, revision=, device=), max_seq_length, encode(batch_size=,
    normalize_embeddings=, convert_to_numpy=); encode sorts each call's texts by length itself)
  pgvector 0.8.2 halfvec: https://github.com/pgvector/pgvector/blob/v0.8.2/README.md#half-precision-vectors
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

VARIANTS = ("full", "labels")  # 'labels': task 4.8's table variant
HALF_MAX = 65504.0  # largest finite half-precision value: halfvec can't store more


@dataclass(frozen=True)
class EmbeddingSpec:
    model_id: int  # embedding_models.id
    name: str  # Hugging Face id
    revision: str  # pinned commit of the weights
    dims: int
    variant: str  # which text is embedded (VARIANTS)
    # Task 4.8's third option: table chunks under a notes (주석) section get no vector to find;
    # keyword search still finds them. Measured at search time, so no vectors are deleted.
    skip_notes_tables: bool = False


ACTIVE = EmbeddingSpec(
    model_id=1,
    name="BAAI/bge-m3",
    revision="5617a9f61b028005a4858fdac845db406aefb181",
    dims=1024,
    variant="full",
)


class BadVector(ValueError):
    """A vector Postgres' halfvec or cosine distance can't use."""


class Embedder(Protocol):
    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """One vector per text, in order."""
        ...


# A cell with nothing but figures: digits, separators, signs, brackets, percent, dashes (or empty).
_NUMBER_CELL = re.compile(r"[\s\d.,%()+\-−–—~]*")
_SEPARATOR_ROW = re.compile(r"\|(\s*:?-{3,}:?\s*\|)+")


def embed_text(header: str, content: str, variant: str) -> str:
    """The text embedded for a chunk. 'full' is what keyword search holds too: header, newline,
    content (store.search_text, ADR 0017). 'labels' (task 4.8) is the same with every markdown
    table cut to its words: a table's header row stays whole, the separator row goes, and each
    other row keeps its cells that aren't figures (row labels, text cells); a row left empty goes.
    Lines outside tables (captions, units, prose) stay, so a text chunk's 'labels' text is its
    'full' text."""
    if variant == "full":
        return f"{header}\n{content}"
    if variant == "labels":
        return f"{header}\n{table_labels(content)}"
    raise ValueError(f"Unknown text variant {variant!r}; known: {VARIANTS}")


def table_labels(content: str) -> str:
    lines = content.split("\n")
    kept = []
    for i, line in enumerate(lines):
        if not line.startswith("|"):
            kept.append(line)
            continue
        if _SEPARATOR_ROW.fullmatch(line.strip()):
            continue
        if i + 1 < len(lines) and _SEPARATOR_ROW.fullmatch(lines[i + 1].strip()):
            kept.append(line)  # header row
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        words = [c for c in cells if not _NUMBER_CELL.fullmatch(c)]
        if words:
            kept.append("| " + " | ".join(words) + " |")
    return "\n".join(kept)


def text_sha256(text: str) -> bytes:
    return hashlib.sha256(text.encode("utf-8")).digest()


def check_vector(vector: Sequence[float], dims: int) -> list[float]:
    """Refuse a vector of the wrong size, with a NaN or infinity, beyond half precision, or all zeros
    (cosine distance is undefined for it, and pgvector leaves it out of the index)."""
    values = [float(x) for x in vector]
    if len(values) != dims:
        raise BadVector(f"{len(values)} dimensions, expected {dims}")
    if not all(math.isfinite(x) for x in values):
        raise BadVector("value not finite")
    if any(abs(x) > HALF_MAX for x in values):
        raise BadVector("value beyond half precision")
    if not any(values):
        raise BadVector("zero vector")
    return values


def halfvec_literal(vector: Sequence[float]) -> str:
    """pgvector's text form, cast to halfvec in SQL. Half precision keeps ~3 significant digits,
    so 6 are plenty."""
    return "[" + ",".join(f"{x:.6g}" for x in vector) + "]"


# One encode at a time in the process (ADR 0061 decision 3): 6b's parallel loops share one model.
_ENCODE_LOCK = threading.Lock()


class SentenceTransformerEmbedder:
    """Wraps a loaded sentence-transformers model. `truncated` counts texts cut at max_seq_length.
    Safe to call from parallel threads: tokenizing and encoding run under one process-wide lock."""

    def __init__(self, model: Any, batch_size: int = 8):
        self.model = model
        self.batch_size = batch_size
        self.truncated = 0

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        with _ENCODE_LOCK:
            ids = self.model.tokenizer(list(texts), add_special_tokens=True, truncation=False)["input_ids"]
            self.truncated += sum(1 for t in ids if len(t) > self.model.max_seq_length)
            vectors = self.model.encode(
                list(texts), batch_size=self.batch_size, normalize_embeddings=True, convert_to_numpy=True
            )
        return vectors.tolist()


def load_embedder(spec: EmbeddingSpec, device: str | None = None) -> SentenceTransformerEmbedder:
    """Load the pinned weights (downloaded once to the Hugging Face cache, ~2.3 GB). Needs the
    `embed` dependency group: `uv sync --group embed`. With `BGE_M3_HALF` set (the Docker image), the
    half-precision copy `save_half` made in that folder instead: half the memory, and on the 103
    development questions the same first passage every time (ADR 0081)."""
    from sentence_transformers import SentenceTransformer

    if half := os.environ.get("BGE_M3_HALF"):
        if (spec.name, spec.revision) != (ACTIVE.name, ACTIVE.revision):
            raise RuntimeError(f"BGE_M3_HALF holds {ACTIVE.name}, not {spec.name}")
        model = SentenceTransformer(half, device="cpu", model_kwargs={"dtype": "float16"})
    else:
        model = SentenceTransformer(spec.name, revision=spec.revision, device=device)
    model.max_seq_length = 8192
    if model.get_sentence_embedding_dimension() != spec.dims:
        raise RuntimeError(
            f"{spec.name} gives {model.get_sentence_embedding_dimension()} dims, expected {spec.dims}"
        )
    return SentenceTransformerEmbedder(model)


def save_half(folder: str) -> None:
    """The active model's weights in half precision, for the Docker image."""
    from sentence_transformers import SentenceTransformer

    SentenceTransformer(ACTIVE.name, revision=ACTIVE.revision, device="cpu").half().save(folder)
