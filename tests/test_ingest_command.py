"""The ingest command with a fake DART client and an in-memory writer (no network, no database)."""

import json
import logging
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest

from backend.ingest import __main__ as ingest
from backend.ingest.corpus import snapshot_receipts
from backend.ingest.dart_client import Company, Filing

FIXTURE = Path(__file__).parent / "fixtures" / "report_small.xml"


def _filing(rcept_no: str, year: int, corp_code: str = "00126380") -> Filing:
    return Filing(
        rcept_no,
        f"사업보고서 ({year}.12)",
        f"{year + 1}-03-10",
        year,
        corp_code,
        "테스트전자",
        "사업보고서",
        "FY",
    )


class FakeClient:
    """Serves the fixture report for every filing; a ZIP not yet "cached" costs one call."""

    def __init__(
        self, tmp_path: Path, filings: dict[str, list[Filing]], broken: frozenset[str] = frozenset()
    ):
        self.tmp_path = tmp_path
        self.filings = filings  # stock code -> filings
        self.broken = broken  # receipt numbers whose download fails
        self.calls_made = 0
        self.no_financials: set[str] = set()  # corp codes whose financials DART doesn't have
        self.fallbacks: dict[str, Filing] = {}  # receipt number -> the earlier version DART serves instead
        self.documents: dict[str, bytes] = {}  # receipt number -> XML to serve instead of the fixture

    def find_company_by_stock_code(self, stock_code):
        if stock_code not in self.filings:
            raise LookupError(f"No listed company with stock code {stock_code}")
        return Company(corp_code=f"corp-{stock_code}", corp_name="테스트전자", stock_code=stock_code)

    def corpus_filings(self, corp_code):
        return self.filings[corp_code.removeprefix("corp-")]

    def financial_statements(self, corp_code, fiscal_year, period, fs_div, refresh=False):
        if fs_div != "CFS" or corp_code in self.no_financials:
            return []
        filing = next(
            f
            for filings in self.filings.values()
            for f in filings
            if (f.corp_code, f.fiscal_year, f.period) == (corp_code, fiscal_year, period)
        )
        item = {
            # DART's lines name the version that has a document
            "rcept_no": self.fallbacks.get(filing.rcept_no, filing).rcept_no,
            "sj_div": "IS",
            "account_id": "ifrs-full_Revenue",
            "account_nm": "매출액",
            "account_detail": "-",
            "thstrm_amount": "100",
            "currency": "KRW",
        }
        return [item]

    def download_document(self, filing):
        filing = self.fallbacks.get(filing.rcept_no, filing)
        rcept_no = filing.rcept_no
        if rcept_no in self.broken:
            raise ConnectionError("DART timed out")
        path = self.tmp_path / f"{rcept_no}.zip"
        if not path.exists():
            self.calls_made += 1
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr(f"{rcept_no}.xml", self.documents.get(rcept_no, FIXTURE.read_bytes()))
        return filing, path


class Recorder:
    """An in-memory sink: what was written, and which filings each prune kept."""

    def __init__(self, stored: dict[str, list[str]] | None = None):
        self.written: dict[str, int] = {}
        self.lines: dict[str, int] = {}
        self.stored = stored or {}  # corp code -> receipt numbers already in the "database"
        self.pruned: list[tuple[str, list[str]]] = []
        self.refreshes = 0

    def write(self, filing, chunks, lines):
        self.written[filing.rcept_no] = len(chunks)
        self.lines[filing.rcept_no] = len(lines)

    def prune(self, corp_code, keep):
        self.pruned.append((corp_code, list(keep)))
        return [r for r in self.stored.get(corp_code, []) if r not in keep]

    def refresh_search_stats(self):
        self.refreshes += 1

    def rewrite_chunks(self, filing, chunks):
        self.written[filing.rcept_no] = len(chunks)


def _events(caplog) -> list[dict]:
    return [r.fields | {"event": r.getMessage()} for r in caplog.records if hasattr(r, "fields")]


