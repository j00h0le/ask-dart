"""Every locked test-set quote is still found in its filing's stored chunks (local stack with the
corpus ingested). Run after any parser or chunker change: a change in how tables are written out
can break a quote, and recall would then fall for a reason that isn't search (ADR 0034)."""

from __future__ import annotations

import pytest

from backend.ingest import store
from evals.run import TESTSET_PATH, unfound_quotes
from evals.snapshot import load_snapshot, missing_filings
from evals.testset import load_testset


@pytest.mark.integration
def test_every_test_set_quote_is_found_in_its_stored_filing():
    with store.connect() as conn:
        assert missing_filings(conn, load_snapshot()) == []
        assert unfound_quotes(conn, load_testset(TESTSET_PATH)) == []
