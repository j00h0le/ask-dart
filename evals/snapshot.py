"""The corpus snapshot: the filings every eval runs on, and the "as of" date relative questions
resolve against (SPEC §12.1, ADR 0015). Committed as `evals/corpus_snapshot.json`; changing it
needs the owner's OK and starts a new results series.

The live corpus rolls forward, so the snapshot stays queryable two ways (owner's call, task 3.3):
ingest never prunes a snapshot filing (`backend.ingest.corpus.snapshot_receipts`), and every eval
search is limited to the snapshot's filings. `missing_filings` stops a run if one is gone anyway.

Write it once from what is stored now (local stack up, SUPABASE_DB_URL in .env):
    uv run python -m evals.snapshot --as-of 2026-11-25
It refuses to overwrite an existing snapshot unless given --replace.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

import psycopg

from backend.ingest import store
from backend.ingest.corpus import COMPANIES, EVAL_SNAPSHOT
from backend.ingest.dart_client import PERIOD_RE, REPORT_PERIODS, DartClient

SNAPSHOT_PATH = EVAL_SNAPSHOT


@dataclass(frozen=True)
class SnapshotFiling:
    rcept_no: str
    corp_code: str
    stock_code: str
    company: str
    report_name: str
    report_type: str
    filing_date: str  # ISO date, as DART filed it

    @property
    def period_key(self) -> str | None:
        """The period a regular report covers, as the test set writes it ("2025FY", "2026Q3");
        None for an event filing, which has a filing date instead."""
        months = REPORT_PERIODS.get(self.report_type)
        m = PERIOD_RE.search(self.report_name)
        if months is None or m is None or int(m.group(2)) not in months:
            return None
        return f"{m.group(1)}{months[int(m.group(2))]}"


@dataclass(frozen=True)
class Snapshot:
    as_of: date
    filings: tuple[SnapshotFiling, ...]

    @property
    def rcept_nos(self) -> tuple[str, ...]:
        return tuple(f.rcept_no for f in self.filings)

    @property
    def corp_codes(self) -> dict[str, str]:
        """Stock code -> DART corp code, for the companies in the snapshot."""
        return {f.stock_code: f.corp_code for f in self.filings}


def build_snapshot(
    rows: Iterable[tuple[str, str, str, str, str, date]], stock_codes: Mapping[str, str], as_of: date
) -> Snapshot:
    """A snapshot from stored filing rows (rcept_no, corp_code, company, report_name, report_type,
    filing_date) and a corp code -> stock code map. Sorted by company, then receipt number."""
    filings = []
    for rcept_no, corp_code, company, report_name, report_type, filing_date in rows:
        if corp_code not in stock_codes:
            raise ValueError(f"No stock code for {company} ({corp_code}); is it still in corpus.py?")
        filings.append(
            SnapshotFiling(
                rcept_no,
                corp_code,
                stock_codes[corp_code],
                company,
                report_name,
                report_type,
                filing_date.isoformat(),
            )
        )
    if not filings:
        raise ValueError("No filings stored; ingest the corpus first")
    return Snapshot(as_of, tuple(sorted(filings, key=lambda f: (f.stock_code, f.rcept_no))))


def to_json(snapshot: Snapshot) -> str:
    """One filing per line, so a change to the snapshot reads clearly in a diff."""
    lines = ",\n".join(f"    {json.dumps(asdict(f), ensure_ascii=False)}" for f in snapshot.filings)
    return f'{{\n  "as_of": "{snapshot.as_of.isoformat()}",\n  "filings": [\n{lines}\n  ]\n}}\n'


def load_snapshot(path: Path = SNAPSHOT_PATH) -> Snapshot:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return Snapshot(date.fromisoformat(raw["as_of"]), tuple(SnapshotFiling(**f) for f in raw["filings"]))


def missing_filings(conn: psycopg.Connection, snapshot: Snapshot) -> list[str]:
    """Snapshot filings that are no longer stored (they must all be, or scores mean nothing)."""
    stored = {
        r[0]
        for r in conn.execute(
            "select rcept_no from public.filings where rcept_no = any(%s)", (list(snapshot.rcept_nos),)
        ).fetchall()
    }
    return sorted(set(snapshot.rcept_nos) - stored)


def _stored_rows(conn: psycopg.Connection) -> list[tuple]:
    return conn.execute(
        "select rcept_no, corp_code, company, report_name, report_type, filing_date from public.filings"
    ).fetchall()


def _stock_codes() -> dict[str, str]:
    """Corp code -> stock code for the corpus companies, from DART's cached company list."""
    client = DartClient()
    return {client.find_company_by_stock_code(c.stock_code).corp_code: c.stock_code for c in COMPANIES}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.snapshot", description=__doc__.split("\n")[0])
    parser.add_argument("--as-of", type=date.fromisoformat, required=True, help="YYYY-MM-DD")
    parser.add_argument("--replace", action="store_true", help="overwrite an existing snapshot")
    args = parser.parse_args(argv)
    if SNAPSHOT_PATH.exists() and not args.replace:
        print(f"{SNAPSHOT_PATH} exists; changing it needs the owner's OK (--replace).", file=sys.stderr)
        return 1
    with store.connect() as conn:
        snapshot = build_snapshot(_stored_rows(conn), _stock_codes(), args.as_of)
    SNAPSHOT_PATH.write_text(to_json(snapshot), encoding="utf-8")
    print(f"Wrote {len(snapshot.filings)} filings as of {snapshot.as_of} to {SNAPSHOT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
