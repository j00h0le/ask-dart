"""Ingest command: corpus filings → parsed report → chunks, plus DART's structured financials → Postgres.

Corpus filings are each company's regular reports and its 주요사항보고서 (event filings, which
have no structured financials).

Run (local stack up, SUPABASE_DB_URL in .env):
    uv run python -m backend.ingest                  # every company in corpus.py
    uv run python -m backend.ingest 005930 000660    # given stock codes

Re-running replaces each filing's rows and reuses cached downloads in data/raw/.
Logs one JSON line per event on stderr; questions they answer:
  - Did every filing load? (`filing_ingested` / `filing_failed`, `run_finished`)
  - Why did one fail? (`error_type`, `error`, `traceback`)
  - Did a rerun spend DART calls on documents? (`downloaded`, `downloads`)
Exits 1 when any company or filing failed.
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
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

from backend.ingest import financials, store
from backend.ingest.chunker import Chunk, chunk_report
from backend.ingest.corpus import COMPANIES
from backend.ingest.dart_client import DartClient, Filing, pick_main_document
from backend.ingest.dart_xml import parse_report
from backend.ingest.financials import FinancialLine

log = logging.getLogger("ingest")

Writer = Callable[[Filing, list[Chunk], list[FinancialLine]], None]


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


def ingest_filing(client: DartClient, filing: Filing, write: Writer) -> FilingStats:
    start = time.monotonic()
    calls_before = client.calls_made
    filing, zip_path = client.download_document(filing)  # may be an earlier version (task 2.8)
    downloaded = client.calls_made > calls_before
    _, xml_bytes, _ = pick_main_document(zip_path, filing.rcept_no)
    report = parse_report(xml_bytes)
    if report.coverage_gaps:  # never replace a stored filing with a partial parse
        raise IncompleteParse(f"{filing.report_name}: " + "; ".join(report.coverage_gaps))
    chunks = chunk_report(report, filing)
    basis, lines = None, []
    if filing.event_type is None:  # 주요사항보고서 have no structured financials (ADR 0019)
        basis, items = financials.fetch_statements(client, filing)
        lines = financials.financial_lines(filing, basis, items) if basis else []
    if not lines and filing.event_type is None:
        _event(
            logging.WARNING, "financials_missing", rcept_no=filing.rcept_no, report_name=filing.report_name
        )
    write(filing, chunks, lines)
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


def run(stock_codes: Iterable[str], client: DartClient, write: Writer) -> RunResult:
    """Ingest every corpus filing of each company. A failure is logged and the rest continue."""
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
        _event(logging.INFO, "company_started", stock_code=stock_code, filings=len(filings))
        for filing in filings:
            try:
                stats = ingest_filing(client, filing, write)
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
                continue
            _event(logging.INFO, "filing_ingested", stock_code=stock_code, **asdict(stats))
            result.ingested.append(stats)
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


def _stock_code(value: str) -> str:
    if not re.fullmatch(r"\d{6}", value):
        raise argparse.ArgumentTypeError(f"{value!r} is not a 6-digit stock code")
    return value


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m backend.ingest", description=__doc__.split("\n")[0])
    parser.add_argument("stock_codes", nargs="*", type=_stock_code, help="default: every corpus company")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter(run_id=uuid.uuid4().hex[:12], entry_point="cli"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)

    codes = args.stock_codes or [c.stock_code for c in COMPANIES]
    client = DartClient()
    with store.connect() as conn:
        result = run(
            codes, client, lambda filing, chunks, lines: store.replace_filing(conn, filing, chunks, lines)
        )
    return 1 if result.failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
