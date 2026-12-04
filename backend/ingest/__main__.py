"""Ingest command: corpus filings → parsed report → chunks, plus DART's structured financials → Postgres.

Corpus filings are each company's regular reports and its 주요사항보고서 (event filings, which
have no structured financials).

Run (local stack up, SUPABASE_DB_URL in .env):
    uv run --group embed python -m backend.ingest                  # every company in corpus.py
    uv run --group embed python -m backend.ingest 005930 000660    # given stock codes

Re-running replaces each filing's rows and reuses cached downloads in data/raw/. Once every
filing of a company has loaded, its stored filings that left the corpus are deleted (the rolling
rule, ADR 0013, 0019); a company with a failed filing keeps everything until a clean run. Filings
in the eval's corpus snapshot (evals/corpus_snapshot.json) are never deleted (task 3.3).
Logs one JSON line per event on stderr; questions they answer:
  - Did every filing load? (`filing_ingested` / `filing_failed`, `run_finished`)
  - Why did one fail? (`error_type`, `error`, `traceback`)
  - Did a rerun spend DART calls on documents? (`downloaded`, `downloads`)
  - Which filings rolled out of the corpus? (`filings_pruned`)
  - Is keyword search ranking against the stored corpus? (`search_stats_refreshed` / `search_stats_failed`)
  - Were the companies' DART report facts refilled? (`report_facts_loaded` / `report_facts_failed`)
  - Does every stored chunk of these companies have a vector? (`embed_finished`, `vectors_checked`,
    `embed_unavailable`, `embed_skipped`)
After loading, the companies' new and changed chunks are embedded (backend/ingest/embed.py), which
needs the `embed` dependency group: `uv run --group embed python -m backend.ingest`; `--no-embed`
skips it.
Exits 1 when any company or filing failed, or a chunk was left without a vector.

`--rechunk` (task 6b.3) re-chunks every stored filing from its cached ZIP in data/raw/ after a
chunker change, with no DART call: no new or corrected filing enters, nothing is pruned, filing rows
and financial lines stay, and a filing with no cached ZIP fails. It checks the stored receipts are
the same set afterwards (`receipts_checked`), then refreshes the keyword statistics and embeds the
changed chunks as above.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
import traceback
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

import psycopg

from backend.ingest import financials, store
from backend.ingest.chunker import Chunk, chunk_report
from backend.ingest.corpus import COMPANIES, snapshot_receipts
from backend.ingest.dart_client import RAW_DIR, DartClient, Filing, pick_main_document
from backend.ingest.dart_xml import ParsedReport, parse_report
from backend.ingest.financials import FinancialLine

log = logging.getLogger("ingest")


class Sink(Protocol):
    """Where ingested filings go: the database in `main`, a recorder in tests."""

    def write(self, filing: Filing, chunks: list[Chunk], lines: list[FinancialLine]) -> None: ...

    def prune(self, corp_code: str, keep: Sequence[str]) -> list[str]:
        """Delete the company's stored filings not in `keep`; return the receipts removed."""
        ...

    def refresh_search_stats(self) -> None:
        """Recount the keyword-search statistics over what is stored now (ADR 0027)."""
        ...

    def rewrite_chunks(self, filing: Filing, chunks: list[Chunk]) -> None:
        """Replace a stored filing's chunks only (task 6b.3's re-chunk)."""
        ...


@dataclass
class DbSink:
    conn: psycopg.Connection

    def write(self, filing: Filing, chunks: list[Chunk], lines: list[FinancialLine]) -> None:
        store.replace_filing(self.conn, filing, chunks, lines)

    def prune(self, corp_code: str, keep: Sequence[str]) -> list[str]:
        return store.prune_filings(self.conn, corp_code, keep)

    def refresh_search_stats(self) -> None:
        store.refresh_keyword_stats(self.conn)

    def rewrite_chunks(self, filing: Filing, chunks: list[Chunk]) -> None:
        store.replace_chunks(self.conn, filing, chunks)