def test_ingests_every_filing_of_every_company(tmp_path, caplog):
    client = FakeClient(
        tmp_path,
        {
            "005930": [_filing("1", 2025), _filing("2", 2024)],
            "000660": [_filing("3", 2025, corp_code="00164779")],
        },
    )
    write = Recorder()

    with caplog.at_level(logging.INFO, logger="ingest"):
        result = ingest.run(["005930", "000660"], client, write)

    assert [s.rcept_no for s in result.ingested] == ["1", "2", "3"]
    assert result.failed == []
    assert set(write.written) == {"1", "2", "3"}
    first = next(e for e in _events(caplog) if e["event"] == "filing_ingested")
    assert first["chunks"] == write.written["1"] > 0
    assert first["sections"] == 4
    assert first["tables"] == 2
    assert first["pages"] >= 1
    assert first["downloaded"] is True
    assert first["financial_lines"] == write.lines["1"] == 1
    assert first["basis"] == "연결"
    assert "seconds" in first


def test_a_rerun_uses_the_cache(tmp_path, caplog):
    client = FakeClient(tmp_path, {"005930": [_filing("1", 2025)]})
    ingest.run(["005930"], client, Recorder())

    with caplog.at_level(logging.INFO, logger="ingest"):
        ingest.run(["005930"], client, Recorder())

    filing = next(e for e in _events(caplog) if e["event"] == "filing_ingested")
    assert filing["downloaded"] is False
    finished = next(e for e in _events(caplog) if e["event"] == "run_finished")
    assert finished["downloads"] == 0


def test_a_failing_filing_is_reported_and_the_rest_continue(tmp_path, caplog):
    client = FakeClient(
        tmp_path, {"005930": [_filing("1", 2025), _filing("2", 2024)]}, broken=frozenset({"1"})
    )
    write = Recorder()

    with caplog.at_level(logging.INFO, logger="ingest"):
        result = ingest.run(["005930"], client, write)

    assert result.failed == ["1"]
    assert set(write.written) == {"2"}
    failed = next(e for e in _events(caplog) if e["event"] == "filing_failed")
    assert failed["rcept_no"] == "1"
    assert failed["error_type"] == "ConnectionError"


def test_a_failing_company_is_reported_and_the_rest_continue(tmp_path, caplog):
    client = FakeClient(tmp_path, {"000660": [_filing("3", 2025, corp_code="00164779")]})

    with caplog.at_level(logging.INFO, logger="ingest"):
        result = ingest.run(["999999", "000660"], client, Recorder())

    assert result.failed == ["999999"]
    assert [s.rcept_no for s in result.ingested] == ["3"]
    assert result.corp_codes == ["corp-000660"]  # only the company that resolved gets embedded
    assert any(e["event"] == "company_failed" and e["stock_code"] == "999999" for e in _events(caplog))


def test_log_lines_are_json_with_run_id_and_entry_point():
    formatter = ingest.JsonFormatter(run_id="run-1", entry_point="cli")
    record = logging.LogRecord("ingest", logging.INFO, __file__, 1, "filing_ingested", None, None)
    record.fields = {"rcept_no": "1", "chunks": 5}

    line = json.loads(formatter.format(record))

    assert line["event"] == "filing_ingested"
    assert line["level"] == "info"
    assert line["run_id"] == "run-1"
    assert line["entry_point"] == "cli"
    assert line["chunks"] == 5


def test_rejects_a_stock_code_that_is_not_six_digits():
    with pytest.raises(SystemExit):
        ingest.parse_args(["5930"])


def test_main_defaults_to_the_whole_corpus_and_exits_nonzero_on_failure(tmp_path, monkeypatch):
    seen: dict = {}

    class FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_run(codes, client, sink, protected):
        seen["codes"] = codes
        seen["protected"] = protected
        return ingest.RunResult(ingested=[], failed=["x"])

    monkeypatch.setattr(ingest, "DartClient", lambda: object())
    monkeypatch.setattr(ingest.store, "connect", FakeConn)
    monkeypatch.setattr(ingest, "run", fake_run)

    assert ingest.main([]) == 1
    assert seen["codes"] == [c.stock_code for c in ingest.COMPANIES]
    assert seen["protected"] == ingest.snapshot_receipts()


