"""Chunk embedding: the text and vector checks, the batch retry, and the resumable job.

The job runs here against an in-memory store and a fake embedder (no model, no database), so
batching, resume and retry are tested in milliseconds. The `integration` tests at the end run the
real Postgres store on the local stack (`uv run pytest -m integration`).
"""

from __future__ import annotations

import logging
import math
import sys
from dataclasses import dataclass, field, replace
from types import SimpleNamespace

import pytest

from backend.ingest import embed as job
from backend.search import embed as embed_module
from backend.search.embed import (
    ACTIVE,
    BadVector,
    EmbeddingSpec,
    SentenceTransformerEmbedder,
    check_vector,
    embed_text,
    halfvec_literal,
    text_sha256,
)

DIMS = 4
SPEC = EmbeddingSpec(model_id=1, name="test/model", revision="abc", dims=DIMS, variant="full")


# ---- text and vectors -------------------------------------------------------------------------


def test_full_variant_embeds_header_newline_content():
    assert embed_text("[삼성전자 · 사업보고서 · II. 사업의 내용]", "반도체 매출", "full") == (
        "[삼성전자 · 사업보고서 · II. 사업의 내용]\n반도체 매출"
    )


def test_unknown_variant_is_refused():
    with pytest.raises(ValueError, match="variant"):
        embed_text("h", "c", "numbers")


TABLE = (
    "가. 연구개발비용 (단위: 백만원)\n\n"
    "| 과목 | 제57기 | 2024 |\n"
    "| --- | --- | --- |\n"
    "| 연구개발비용 계 | 35,021,476 | (1,234) |\n"
    "| 정부보조금 | - | 0.5% |\n"
    "| 비고 | 해당사항 없음 | 3 |\n"
    "| 123 | 4,567 | — |"
)


def test_labels_variant_keeps_caption_header_row_and_row_labels_and_drops_number_cells():
    assert embed_text("[삼성전자 · 사업보고서]", TABLE, "labels") == (
        "[삼성전자 · 사업보고서]\n"
        "가. 연구개발비용 (단위: 백만원)\n\n"
        "| 과목 | 제57기 | 2024 |\n"  # the header row stays whole, years included
        "| 연구개발비용 계 |\n"
        "| 정부보조금 |\n"
        "| 비고 | 해당사항 없음 |"  # a text cell beyond the row label stays; a row of numbers goes
    )


def test_labels_variant_leaves_a_text_chunk_as_full():
    content = "당사는 반도체 사업을 영위합니다.\n매출은 증가하였습니다."
    assert embed_text("h", content, "labels") == embed_text("h", content, "full")


def test_text_hash_is_sha256_of_utf8():
    digest = text_sha256("매출")
    assert len(digest) == 32
    assert digest == text_sha256("매출")
    assert digest != text_sha256("매출 ")


def test_active_setting_is_bge_m3_at_pinned_revision():
    assert (ACTIVE.model_id, ACTIVE.name, ACTIVE.dims, ACTIVE.variant) == (1, "BAAI/bge-m3", 1024, "full")
    assert ACTIVE.revision == "5617a9f61b028005a4858fdac845db406aefb181"


def test_check_vector_accepts_a_finite_nonzero_vector_of_the_right_size():
    assert check_vector([0.5, -0.5, 0.5, -0.5], DIMS) == [0.5, -0.5, 0.5, -0.5]


@pytest.mark.parametrize(
    ("vector", "reason"),
    [
        ([0.1, 0.2, 0.3], "dimensions"),
        ([0.1, math.nan, 0.3, 0.4], "finite"),
        ([0.1, math.inf, 0.3, 0.4], "finite"),
        ([0.0, 0.0, 0.0, 0.0], "zero"),
        ([70000.0, 0.0, 0.0, 0.0], "half precision"),
    ],
)
def test_check_vector_refuses_what_halfvec_or_cosine_cannot_hold(vector, reason):
    with pytest.raises(BadVector, match=reason):
        check_vector(vector, DIMS)


def test_halfvec_literal_is_pgvector_text_form():
    assert halfvec_literal([0.5, -0.25, 1.0]) == "[0.5,-0.25,1]"


# ---- the sentence-transformers wrapper (a stand-in model, so no weights are loaded) -----------