class JsonFormatter(logging.Formatter):
    """One JSON object per line: event name, run id, entry point, then the event's fields."""

    def __init__(self, run_id: str, entry_point: str):
        super().__init__()
        self.run_id = run_id
        self.entry_point = entry_point

    def format(self, record: logging.LogRecord) -> str:
        line = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "event": record.getMessage(),
            "run_id": self.run_id,
            "entry_point": self.entry_point,
            **getattr(record, "fields", {}),
        }
        return json.dumps(line, ensure_ascii=False)


def _event(level: int, event: str, **fields) -> None:
    log.log(level, event, extra={"fields": fields})


def _error_fields(exc: Exception) -> dict:
    return {
        "error_type": type(exc).__name__,
        "error": str(exc)[:500],
        "traceback": "".join(traceback.format_exception(exc))[-2000:],
    }


class IncompleteParse(RuntimeError):
    """Raw sections or tables in the report never reached the parser's output."""


@dataclass(frozen=True)
class FilingStats:
    rcept_no: str
    company: str
    report_name: str
    sections: int
    tables: int
    chunks: int
    pages: int
    financial_lines: int
    basis: str | None  # 연결 or 별도 statements; None when DART has none
    downloaded: bool  # False when the ZIP came from the cache
    seconds: float


@dataclass
class RunResult:
    ingested: list[FilingStats] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)  # stock codes or receipt numbers
    corp_codes: list[str] = field(default_factory=list)  # companies that resolved: what gets embedded
    rechunked: list[str] = field(default_factory=list)  # receipts whose chunks a re-chunk rewrote
    chunks: int = 0  # chunks a re-chunk wrote


def ingest_filing(client: DartClient, filing: Filing, sink: Sink) -> FilingStats:
    start = time.monotonic()
    calls_before = client.calls_made
    filing, zip_path = client.download_document(filing)  # may be an earlier version (task 2.8)
    downloaded = client.calls_made > calls_before
    report, chunks = _parse_and_chunk(filing, zip_path)
    basis, lines = None, []
    if filing.event_type is None:  # 주요사항보고서 have no structured financials (ADR 0019)
        basis, items = financials.fetch_statements(client, filing)
        lines = financials.financial_lines(filing, basis, items) if basis else []
    if not lines and filing.event_type is None:
        _event(
            logging.WARNING, "financials_missing", rcept_no=filing.rcept_no, report_name=filing.report_name
        )
    sink.write(filing, chunks, lines)
    return FilingStats(
        rcept_no=filing.rcept_no,
        company=filing.corp_name,
        report_name=filing.report_name,
        sections=len(report.sections),
        tables=report.table_count,
        chunks=len(chunks),
        pages=max((c.page_end for c in chunks), default=0),
        financial_lines=len(lines),
        basis=basis,
        downloaded=downloaded,
        seconds=round(time.monotonic() - start, 2),
    )


def _parse_and_chunk(filing: Filing, zip_path: Path) -> tuple[ParsedReport, list[Chunk]]:
    _, xml_bytes, _ = pick_main_document(zip_path, filing.rcept_no)
    report = parse_report(xml_bytes)
    if report.coverage_gaps:  # never replace a stored filing with a partial parse
        raise IncompleteParse(f"{filing.report_name}: " + "; ".join(report.coverage_gaps))
    return report, chunk_report(report, filing)


def rechunk(filings: Sequence[Filing], raw_dir: Path, sink: Sink) -> RunResult:
    """Rewrite each stored filing's chunks from its cached ZIP (task 6b.3); never calls DART. A filing
    with no ZIP, or one that fails to parse whole, keeps its old chunks and is reported."""
    result = RunResult()
    start = time.monotonic()
    for filing in filings:
        began = time.monotonic()
        try:
            zip_path = raw_dir / f"{filing.rcept_no}.zip"
            if not zip_path.exists():
                raise FileNotFoundError(f"no cached ZIP for {filing.rcept_no} in {raw_dir}")
            _, chunks = _parse_and_chunk(filing, zip_path)
            sink.rewrite_chunks(filing, chunks)
        except Exception as exc:
            _event(
                logging.ERROR,
                "filing_failed",
                rcept_no=filing.rcept_no,
                report_name=filing.report_name,
                **_error_fields(exc),
            )
            result.failed.append(filing.rcept_no)
            continue
        _event(
            logging.INFO,
            "filing_rechunked",
            rcept_no=filing.rcept_no,
            company=filing.corp_name,
            chunks=len(chunks),
            seconds=round(time.monotonic() - began, 2),
        )
        result.rechunked.append(filing.rcept_no)
        if filing.corp_code not in result.corp_codes:
            result.corp_codes.append(filing.corp_code)
        result.chunks += len(chunks)
    _refresh_search_stats(sink, result)
    _event(
        logging.INFO,
        "run_finished",
        mode="rechunk",
        filings=len(result.rechunked),
        failed=result.failed,
        chunks=result.chunks,
        seconds=round(time.monotonic() - start, 1),
    )
    return result


