"""The router (task 6b.11, SPEC §10.3 step 2, ADR 0070): simple | complex, by rules alone.

    from backend.agent.route import route
    r = route(understanding)
    r.kind        # "simple": one research loop on the whole scope; "complex": one loop per target
    r.targets     # `tools.Scope`s, one per loop
    r.skipped     # companies past the loop cap, stated as not searched

A target is one company × one search period (the form's periods, plus `events` for an event date range).
One target → simple. Two or more → complex, one target each; past `MAX_LOOPS` they are grouped by
company (one loop per company over all its periods, still within the loop's search cap; a single company
that way is one loop, so simple), and companies past `MAX_LOOPS` are skipped by name. Each target keeps
the asked periods its search periods stand for, so its loop and its figures stay on its own periods.
No model call: every case is settled by the counts (the owner's choice, 2026-12-04, over an LLM for
unclear cases; ADR 0070). Figures need no split: one `get_financials` call takes every company and
period (`graph.fetch_figures`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from backend.agent.resolve import Company
from backend.agent.tools import Scope
from backend.agent.understand import Understanding
from backend.llm.settings import MAX_LOOPS

Kind = Literal["simple", "complex"]


@dataclass(frozen=True)
class Route:
    kind: Kind
    targets: tuple[Scope, ...]
    skipped: tuple[Company, ...] = ()


def route(u: Understanding) -> Route:
    scope = Scope.from_understanding(u)
    periods = scope.search_periods()
    by_company = [(c, periods) for c in scope.companies]
    pairs = [(c, (p,)) for c in scope.companies for p in periods] or by_company
    if len(pairs) <= 1:
        return Route("simple", (scope,))
    if len(pairs) > MAX_LOOPS:
        pairs = by_company
        if len(pairs) == 1:  # one company over more periods than the cap: one loop, as simple
            return Route("simple", (scope,))
    kept, skipped = pairs[:MAX_LOOPS], tuple(c for c, _ in pairs[MAX_LOOPS:])
    read = dict(u.periods.read_from)
    return Route("complex", tuple(scope.narrow(c, ps, read) for c, ps in kept), skipped)