class StandInModel:
    max_seq_length = 3

    def __init__(self):
        self.calls = []

    def tokenizer(self, texts, add_special_tokens=True, truncation=False):
        return {"input_ids": [t.split() for t in texts]}

    def encode(self, texts, batch_size, normalize_embeddings, convert_to_numpy):
        self.calls.append((list(texts), batch_size, normalize_embeddings))
        return StandInArray([[1.0, 0.0, 0.0, 0.0] for _ in texts])


class StandInArray(list):
    def tolist(self):
        return list(self)


def test_wrapper_encodes_normalised_and_counts_cut_off_texts():
    model = StandInModel()
    embedder = SentenceTransformerEmbedder(model, batch_size=8)
    vectors = embedder.embed(["a b", "a b c d"])
    assert vectors == [[1.0, 0.0, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0]]
    assert model.calls == [(["a b", "a b c d"], 8, True)]
    assert embedder.truncated == 1


# ---- one batch: retry once, then one chunk at a time -----------------------------------------


def item(chunk_id: int, text: str = "") -> job.Pending:
    text = text or f"chunk {chunk_id}"
    return job.Pending(chunk_id, text, text_sha256(text))


class FakeEmbedder:
    """Returns a vector per text; can fail the first `flaky` calls, or always on texts in `poison`."""

    def __init__(
        self, flaky: int = 0, poison: frozenset[str] = frozenset(), bad: frozenset[str] = frozenset()
    ):
        self.flaky = flaky
        self.poison = poison
        self.bad = bad
        self.calls: list[list[str]] = []

    def embed(self, texts):
        self.calls.append(list(texts))
        if self.flaky:
            self.flaky -= 1
            raise RuntimeError("device busy")
        if any(t in self.poison for t in texts):
            raise RuntimeError("poison text")
        return [[0.0, 0.0, 0.0, 0.0] if t in self.bad else [0.5, 0.5, 0.5, 0.5] for t in texts]


def test_batch_embeds_every_item_in_one_call():
    embedder = FakeEmbedder()
    done, failed = job.embed_batch(embedder, [item(1), item(2)], DIMS)
    assert [p.chunk_id for p, _ in done] == [1, 2]
    assert failed == []
    assert len(embedder.calls) == 1


def test_batch_retries_once_after_a_passing_error():
    embedder = FakeEmbedder(flaky=1)
    done, failed = job.embed_batch(embedder, [item(1), item(2)], DIMS)
    assert [p.chunk_id for p, _ in done] == [1, 2]
    assert failed == []
    assert len(embedder.calls) == 2


def test_batch_isolates_the_chunk_that_keeps_failing():
    embedder = FakeEmbedder(poison=frozenset({"chunk 2"}))
    done, failed = job.embed_batch(embedder, [item(1), item(2), item(3)], DIMS)
    assert [p.chunk_id for p, _ in done] == [1, 3]
    assert [(p.chunk_id, error) for p, error in failed] == [(2, "RuntimeError: poison text")]


def test_batch_fails_a_bad_vector_without_retrying_the_others():
    embedder = FakeEmbedder(bad=frozenset({"chunk 1"}))
    done, failed = job.embed_batch(embedder, [item(1), item(2)], DIMS)
    assert [p.chunk_id for p, _ in done] == [2]
    assert [p.chunk_id for p, _ in failed] == [1]
    assert "zero" in failed[0][1]
    assert len(embedder.calls) == 1


# ---- the job over a store --------------------------------------------------------------------


