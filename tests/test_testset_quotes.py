"""Every locked eval quote (test set, probe, notes and research sets) is still found in its filing's stored
chunks (local stack with the corpus ingested). Run after any parser or chunker change: a change in
how tables are written out can break a quote, and recall would then fall for a reason that isn't
search (ADR 0034). The probe and notes files join once they exist (ADR 0047)."""

from __future__ import annotations

import pytest

from backend.ingest import store
from evals.run import TESTSET_PATH, unfound_quotes
from evals.snapshot import load_snapshot, missing_filings
from evals.testset import load_testset

LOCKED_SETS = [
    TESTSET_PATH,
    TESTSET_PATH.with_name("probes.jsonl"),
    TESTSET_PATH.with_name("notes_set.jsonl"),
    TESTSET_PATH.with_name("research_set.jsonl"),
]


@pytest.mark.integration
def test_every_locked_eval_quote_is_found_in_its_stored_filing():
    with store.connect() as conn:
        assert missing_filings(conn, load_snapshot()) == []
        for path in (p for p in LOCKED_SETS if p.exists()):  # probes and notes once written
            assert unfound_quotes(conn, load_testset(path)) == [], path.name