def test_a_filing_without_financials_is_still_ingested_with_a_warning(tmp_path, caplog):
    client = FakeClient(tmp_path, {"005930": [_filing("1", 2025)]})
    client.no_financials.add("00126380")  # the filing's corp_code
    write = Recorder()

    with caplog.at_level(logging.INFO, logger="ingest"):
        result = ingest.run(["005930"], client, write)

    assert result.failed == []
    assert write.lines["1"] == 0
    assert any(e["event"] == "financials_missing" and e["rcept_no"] == "1" for e in _events(caplog))


def test_a_filing_served_by_an_earlier_version_is_stored_under_that_version(tmp_path, caplog):
    final = replace(_filing("20260515002339", 2025), report_name="[첨부정정]사업보고서 (2025.12)")
    original = replace(_filing("20260318001439", 2025), filing_date="2026-03-18")
    client = FakeClient(tmp_path, {"089590": [final]})
    client.fallbacks[final.rcept_no] = original
    writer = Recorder()

    with caplog.at_level(logging.INFO, logger=ingest.log.name):
        result = ingest.run(["089590"], client, writer)

    assert list(writer.written) == ["20260318001439"]
    assert [s.rcept_no for s in result.ingested] == ["20260318001439"]
    assert not result.failed


def test_a_filing_whose_parse_misses_sections_fails_and_is_not_written(tmp_path, caplog):
    trapped = (
        "<DOCUMENT><BODY><SECTION-1><TITLE>I. 개요</TITLE><P>본문"
        "<SECTION-2><TITLE>2. 사업</TITLE><P>내용</P></SECTION-2></P></SECTION-1></BODY></DOCUMENT>"
    )
    client = FakeClient(tmp_path, {"005930": [_filing("R2025", 2025), _filing("R2024", 2024)]})
    client.documents["R2025"] = trapped.encode()
    writer = Recorder()

    with caplog.at_level(logging.INFO, logger=ingest.log.name):
        result = ingest.run(["005930"], client, writer)

    assert list(writer.written) == ["R2024"]
    assert result.failed == ["R2025"]
    failed = [e for e in _events(caplog) if e["event"] == "filing_failed"]
    assert failed[0]["error_type"] == "IncompleteParse"
    assert "sections: 1 of 2 reached" in failed[0]["error"]


def test_an_event_filing_is_ingested_without_asking_for_financials(tmp_path, caplog):
    # 주요사항보고서 have no structured financials (ADR 0019): no fetch, no warning.
    event = Filing(
        "20260821000616",
        "주요사항보고서(자기주식취득결정)",
        "2026-08-21",
        None,
        "corp-005930",
        "삼성전자",
        "주요사항보고서",
        None,
        event_type="자기주식취득결정",
    )
    client = FakeClient(tmp_path, {"005930": [event]})
    client.documents[event.rcept_no] = (FIXTURE.parent / "report_event_small.xml").read_bytes()
    asked: list = []
    client.financial_statements = lambda *args: asked.append(args) or []
    write = Recorder()

    with caplog.at_level(logging.INFO, logger="ingest"):
        result = ingest.run(["005930"], client, write)

    assert result.failed == []
    assert asked == []
    assert write.written[event.rcept_no] > 0
    assert write.lines[event.rcept_no] == 0
    assert "financials_missing" not in [e["event"] for e in _events(caplog)]
    stats = result.ingested[0]
    assert (stats.basis, stats.financial_lines, stats.sections) == (None, 0, 2)


# ---- the rolling rule: filings that left the corpus are removed (ADR 0013, 0019) ----