@dataclass
class MemoryStore:
    """Chunks and their stored vectors, with the same paging contract as the Postgres store."""

    texts: dict[int, str]
    vectors: dict[int, tuple[bytes, list[float]]] = field(default_factory=dict)
    vanish_on_save: set[int] = field(default_factory=set)
    saves: int = 0
    other_variant: dict[int, tuple[bytes, list[float]]] = field(default_factory=dict)

    def count_missing(self) -> int:
        return sum(1 for i in self.texts if i not in self.vectors)

    def pending_page(self, after_id: int, limit: int) -> tuple[list[job.Pending], int | None]:
        ids = sorted(i for i in self.texts if i > after_id)[:limit]
        if not ids:
            return [], None
        pending = []
        for i in ids:
            sha = text_sha256(self.texts[i])
            if i not in self.vectors or self.vectors[i][0] != sha:
                pending.append(job.Pending(i, self.texts[i], sha))
        return pending, ids[-1]

    def copy_matching(self, pending: list[job.Pending]) -> set[int]:
        copied = set()
        for p in pending:
            if p.chunk_id in self.other_variant and self.other_variant[p.chunk_id][0] == p.sha:
                self.vectors[p.chunk_id] = self.other_variant[p.chunk_id]
                copied.add(p.chunk_id)
        return copied

    def save(self, rows: list[tuple[job.Pending, list[float]]]) -> int:
        self.saves += 1
        saved = 0
        for pending, vector in rows:
            if pending.chunk_id in self.vanish_on_save:
                continue  # deleted by an ingest meanwhile
            self.vectors[pending.chunk_id] = (pending.sha, vector)
            saved += 1
        return saved


def store_of(n: int) -> MemoryStore:
    return MemoryStore({i: f"chunk {i}" for i in range(1, n + 1)})


def test_job_embeds_every_missing_chunk_page_by_page():
    store = store_of(7)
    embedder = FakeEmbedder()
    stats = job.run(store, embedder, SPEC, page_size=3)
    assert sorted(store.vectors) == [1, 2, 3, 4, 5, 6, 7]
    assert stats.embedded == 7
    assert stats.failed == []
    assert store.saves == 3  # one transaction per page


def test_job_resumes_after_a_stop_without_redoing_saved_pages():
    store = store_of(6)

    class StopsOnSecondPage(FakeEmbedder):
        def embed(self, texts):
            if len(self.calls) == 1:
                raise KeyboardInterrupt
            return super().embed(texts)

    with pytest.raises(KeyboardInterrupt):
        job.run(store, StopsOnSecondPage(), SPEC, page_size=3)
    assert sorted(store.vectors) == [1, 2, 3]

    embedder = FakeEmbedder()
    stats = job.run(store, embedder, SPEC, page_size=3)
    assert sorted(store.vectors) == [1, 2, 3, 4, 5, 6]
    assert embedder.calls == [["chunk 4", "chunk 5", "chunk 6"]]
    assert stats.embedded == 3


def test_job_reembeds_a_chunk_whose_text_changed():
    store = store_of(2)
    job.run(store, FakeEmbedder(), SPEC, page_size=10)
    store.texts[2] = "chunk 2, header fixed"
    embedder = FakeEmbedder()
    stats = job.run(store, embedder, SPEC, page_size=10)
    assert embedder.calls == [["chunk 2, header fixed"]]
    assert store.vectors[2][0] == text_sha256("chunk 2, header fixed")
    assert stats.embedded == 1


def test_job_skips_chunks_deleted_meanwhile_and_reports_failures():
    store = store_of(3)
    store.vanish_on_save = {1}
    stats = job.run(store, FakeEmbedder(poison=frozenset({"chunk 3"})), SPEC, page_size=10)
    assert sorted(store.vectors) == [2]
    assert stats.embedded == 1
    assert stats.vanished == 1
    assert stats.failed == [3]


def test_job_copies_a_vector_of_the_same_text_from_another_variant_instead_of_embedding():
    store = store_of(3)
    store.other_variant = {
        1: (text_sha256("chunk 1"), [0.1, 0.2, 0.3, 0.4]),  # same text: copied
        2: (text_sha256("chunk 2 with its numbers"), [0.5, 0.5, 0.5, 0.5]),  # other text: embedded
    }
    embedder = FakeEmbedder()

    stats = job.run(store, embedder, SPEC, page_size=10)

    assert embedder.calls == [["chunk 2", "chunk 3"]]
    assert store.vectors[1] == (text_sha256("chunk 1"), [0.1, 0.2, 0.3, 0.4])
    assert sorted(store.vectors) == [1, 2, 3]
    assert (stats.copied, stats.embedded) == (1, 2)


def test_job_with_nothing_to_do_calls_no_model():
    store = store_of(2)
    job.run(store, FakeEmbedder(), SPEC, page_size=10)
    embedder = FakeEmbedder()
    stats = job.run(store, embedder, SPEC, page_size=10)
    assert embedder.calls == []
    assert stats.embedded == 0


