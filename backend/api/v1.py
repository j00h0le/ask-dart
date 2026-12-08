"""v1 on the API (task L.16): its four stages as they begin, each search once it is done (task U.10), then
its result as the events v2 sends (`backend/api/events.py`).

`answer_question` runs whole in a thread of its own, since its trace must open and close in one context,
and waits at the start of each stage until the stream is read on. So closing the stream (the client left)
stops v1 before that stage, and its conversation stays as it was.
"""

from __future__ import annotations

import contextvars
import itertools
import threading
from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from queue import SimpleQueue
from typing import Any

from backend.agent.generate import Evidence, show_amount
from backend.agent.graph import RESUMED, Deps, Result, answer_question
from backend.agent.resolve import Coverage
from backend.agent.retrieve import SearchResult
from backend.api.events import CitedSource, Error, Event, Final, PipelineStage, StageName
from backend.ingest.corpus import EVAL_SNAPSHOT
from backend.lean import trace
from backend.lean.tools import SEP, Toolbox
from backend.llm.call import providers_from_env, require_keys
from backend.llm.settings import ROLES

# the graph's nodes as the visitor sees them; `ask` and `remember` are not stages
STAGES: dict[str, StageName] = {
    "understand": "understand",
    "search": "search",
    "generate": "write",
    "verify": "check",
}
KINDS = {"passage": "passage", "cell": "figure", "dart_data": "figure", "calculation": "calc"}


def new_deps(toolbox: Toolbox, memory: Any) -> Deps:
    """v1 on v2's connection pool, embedding model and reranker, so each is loaded once."""
    require_keys([ROLES[r] for r in ("understand", "generate", "verify")])
    return Deps(
        coverage=Coverage.from_snapshot(EVAL_SNAPSHOT),
        providers=providers_from_env(),
        search=toolbox.search,
        reranker=toolbox.reranker,
        db=toolbox.db,
        memory=memory,
    )


def stream_answer(
    question: str, *, deps: Deps, thread_id: str, on_spend: Callable[[float], None]
) -> Iterator[PipelineStage | trace.SearchTrace | Result]:
    """Each stage as it begins, each search once done, then the result. `on_spend` gets every model call's
    cost as it ends."""
    items: SimpleQueue[PipelineStage | trace.SearchTrace | Result | BaseException] = SimpleQueue()
    read_on, stop = threading.Semaphore(0), threading.Event()

    def begins(node: str) -> None:
        if node in STAGES:
            items.put(PipelineStage(name=STAGES[node]))
            read_on.acquire()

    lists: list[Sequence[Any]] = []  # each query's hits in the search under way (v1 runs one at a time)
    searches = itertools.count(1)

    def search(*args: Any) -> Sequence[Any]:
        lists.append(deps.search(*args))
        return lists[-1]

    def searched(result: SearchResult) -> None:
        items.put(trace.merged(next(searches), result, lists, reranker=deps.reranker.id, separator=SEP))
        lists.clear()

    watched = replace(deps, search=search, on_search=searched)

    def run() -> None:
        try:
            items.put(
                answer_question(
                    question, deps=watched, thread_id=thread_id, on_start=begins, on_spend=on_spend, stop=stop
                )
            )
        except BaseException as exc:  # raised to the reader below
            items.put(exc)

    # this context, so v1's log lines carry the request's id
    threading.Thread(target=contextvars.copy_context().run, args=(run,), name="v1", daemon=True).start()
    try:
        while True:
            item = items.get()
            if isinstance(item, BaseException):
                raise item
            yield item
            if isinstance(item, Result):
                return
            if isinstance(item, PipelineStage):  # only a stage waits to be read
                read_on.release()
    finally:
        stop.set()
        read_on.release()


def _steps(result: Result) -> int:
    """Stages done; taking up an ask-back's reply is a step of the graph, not a stage."""
    return sum(step != RESUMED for step in result.steps)


def log_fields(result: Result) -> dict[str, Any]:
    return {
        "outcome": result.outcome,
        "stop": result.reason if result.outcome == "error" else None,
        "steps": _steps(result),
        "usd": result.spend["spent_usd"],
    }


def from_result(result: Result) -> Event:
    if result.outcome == "error":
        code = "internal" if result.reason == "internal_error" else "no_answer"
        return Error(code=code, message=result.text)
    text, sources = result.text, []
    if result.answer is not None and result.evidence is not None:
        registry = result.evidence.registry
        cited: list[str] = []
        claims = []
        for claim in result.answer.claims:
            # a calculation has no filing of its own, so the figures behind it are cited with it
            ids = list(dict.fromkeys(j for i in claim.source_ids for j in (i, *registry[i].inputs)))
            claims.append(claim.text + "".join(f"[{i}]" for i in ids))
            cited += ids
        text = replace(result.answer, text=" ".join(claims), citations=()).markdown()
        sources = [_source(i, result.evidence) for i in dict.fromkeys(cited)]
    elif result.understanding is not None:
        text = result.understanding.detail or result.text  # an ask-back's choices are `candidates`
    return Final(
        outcome=result.outcome,
        answer=text,
        sources=sources,
        candidates=list(result.options),
        report=None,
        stop=None,
        cut=sum(d.target == "claim" for d in result.drops),
        steps=_steps(result),
        seconds=result.seconds,
        usd=result.spend["spent_usd"],
    )


def _source(source_id: str, evidence: Evidence) -> CitedSource:
    source, ledger = evidence.registry[source_id], evidence.ledger

    def amount(i: str) -> str:
        return show_amount(ledger.get(i).value, ledger.get(i).unit)

    figure = ledger.get(source_id) if source_id in ledger else None
    if source.kind == "calculation":
        inputs = [f"[{i}] {ledger.get(i).label} = {amount(i)}" for i in source.inputs]
        text = "\n".join([f"formula: {source.detail}", "inputs:", *inputs])
    elif source_id in evidence.texts:
        text = evidence.texts[source_id].removeprefix(f"[{source_id}] ").removeprefix(f"{source_id} | ")
    else:  # a figure read only as a calculation's input
        text = f"{figure.label} = {amount(source_id)}" if figure else source.detail
    return CitedSource(
        id=source_id,
        kind=KINDS[source.kind],
        company=source.company or "",
        report=source.report_name or "",
        section=" > ".join(source.section_path),
        period=source.period or (figure.period if figure else None),
        basis=figure.basis if figure else None,
        value=amount(source_id) if figure else None,
        text=text,
        url=source.url,
    )