def test_a_company_whose_filings_all_loaded_is_pruned_to_them(tmp_path, caplog):
    client = FakeClient(tmp_path, {"005930": [_filing("2", 2025), _filing("3", 2024)]})
    sink = Recorder(stored={"corp-005930": ["1", "2", "3"]})  # "1": FY2022, out of the window now

    with caplog.at_level(logging.INFO, logger=ingest.log.name):
        ingest.run(["005930"], client, sink)

    assert sink.pruned == [("corp-005930", ["2", "3"])]
    pruned = next(e for e in _events(caplog) if e["event"] == "filings_pruned")
    assert (pruned["stock_code"], pruned["removed"]) == ("005930", ["1"])


def test_filings_in_the_eval_snapshot_are_never_pruned(tmp_path, caplog):
    client = FakeClient(tmp_path, {"005930": [_filing("2", 2025), _filing("3", 2024)]})
    sink = Recorder(stored={"corp-005930": ["1", "2", "3"]})  # "1" left the corpus, but the eval uses it

    with caplog.at_level(logging.INFO, logger=ingest.log.name):
        ingest.run(["005930"], client, sink, protected=frozenset({"1", "2"}))

    assert sink.pruned == [("corp-005930", ["2", "3", "1"])]
    assert not [e for e in _events(caplog) if e["event"] == "filings_pruned"]


def test_snapshot_receipts_come_from_the_snapshot_file(tmp_path):
    path = tmp_path / "corpus_snapshot.json"
    assert snapshot_receipts(path) == frozenset()

    path.write_text(json.dumps({"as_of": "2026-11-25", "filings": [{"rcept_no": "1"}, {"rcept_no": "2"}]}))

    assert snapshot_receipts(path) == frozenset({"1", "2"})


def test_a_company_with_a_failed_filing_is_not_pruned(tmp_path, caplog):
    # The failed filing's stored version must survive, and so must everything else of that company.
    client = FakeClient(
        tmp_path,
        {"005930": [_filing("1", 2025), _filing("2", 2024)], "000660": [_filing("3", 2025, "00164779")]},
        broken=frozenset({"2"}),
    )
    sink = Recorder()

    with caplog.at_level(logging.INFO, logger=ingest.log.name):
        ingest.run(["005930", "000660"], client, sink)

    assert sink.pruned == [("corp-000660", ["3"])]


def test_pruning_keeps_the_earlier_version_that_was_stored(tmp_path):
    final = replace(_filing("20260515002339", 2025), report_name="[첨부정정]사업보고서 (2025.12)")
    original = replace(_filing("20260318001439", 2025), filing_date="2026-03-18")
    client = FakeClient(tmp_path, {"089590": [final]})
    client.fallbacks[final.rcept_no] = original
    sink = Recorder()

    ingest.run(["089590"], client, sink)

    assert sink.pruned == [("corp-089590", ["20260318001439"])]


def test_a_failed_prune_is_reported_and_the_run_fails(tmp_path, caplog):
    class BrokenPrune(Recorder):
        def prune(self, corp_code, keep):
            raise RuntimeError("database went away")

    client = FakeClient(tmp_path, {"005930": [_filing("1", 2025)]})

    with caplog.at_level(logging.INFO, logger=ingest.log.name):
        result = ingest.run(["005930"], client, BrokenPrune())

    assert result.failed == ["005930"]
    failed = next(e for e in _events(caplog) if e["event"] == "prune_failed")
    assert failed["error"] == "database went away"


def test_the_database_sink_hands_writes_and_prunes_to_the_store(monkeypatch):
    calls = []
    monkeypatch.setattr(ingest.store, "replace_filing", lambda *args: calls.append(("replace", *args)))
    monkeypatch.setattr(ingest.store, "prune_filings", lambda *args: calls.append(("prune", *args)) or ["9"])
    sink = ingest.DbSink(conn="conn")
    filing = _filing("1", 2025)

    sink.write(filing, [], [])
    assert sink.prune("corp", ["1"]) == ["9"]
    assert calls == [("replace", "conn", filing, [], []), ("prune", "conn", "corp", ["1"])]