def test_cli_takes_stock_codes_and_refuses_anything_else():
    assert job.parse_args(["005930", "105560"]).stock_codes == ["005930", "105560"]


def test_cli_variant_defaults_to_the_active_one_and_takes_only_known_variants():
    assert job.parse_args([]).variant == ACTIVE.variant
    assert job.parse_args(["--variant", "labels"]).variant == "labels"
    with pytest.raises(SystemExit):
        job.parse_args(["--variant", "numbers"])
    with pytest.raises(SystemExit):
        job.parse_args(["삼성전자"])


def test_cli_logs_a_registry_mismatch_and_exits_1(monkeypatch, caplog):
    class FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def mismatch(conn, corp_codes, device=None, spec=ACTIVE):
        raise job.RegistryMismatch("embedding_models row 1 is ('x', 'y', 1024), but the setting is ...")

    monkeypatch.setattr(job, "corp_codes_for", lambda codes: ["corp"])
    monkeypatch.setattr(job.store, "connect", FakeConn)
    monkeypatch.setattr(job, "embed_companies", mismatch)

    with caplog.at_level(logging.INFO, logger="embed"):
        assert job.main(["005930"]) == 1
    record = next(r for r in caplog.records if r.getMessage() == "registry_mismatch")
    assert record.levelno == logging.ERROR
    assert "embedding_models row 1" in record.fields["error"]


# ---- the Postgres store (local stack) ----------------------------------------------------------

TEST_CORP = "TEST0000"  # not a real corp_code, so tests never touch ingested chunks


@pytest.fixture
def conn():
    from backend.ingest import store
    from tests.test_store import CHUNKS, FILING, LINES

    with store.connect() as c:
        c.execute("delete from public.filings where corp_code = %s", (TEST_CORP,))
        store.replace_filing(c, FILING, CHUNKS, LINES)
        yield c
        c.execute("delete from public.filings where corp_code = %s", (TEST_CORP,))


class OnesEmbedder:
    def embed(self, texts):
        return [[1.0] * ACTIVE.dims for _ in texts]


@pytest.mark.integration
def test_pg_store_embeds_the_company_once_and_then_finds_nothing_missing(conn):
    pg = job.PgStore(conn, ACTIVE, [TEST_CORP])
    chunks = conn.execute("select count(*) from public.chunks where corp_code = %s", (TEST_CORP,)).fetchone()[
        0
    ]
    assert pg.count_missing() == chunks

    stats = job.run(pg, OnesEmbedder(), ACTIVE, page_size=5)

    assert stats.embedded == chunks
    assert pg.count_missing() == 0
    assert pg.pending_page(0, 1000)[0] == []


@pytest.mark.integration
def test_pg_store_finds_a_stale_vector_by_its_text_hash(conn):
    pg = job.PgStore(conn, ACTIVE, [TEST_CORP])
    job.run(pg, OnesEmbedder(), ACTIVE)
    chunk_id = conn.execute(
        "update public.chunks set header = header || ' ' where corp_code = %s"
        " and id = (select min(id) from public.chunks where corp_code = %s) returning id",
        (TEST_CORP, TEST_CORP),
    ).fetchone()[0]

    pending, _ = pg.pending_page(0, 1000)

    assert [p.chunk_id for p in pending] == [chunk_id]


@pytest.mark.integration
def test_pg_store_skips_a_chunk_deleted_before_its_vector_is_saved(conn):
    pg = job.PgStore(conn, ACTIVE, [TEST_CORP])
    pending, _ = pg.pending_page(0, 2)
    conn.execute("delete from public.chunks where id = %s", (pending[0].chunk_id,))

    saved = pg.save([(p, [1.0] * ACTIVE.dims) for p in pending])

    assert saved == 1


class CountingOnesEmbedder(OnesEmbedder):
    def __init__(self):
        self.texts = 0

    def embed(self, texts):
        self.texts += len(texts)
        return super().embed(texts)


