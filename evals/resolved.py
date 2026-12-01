"""The retrieval eval with the pipeline's own filters and queries (task 6a.4), used by `evals.run --resolved`.

The other rows give search the gold companies and periods (perfect query understanding). This mode
reads a cached understand run (`evals.understand`'s result file, no model call here) and searches the
way the search node does (`backend.agent.retrieve`): one search per resolved company × period (or event
date range), the standalone question plus its report-term queries merged by equal RRF, reranked against
the standalone question. Each expected source is ranked in the search whose target covers its filing:
same company and period label, an event filing filed inside the date range, or any filing of the
company for a target with neither. A source no target covers (a company or period the understand node
got wrong), and every source of a question it did not proceed on, counts as missed. So the row is
query understanding and search together, read beside row 3ps-rq (the ceiling with gold filters).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from backend.agent.resolve import Company
from backend.agent.retrieve import MAX_SEARCHES, Target, searched_queries, targets_for
from backend.search.keyword import SearchFilters
from backend.search.multi_query import multi_query_search
from evals.snapshot import Snapshot, SnapshotFiling
from evals.testset import Question

Groups = tuple[str, list[tuple[SearchFilters, list[int]]]]  # search text; each search's filters + sources


class ResolvedMissing(ValueError):
    """The understand run can't serve this eval (wrong file, a question missing, conflicting queries)."""


@dataclass(frozen=True)
class ResolvedRun:
    path: Path
    sha256: str
    records: dict[str, dict]  # development question id -> its understand record
    run_record: dict

    def settings(self) -> dict:
        return {
            "file": str(self.path),
            "sha256": self.sha256,
            "understand_record": self.run_record,
            "models": sorted({r["model"] for r in self.records.values() if r.get("model")}),
            "fallbacks": sum(bool(r.get("fallback_used")) for r in self.records.values()),
            "max_searches": MAX_SEARCHES,
        }


def load(path: Path, questions: Sequence[Question]) -> ResolvedRun:
    """The records of an understand run for the questions' sets (development, probe); every question
    with sources must have one. A no-source question with one is searched too (ADR 0055)."""
    raw = path.read_bytes()
    data = json.loads(raw)
    if data.get("kind") != "understand":
        raise ResolvedMissing(f"{path} is not an understand run (evals.understand)")
    sets = {q.set for q in questions}
    records = {r["id"]: r for r in data["questions"] if r.get("set") in sets}
    if missing := [q.id for q in questions if q.sources and q.id not in records]:
        raise ResolvedMissing(f"no understand record for {missing[:10]}")
    return ResolvedRun(path, hashlib.sha256(raw).hexdigest(), records, data.get("record", {}))


def _target_of(record: dict, snapshot: Snapshot) -> list[Target]:
    r = record["resolved"]
    names = {f.stock_code: (f.corp_code, f.company) for f in snapshot.filings}
    companies = [Company(s, *names[s]) for s in r["companies"] if s in names]
    date_range = None
    if r.get("date_range"):
        start, end = r["date_range"]
        date_range = (date.fromisoformat(start), date.fromisoformat(end))
    basis = (record.get("form") or {}).get("basis")
    return targets_for(companies, r["periods"], date_range, basis)[:MAX_SEARCHES]


def covers(target: Target, filing: SnapshotFiling) -> bool:
    """Whether a target's search can find this filing."""
    if filing.corp_code != target.company.corp_code:
        return False
    if target.period:
        return filing.period_key == target.period
    if target.date_range:
        filed = date.fromisoformat(filing.filing_date)
        return filing.period_key is None and target.date_range[0] <= filed <= target.date_range[1]
    return True


def resolved_groups(
    question: Question, snapshot: Snapshot, record: dict
) -> tuple[str, tuple[str, ...], list[tuple[SearchFilters, list[int]]]]:
    """The standalone question, the queries one search runs, and each target's filters (within the
    snapshot) with the indexes of the sources it covers. No searches unless the node proceeded."""
    r = record["resolved"]
    text = r["question"]
    queries = searched_queries(text, r["queries"])
    if record["decision"] != "proceed":
        return text, queries, []
    by_receipt = {f.rcept_no: f for f in snapshot.filings}
    base = SearchFilters(rcept_nos=snapshot.rcept_nos)
    groups = []
    for t in _target_of(record, snapshot):
        covered = [i for i, s in enumerate(question.sources) if covers(t, by_receipt[s.rcept_no])]
        groups.append((t.filters(base), covered))
    return text, queries, groups


def grouper(snapshot: Snapshot, records: Mapping[str, dict]) -> Callable[[Question], Groups]:
    """For `evals.run.score_questions`: each question's search text and groups."""

    def groups(question: Question) -> Groups:
        if question.id not in records:  # a no-source question the understand run didn't cover
            return question.question, []
        text, _, found = resolved_groups(question, snapshot, records[question.id])
        return text, found

    return groups


def queries_by_text(questions: Sequence[Question], records: Mapping[str, dict]) -> dict[str, tuple[str, ...]]:
    """Standalone question -> the queries its searches run; two questions sharing a standalone text
    must share their queries (the search is keyed by text)."""
    out: dict[str, tuple[str, ...]] = {}
    for q in questions:
        if q.id not in records:
            continue
        r = records[q.id]["resolved"]
        queries = searched_queries(r["question"], r["queries"])
        if out.setdefault(r["question"], queries) != queries:
            raise ResolvedMissing(f"{q.id}: same standalone question as another, different queries")
    return out


def pipeline_search(search, by_text: Mapping[str, Sequence[str]]):
    """A search that runs each of the text's queries under the same filters and merges them by equal
    RRF, as `search_filings` does before reranking."""

    def run(text: str, filters: SearchFilters, k: int):
        return [m.hit for m in multi_query_search(search, by_text[text], filters, k)]

    return run