def test_search_statistics_are_refreshed_once_after_the_run(tmp_path):
    client = FakeClient(tmp_path, {"005930": [_filing("1", 2025)], "000660": [_filing("2", 2025)]})
    sink = Recorder()

    ingest.run(["005930", "000660"], client, sink)

    assert sink.refreshes == 1


def test_search_statistics_are_refreshed_even_when_a_filing_failed(tmp_path):
    client = FakeClient(tmp_path, {"005930": [_filing("1", 2025)]})
    client.documents["1"] = b"<not a report"
    sink = Recorder()

    result = ingest.run(["005930"], client, sink)

    assert result.failed == ["1"]
    assert sink.refreshes == 1


def test_a_failed_statistics_refresh_is_reported_and_the_run_fails(tmp_path, caplog):
    class BrokenRefresh(Recorder):
        def refresh_search_stats(self):
            raise RuntimeError("database went away")

    client = FakeClient(tmp_path, {"005930": [_filing("1", 2025)]})

    with caplog.at_level(logging.INFO, logger=ingest.log.name):
        result = ingest.run(["005930"], client, BrokenRefresh())

    assert result.failed == ["search_stats"]
    failed = next(e for e in _events(caplog) if e["event"] == "search_stats_failed")
    assert failed["error"] == "database went away"


def test_the_database_sink_refreshes_the_keyword_statistics(monkeypatch):
    calls = []
    monkeypatch.setattr(ingest.store, "refresh_keyword_stats", lambda conn: calls.append(conn))

    ingest.DbSink(conn="conn").refresh_search_stats()

    assert calls == ["conn"]


class _MainClient:
    def find_company_by_stock_code(self, code):
        return Company(corp_code=f"corp-{code}", corp_name="회사", stock_code=code)


def _wire_embed_main(monkeypatch, embed_result, failed=()):
    """main with the ingest run stubbed (every code resolves except those in `failed`); returns what
    the embed step was called with."""
    seen: dict = {}

    class FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_embed(conn, corp_codes, device=None):
        seen["corp_codes"] = list(corp_codes)
        seen["device"] = device
        if isinstance(embed_result, Exception):
            raise embed_result
        return embed_result

    monkeypatch.setattr(ingest, "DartClient", _MainClient)
    monkeypatch.setattr(ingest.store, "connect", FakeConn)

    def fake_run(codes, client, sink, protected):
        ok = [c for c in codes if c not in failed]
        return ingest.RunResult(failed=list(failed), corp_codes=[f"corp-{c}" for c in ok])

    monkeypatch.setattr(ingest, "run", fake_run)
    monkeypatch.setattr("backend.ingest.embed.embed_companies", fake_embed)
    monkeypatch.setattr(
        "backend.ingest.report_facts.load", lambda conn, client, corps: ({}, [])
    )  # task 6b.10d
    return seen


def test_main_embeds_the_new_chunks_of_the_companies_it_ingested(monkeypatch):
    seen = _wire_embed_main(monkeypatch, embed_result=True)
    assert ingest.main(["005930", "--device", "mps"]) == 0
    assert seen == {"corp_codes": ["corp-005930"], "device": "mps"}


def test_main_exits_1_when_chunks_are_left_without_a_vector(monkeypatch):
    _wire_embed_main(monkeypatch, embed_result=False)
    assert ingest.main(["005930"]) == 1


def test_main_without_the_embed_group_says_how_to_run_it_and_exits_1(monkeypatch, caplog):
    _wire_embed_main(monkeypatch, embed_result=ModuleNotFoundError("No module named 'sentence_transformers'"))
    with caplog.at_level(logging.INFO, logger="ingest"):
        assert ingest.main(["005930"]) == 1
    record = next(r for r in caplog.records if r.getMessage() == "embed_unavailable")
    assert record.levelno == logging.ERROR
    assert "--group embed" in record.fields["hint"]