@pytest.mark.integration
def test_pg_store_labels_variant_copies_text_chunks_and_embeds_only_tables(conn):
    labels = replace(ACTIVE, variant="labels")
    job.run(job.PgStore(conn, ACTIVE, [TEST_CORP]), OnesEmbedder(), ACTIVE)
    kinds = dict(
        conn.execute(
            "select kind, count(*) from public.chunks where corp_code = %s group by kind", (TEST_CORP,)
        ).fetchall()
    )
    pg = job.PgStore(conn, labels, [TEST_CORP])
    embedder = CountingOnesEmbedder()

    stats = job.run(pg, embedder, labels)

    assert stats.copied == kinds["text"] > 0
    assert embedder.texts == stats.embedded == kinds["table"] > 0
    assert pg.count_missing() == 0


@pytest.mark.integration
def test_pg_store_never_copies_a_vector_from_another_model(conn):
    # Model 1's `full` vectors hold the same text as model 2's `labels` text chunks (text is the same
    # in both variants), so only the model match keeps them from being copied across.
    job.run(job.PgStore(conn, ACTIVE, [TEST_CORP]), OnesEmbedder(), ACTIVE)
    model_id = conn.execute(
        "insert into public.embedding_models (name, revision, dims) values ('test/second-model', 'r1', %s)"
        " returning id",
        (ACTIVE.dims,),
    ).fetchone()[0]
    try:
        second = EmbeddingSpec(model_id, "test/second-model", "r1", ACTIVE.dims, "labels")
        pg = job.PgStore(conn, second, [TEST_CORP])
        chunks = pg.count_missing()
        embedder = CountingOnesEmbedder()

        stats = job.run(pg, embedder, second)

        assert chunks > 0
        assert stats.copied == 0
        assert embedder.texts == stats.embedded == chunks
    finally:
        conn.execute("delete from public.chunk_embeddings where model_id = %s", (model_id,))
        conn.execute("delete from public.embedding_models where id = %s", (model_id,))


@pytest.mark.integration
def test_registry_check_refuses_a_setting_that_does_not_match_the_model_row(conn):
    job.check_registry(conn, ACTIVE)
    with pytest.raises(job.RegistryMismatch, match="embedding_models row 1"):
        job.check_registry(conn, EmbeddingSpec(1, ACTIVE.name, "other-revision", 1024, "full"))


@pytest.mark.integration
def test_only_one_embed_job_runs_at_a_time(conn):
    from backend.ingest import store

    assert job.lock(conn)
    with store.connect() as other:
        assert not job.lock(other)
    conn.execute("select pg_advisory_unlock(%s)", (job.LOCK_KEY,))


# ---- the command and the model loader, with stand-ins for the database and the weights ---------


class FakeConn:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _wire_main(monkeypatch, locked: bool, failed: list[int], left: int = 0):
    seen = {}
    monkeypatch.setattr(job.PgStore, "count_missing", lambda self: left)
    monkeypatch.setattr(job, "corp_codes_for", lambda codes: [f"corp-{c}" for c in codes])
    monkeypatch.setattr(job.store, "connect", FakeConn)
    monkeypatch.setattr(job, "check_registry", lambda conn, spec: seen.setdefault("registry", spec))
    monkeypatch.setattr(job, "lock", lambda conn: locked)
    monkeypatch.setattr(
        "backend.search.embed.load_embedder", lambda spec, device: seen.setdefault("device", device)
    )

    def fake_run(store_, embedder, spec):
        seen["corp_codes"] = list(store_.corp_codes)
        return job.Stats(embedded=1, failed=failed)

    monkeypatch.setattr(job, "run", fake_run)
    return seen


def test_main_checks_the_registry_then_embeds_the_named_companies(monkeypatch):
    seen = _wire_main(monkeypatch, locked=True, failed=[])
    assert job.main(["005930", "--device", "cpu"]) == 0
    assert seen == {"registry": ACTIVE, "device": "cpu", "corp_codes": ["corp-005930"]}


def test_main_embeds_another_variant_of_the_active_model(monkeypatch):
    seen = _wire_main(monkeypatch, locked=True, failed=[])
    assert job.main(["--variant", "labels"]) == 0
    assert seen["registry"] == replace(ACTIVE, variant="labels")


def test_main_exits_1_when_a_chunk_failed(monkeypatch):
    _wire_main(monkeypatch, locked=True, failed=[7])
    assert job.main([]) == 1