def run(
    stock_codes: Iterable[str], client: DartClient, sink: Sink, protected: frozenset[str] = frozenset()
) -> RunResult:
    """Ingest every corpus filing of each company, then prune the company's filings that left
    the corpus if all of them loaded, except `protected` ones (the eval snapshot's). A failure is
    logged and the rest continue."""
    result = RunResult()
    start = time.monotonic()
    for stock_code in stock_codes:
        try:
            company = client.find_company_by_stock_code(stock_code)
            filings = client.corpus_filings(company.corp_code)
        except Exception as exc:
            _event(logging.ERROR, "company_failed", stock_code=stock_code, **_error_fields(exc))
            result.failed.append(stock_code)
            continue
        result.corp_codes.append(company.corp_code)
        _event(logging.INFO, "company_started", stock_code=stock_code, filings=len(filings))
        stored: list[str] = []  # receipts as stored: an earlier version stands in for some finals
        complete = True
        for filing in filings:
            try:
                stats = ingest_filing(client, filing, sink)
            except Exception as exc:
                _event(
                    logging.ERROR,
                    "filing_failed",
                    stock_code=stock_code,
                    rcept_no=filing.rcept_no,
                    report_name=filing.report_name,
                    **_error_fields(exc),
                )
                result.failed.append(filing.rcept_no)
                complete = False
                continue
            _event(logging.INFO, "filing_ingested", stock_code=stock_code, **asdict(stats))
            result.ingested.append(stats)
            stored.append(stats.rcept_no)
        if complete and stored:
            keep = stored + sorted(protected - set(stored))
            _prune(sink, company.corp_code, keep, stock_code, result)
    _refresh_search_stats(sink, result)
    _event(
        logging.INFO,
        "run_finished",
        filings=len(result.ingested),
        failed=result.failed,
        chunks=sum(s.chunks for s in result.ingested),
        financial_lines=sum(s.financial_lines for s in result.ingested),
        downloads=sum(s.downloaded for s in result.ingested),
        seconds=round(time.monotonic() - start, 1),
    )
    return result


def _prune(sink: Sink, corp_code: str, keep: list[str], stock_code: str, result: RunResult) -> None:
    try:
        removed = sink.prune(corp_code, keep)
    except Exception as exc:
        _event(logging.ERROR, "prune_failed", stock_code=stock_code, **_error_fields(exc))
        result.failed.append(stock_code)
        return
    if removed:
        _event(logging.INFO, "filings_pruned", stock_code=stock_code, removed=removed)


def _refresh_search_stats(sink: Sink, result: RunResult) -> None:
    """Always runs, even after failures: whatever is stored now is what search ranks against."""
    start = time.monotonic()
    try:
        sink.refresh_search_stats()
    except Exception as exc:
        _event(logging.ERROR, "search_stats_failed", **_error_fields(exc))
        result.failed.append("search_stats")
        return
    _event(logging.INFO, "search_stats_refreshed", seconds=round(time.monotonic() - start, 1))