def test_main_with_no_embed_skips_embedding_and_warns(monkeypatch, caplog):
    seen = _wire_embed_main(monkeypatch, embed_result=True)
    with caplog.at_level(logging.INFO, logger="ingest"):
        assert ingest.main(["005930", "--no-embed"]) == 0
    assert seen == {}
    assert any(r.getMessage() == "embed_skipped" and r.levelno == logging.WARNING for r in caplog.records)


def test_main_embeds_the_companies_that_resolved_when_another_failed(monkeypatch):
    seen = _wire_embed_main(monkeypatch, embed_result=True, failed=("999999",))

    assert ingest.main(["005930", "999999"]) == 1  # the failed company still fails the run
    assert seen["corp_codes"] == ["corp-005930"]


def test_main_embeds_nothing_when_no_company_resolved(monkeypatch, caplog):
    """An empty list means every chunk to the embed job: it must never be passed by the ingest."""
    seen = _wire_embed_main(monkeypatch, embed_result=True, failed=("999999",))

    with caplog.at_level(logging.INFO, logger="ingest"):
        assert ingest.main(["999999"]) == 1
    assert seen == {}
    assert any(r.getMessage() == "embed_nothing_loaded" for r in caplog.records)


def test_an_unexpected_embed_error_is_logged_and_the_run_fails(monkeypatch, caplog):
    _wire_embed_main(monkeypatch, embed_result=RuntimeError("model crashed"))

    with caplog.at_level(logging.INFO, logger="ingest"):
        assert ingest.main(["005930"]) == 1
    record = next(r for r in caplog.records if r.getMessage() == "embed_failed")
    assert record.levelno == logging.ERROR
    assert record.fields["error_type"] == "RuntimeError"


def test_a_registry_mismatch_is_logged_as_an_embed_failure(monkeypatch, caplog):
    from backend.ingest.embed import RegistryMismatch

    _wire_embed_main(monkeypatch, embed_result=RegistryMismatch("embedding_models row 1 is ..."))

    with caplog.at_level(logging.INFO, logger="ingest"):
        assert ingest.main(["005930"]) == 1
    record = next(r for r in caplog.records if r.getMessage() == "embed_failed")
    assert record.fields["error_type"] == "RegistryMismatch"


# ---- re-chunking the stored filings from the cache (task 6b.3) ----------------------------------


def _cache(tmp_path: Path, rcept_no: str, xml: bytes | None = None) -> None:
    with zipfile.ZipFile(tmp_path / f"{rcept_no}.zip", "w") as zf:
        zf.writestr(f"{rcept_no}.xml", xml or FIXTURE.read_bytes())


def test_rechunk_rewrites_each_stored_filings_chunks_from_its_cached_zip(tmp_path, caplog):
    stored = [_filing("R2025", 2025), _filing("R2024", 2024)]
    for f in stored:
        _cache(tmp_path, f.rcept_no)
    writer = Recorder()

    with caplog.at_level(logging.INFO, logger=ingest.log.name):
        result = ingest.rechunk(stored, tmp_path, writer)

    assert sorted(writer.written) == ["R2024", "R2025"] and all(writer.written.values())
    assert writer.lines == {}  # financial lines are never touched
    assert not result.failed and result.corp_codes == ["00126380"]
    assert writer.refreshes == 1
    finished = next(e for e in _events(caplog) if e["event"] == "run_finished")
    assert finished["mode"] == "rechunk" and finished["filings"] == 2


def test_rechunk_fails_a_filing_with_no_cached_zip_and_never_downloads(tmp_path, caplog):
    stored = [_filing("R2025", 2025), _filing("R2024", 2024)]
    _cache(tmp_path, "R2024")
    writer = Recorder()

    with caplog.at_level(logging.INFO, logger=ingest.log.name):
        result = ingest.rechunk(stored, tmp_path, writer)

    assert list(writer.written) == ["R2024"]
    assert result.failed == ["R2025"]
    failed = next(e for e in _events(caplog) if e["event"] == "filing_failed")
    assert failed["error_type"] == "FileNotFoundError"
    assert not any(p.name == "R2025.zip" for p in tmp_path.iterdir())