def test_main_counts_again_and_exits_1_when_chunks_are_left_without_a_vector(monkeypatch, caplog):
    _wire_main(monkeypatch, locked=True, failed=[], left=3)
    with caplog.at_level(logging.INFO, logger="embed"):
        assert job.main([]) == 1
    record = next(r for r in caplog.records if r.getMessage() == "vectors_checked")
    assert (record.levelno, record.fields["missing"]) == (logging.ERROR, 3)


def test_main_refuses_to_run_beside_another_embed_job(monkeypatch):
    seen = _wire_main(monkeypatch, locked=False, failed=[])
    assert job.main([]) == 1
    assert "corp_codes" not in seen


def test_stock_codes_map_to_dart_corp_codes(monkeypatch):
    class FakeClient:
        def find_company_by_stock_code(self, code):
            return type("Company", (), {"corp_code": {"005930": "00126380"}[code]})()

    monkeypatch.setattr("backend.ingest.dart_client.DartClient", FakeClient)
    assert job.corp_codes_for(["005930"]) == ["00126380"]


def test_loader_pins_the_revision_and_refuses_a_model_of_another_size(monkeypatch):
    import sys
    import types

    from backend.search import embed as embed_module

    loaded = {}

    class FakeSentenceTransformer:
        def __init__(self, name, revision, device):
            loaded.update(name=name, revision=revision, device=device)
            self.dims = 1024

        def get_sentence_embedding_dimension(self):
            return self.dims

    monkeypatch.setitem(
        sys.modules,
        "sentence_transformers",
        types.SimpleNamespace(SentenceTransformer=FakeSentenceTransformer),
    )
    embedder = embed_module.load_embedder(ACTIVE, "cpu")
    assert loaded == {"name": ACTIVE.name, "revision": ACTIVE.revision, "device": "cpu"}
    assert embedder.model.max_seq_length == 8192

    with pytest.raises(RuntimeError, match="expected 4"):
        embed_module.load_embedder(SPEC, "cpu")


def test_encode_runs_one_call_at_a_time_across_threads():
    """BGE-M3's encode under one lock (ADR 0061 decision 3): parallel loops share one model."""
    import threading
    import time

    active, peak = [0], [0]
    lock = threading.Lock()

    class SlowModel(StandInModel):
        def encode(self, texts, batch_size, normalize_embeddings, convert_to_numpy):
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.02)
            with lock:
                active[0] -= 1
            return StandInArray([[1.0, 0.0, 0.0, 0.0] for _ in texts])

    a, b = SentenceTransformerEmbedder(SlowModel()), SentenceTransformerEmbedder(SlowModel())
    threads = [threading.Thread(target=e.embed, args=(["a"],)) for e in (a, b, a, b)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)

    assert peak[0] == 1


def test_the_hosted_api_loads_the_half_size_model_packed_with_it(monkeypatch, tmp_path):
    """ADR 0081. The same weights at half the size; everywhere else the pinned ones are downloaded."""
    loaded = []

    class Model:
        def __init__(self, name, **kwargs):
            loaded.append((name, kwargs))

        def get_sentence_embedding_dimension(self):
            return ACTIVE.dims

    monkeypatch.setitem(sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=Model))
    monkeypatch.delenv("BGE_M3_HALF", raising=False)
    embed_module.load_embedder(ACTIVE)
    monkeypatch.setenv("BGE_M3_HALF", str(tmp_path))
    embed_module.load_embedder(ACTIVE)
    assert loaded == [
        (ACTIVE.name, {"revision": ACTIVE.revision, "device": None}),
        (str(tmp_path), {"device": "cpu", "model_kwargs": {"dtype": "float16"}}),
    ]
    with pytest.raises(RuntimeError, match="BGE_M3_HALF"):
        embed_module.load_embedder(replace(ACTIVE, name="other/model"))


def test_the_image_packs_the_pinned_weights_at_half_precision(monkeypatch):
    calls = []

    class Model:
        def __init__(self, name, **kwargs):
            calls.append((name, kwargs["revision"]))

        def half(self):
            calls.append("half")
            return self

        def save(self, folder):
            calls.append(folder)

    monkeypatch.setitem(sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=Model))
    embed_module.save_half("/models/bge-m3")
    assert calls == [(ACTIVE.name, ACTIVE.revision), "half", "/models/bge-m3"]