def _stock_code(value: str) -> str:
    if not re.fullmatch(r"\d{6}", value):
        raise argparse.ArgumentTypeError(f"{value!r} is not a 6-digit stock code")
    return value


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m backend.ingest", description=__doc__.split("\n")[0])
    parser.add_argument("stock_codes", nargs="*", type=_stock_code, help="default: every corpus company")
    parser.add_argument("--no-embed", action="store_true", help="skip embedding the new chunks")
    parser.add_argument("--device", help="torch device for embedding, e.g. mps or cpu")
    parser.add_argument(
        "--rechunk", action="store_true", help="re-chunk every stored filing from data/raw/, no DART calls"
    )
    args = parser.parse_args(argv)
    if args.rechunk and args.stock_codes:
        parser.error("--rechunk re-chunks every stored filing; it takes no stock codes")
    if args.rechunk and args.no_embed:
        parser.error("--rechunk always embeds the changed chunks; it takes no --no-embed")
    return args


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter(run_id=uuid.uuid4().hex[:12], entry_point="cli"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)

    logging.getLogger("embed").addHandler(handler)  # the embed step's lines carry this run's id
    logging.getLogger("embed").setLevel(logging.INFO)

    if args.rechunk:
        return _rechunk_main(args)
    codes = args.stock_codes or [c.stock_code for c in COMPANIES]
    client = DartClient()
    with store.connect() as conn:
        result = run(codes, client, DbSink(conn), protected=snapshot_receipts())
        facts = _load_report_facts(conn, client, result.corp_codes)
        embedded = _embed_new_chunks(conn, result.corp_codes, args)
    return 1 if result.failed or not facts or not embedded else 0


def _load_report_facts(conn: psycopg.Connection, client: DartClient, corp_codes: Sequence[str]) -> bool:
    """Refill the loaded companies' report facts (task 6b.10d, ADR 0072): re-ingesting a filing deletes
    its facts with it. True when they loaded or there was nothing to load."""
    if not corp_codes:
        return True
    from backend.ingest import report_facts

    try:
        written, failed = report_facts.load(conn, client, corp_codes)
    except Exception as exc:
        _event(logging.ERROR, "report_facts_failed", **_error_fields(exc))
        return False
    _event(
        logging.ERROR if failed else logging.INFO,
        "report_facts_loaded",
        facts=sum(written.values()),
        by_item=written,
        failed=failed,
    )
    return not failed


def _rechunk_main(args: argparse.Namespace) -> int:
    with store.connect() as conn:
        before = store.stored_filings(conn)
        if not before:  # an empty or wrong database: nothing to re-chunk is a failure, not a success
            _event(logging.ERROR, "rechunk_nothing_stored")
            return 1
        lines_before = store.financial_line_count(conn)
        result = rechunk(before, RAW_DIR, DbSink(conn))
        after = {f.rcept_no for f in store.stored_filings(conn)}
        lines_after = store.financial_line_count(conn)
        receipts = {f.rcept_no for f in before}
        unchanged = after == receipts and lines_after == lines_before
        _event(
            logging.INFO if unchanged else logging.ERROR,
            "receipts_checked",
            before=len(receipts),
            after=len(after),
            unchanged=unchanged,
            missing=sorted(receipts - after),
            added=sorted(after - receipts),
            financial_lines_before=lines_before,
            financial_lines_after=lines_after,
        )
        embedded = _embed_new_chunks(conn, result.corp_codes, args)
    return 1 if result.failed or not unchanged or not embedded else 0


EMBED_HINT = (
    "uv run --group embed python -m backend.ingest ... (or --no-embed, then python -m backend.ingest.embed)"
)


def _embed_new_chunks(conn: psycopg.Connection, corp_codes: Sequence[str], args) -> bool:
    """Give the resolved companies' new and changed chunks a vector (task 4.6), so hybrid search
    never runs on keyword search alone for them. True when none is left without one, or embedding
    was skipped or had nothing to do."""
    if args.no_embed:
        _event(logging.WARNING, "embed_skipped", hint="run python -m backend.ingest.embed")
        return True
    if not corp_codes:  # an empty list would mean every chunk to the embed job
        _event(logging.WARNING, "embed_nothing_loaded")
        return True
    from backend.ingest import embed  # imports this module; loaded only when needed

    try:
        return embed.embed_companies(conn, corp_codes, args.device)
    except ModuleNotFoundError as exc:
        _event(logging.ERROR, "embed_unavailable", error=str(exc), hint=EMBED_HINT)
    except Exception as exc:
        _event(logging.ERROR, "embed_failed", **_error_fields(exc))
    return False


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