def test_rechunk_never_writes_a_partial_parse(tmp_path):
    trapped = (
        "<DOCUMENT><BODY><SECTION-1><TITLE>I. 개요</TITLE><P>본문"
        "<SECTION-2><TITLE>2. 사업</TITLE><P>내용</P></SECTION-2></P></SECTION-1></BODY></DOCUMENT>"
    )
    _cache(tmp_path, "R2025", trapped.encode())
    writer = Recorder()

    result = ingest.rechunk([_filing("R2025", 2025)], tmp_path, writer)

    assert writer.written == {} and result.failed == ["R2025"]


class ChunkRecorder(Recorder):
    def __init__(self):
        super().__init__()
        self.chunks: dict[str, list] = {}

    def write(self, filing, chunks, lines):
        self.chunks[filing.rcept_no] = chunks

    def rewrite_chunks(self, filing, chunks):
        self.chunks[filing.rcept_no] = chunks


def test_a_rechunk_stores_the_same_chunks_a_full_ingest_stores(tmp_path):
    """Contract: the stored Filing row (the version whose document was stored) chunks as the ingest did,
    for a regular filing served by an earlier version and for an event filing."""
    final = replace(_filing("20260515002339", 2025), report_name="[첨부정정]사업보고서 (2025.12)")
    original = replace(_filing("20260318001439", 2025), filing_date="2026-03-18")
    event = Filing(
        "20260821000001", "주요사항보고서(자기주식취득결정)", "2026-08-21", None, "00126380",
        "테스트전자", "주요사항보고서", None, "자기주식취득결정",
    )  # fmt: skip
    client = FakeClient(tmp_path, {"005930": [final, event]})
    client.fallbacks[final.rcept_no] = original
    client.documents[event.rcept_no] = (FIXTURE.parent / "report_event_small.xml").read_bytes()
    ingested, rechunked = ChunkRecorder(), ChunkRecorder()

    ingest.run(["005930"], client, ingested)
    ingest.rechunk([original, event], tmp_path, rechunked)

    assert sorted(ingested.chunks) == [original.rcept_no, event.rcept_no]
    assert rechunked.chunks == ingested.chunks


def _wire_rechunk_main(monkeypatch, before, after, embed_result=True):
    """main --rechunk with the store stubbed: `before` and `after` are the stored filings read at
    the start and the end. Returns what was re-chunked and embedded."""
    seen: dict = {"reads": 0}

    class FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def stored_filings(conn):
        seen["reads"] += 1
        return before if seen["reads"] == 1 else after

    def financial_line_count(conn):
        seen["reads_fin"] = seen.get("reads_fin", 0) + 1
        return 10 if seen["reads_fin"] == 1 else seen.get("fin_after", 10)

    def fake_rechunk(filings, raw_dir, sink):
        seen["rechunked"] = [f.rcept_no for f in filings]
        return ingest.RunResult(corp_codes=sorted({f.corp_code for f in filings}))

    def no_dart(*a, **k):
        raise AssertionError("--rechunk must not build a DART client")

    def fake_embed(conn, corp_codes, device=None):
        seen["embedded"] = list(corp_codes)
        return embed_result

    monkeypatch.setattr(ingest, "DartClient", no_dart)
    monkeypatch.setattr(ingest.store, "connect", FakeConn)
    monkeypatch.setattr(ingest.store, "stored_filings", stored_filings)
    monkeypatch.setattr(ingest.store, "financial_line_count", financial_line_count)
    monkeypatch.setattr(ingest, "rechunk", fake_rechunk)
    monkeypatch.setattr("backend.ingest.embed.embed_companies", fake_embed)
    monkeypatch.setattr(
        "backend.ingest.report_facts.load", lambda conn, client, corps: ({}, [])
    )  # task 6b.10d
    return seen


def test_main_rechunk_rewrites_every_stored_filing_without_dart_and_embeds_them(monkeypatch, caplog):
    stored = [_filing("R1", 2025, "A"), _filing("R2", 2024, "B")]
    seen = _wire_rechunk_main(monkeypatch, stored, stored)

    with caplog.at_level(logging.INFO, logger=ingest.log.name):
        assert ingest.main(["--rechunk"]) == 0

    assert seen["rechunked"] == ["R1", "R2"] and seen["embedded"] == ["A", "B"]
    checked = next(e for e in _events(caplog) if e["event"] == "receipts_checked")
    assert checked == checked | {"before": 2, "after": 2, "unchanged": True}


def test_main_rechunk_fails_when_the_stored_receipts_changed(monkeypatch, caplog):
    stored = [_filing("R1", 2025, "A"), _filing("R2", 2024, "B")]
    _wire_rechunk_main(monkeypatch, stored, stored[:1])

    with caplog.at_level(logging.INFO, logger=ingest.log.name):
        assert ingest.main(["--rechunk"]) == 1

    checked = next(e for e in _events(caplog) if e["event"] == "receipts_checked")
    assert checked["unchanged"] is False and checked["missing"] == ["R2"]


def test_main_rechunk_fails_when_the_financial_lines_changed(monkeypatch, caplog):
    stored = [_filing("R1", 2025, "A")]
    seen = _wire_rechunk_main(monkeypatch, stored, stored)
    seen["fin_after"] = 9

    with caplog.at_level(logging.INFO, logger=ingest.log.name):
        assert ingest.main(["--rechunk"]) == 1

    checked = next(e for e in _events(caplog) if e["event"] == "receipts_checked")
    assert (checked["financial_lines_before"], checked["financial_lines_after"]) == (10, 9)


def test_main_rechunk_fails_when_nothing_is_stored(monkeypatch, caplog):
    seen = _wire_rechunk_main(monkeypatch, [], [])

    with caplog.at_level(logging.INFO, logger=ingest.log.name):
        assert ingest.main(["--rechunk"]) == 1

    assert "rechunked" not in seen
    assert any(e["event"] == "rechunk_nothing_stored" for e in _events(caplog))


@pytest.mark.parametrize("argv", [["--rechunk", "005930"], ["--rechunk", "--no-embed"]])
def test_main_rechunk_takes_no_stock_codes_and_always_embeds(argv, capsys, monkeypatch):
    def no_db():
        raise AssertionError("refused arguments must never reach the database")

    monkeypatch.setattr(ingest.store, "connect", no_db)
    with pytest.raises(SystemExit):
        ingest.main(argv)
    assert "--rechunk" in capsys.readouterr().err


def test_report_facts_load_after_ingest_and_a_failure_is_reported(monkeypatch, caplog):
    from backend.ingest import __main__ as ingest
    from backend.ingest import report_facts

    calls = []
    monkeypatch.setattr(
        report_facts, "load", lambda conn, client, corps: calls.append(corps) or ({"empSttus": 3}, [])
    )
    assert ingest._load_report_facts(None, None, ["00126380"]) is True
    assert calls == [["00126380"]]
    assert ingest._load_report_facts(None, None, []) is True and len(calls) == 1

    def boom(conn, client, corps):
        raise RuntimeError("db down")

    monkeypatch.setattr(report_facts, "load", boom)
    assert ingest._load_report_facts(None, None, ["00126380"]) is False

    monkeypatch.setattr(report_facts, "load", lambda conn, client, corps: ({"empSttus": 3}, ["00126380"]))
    assert ingest._load_report_facts(None, None, ["00126380"]) is False  # a company that failed


def test_main_exits_1_when_report_facts_fail_to_load(monkeypatch):
    _wire_embed_main(monkeypatch, embed_result=True)

    def boom(conn, client, corps):
        raise RuntimeError("db down")

    monkeypatch.setattr("backend.ingest.report_facts.load", boom)
    assert ingest.main(["005930"]) == 1
