"""What the API refuses (task L.13): a client asking too often, and any question once the day's spend
reaches its cap. Both come on top of the agent's limits per question (`backend.lean.agent.Caps`).

Settings (environment): `API_RATE_LIMIT`, in the `limits` library's notation, and `API_DAILY_USD`. The day
is Korea's.

The spend is added up from every model call as it ends, so a question that fails or whose client leaves is
paid for too. The API counts in the database (`PostgresUsage`), so every copy of it and every restart
shares one count (ADR 0081). Known limits, all bounds rather than guarantees: questions already running
when the cap is reached finish; two questions at the same instant can both take a rate's last place; a
call that fails is not counted, nor is Voyage's reranking (the hard stop is the monthly limit in
Anthropic's console). Behind a proxy every visitor has the proxy's address unless uvicorn is told to
trust it (`FORWARDED_ALLOW_IPS`, set on Vercel only: docs/COMMANDS.md).

Sources: https://limits.readthedocs.io/en/stable/quickstart.html (limits 5.8.0, for its notation);
`BaseCallbackHandler.on_llm_end`, as LangChain's own `UsageMetadataCallbackHandler` reads it
(langchain-core 1.9.1; that one adds up tokens, and the price depends on each call's size).
"""

from __future__ import annotations

import hashlib
import ipaddress
import math
import os
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from threading import Lock
from typing import Any, Protocol

from fastapi import HTTPException
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from limits import parse, parse_many
from psycopg_pool import ConnectionPool

from backend.lean.agent import cost_usd

RATE_LIMIT = "5/minute; 50/day"
DAILY_USD = 3.0
# All visitors together. A question's cost is known only as its calls end, so without this a burst from many
# addresses would all start before the daily cap saw any of it.
EVERYONE = parse("10/minute")
KOREA = timezone(timedelta(hours=9))


def refusal(status: int, code: str, message: str, retry_after: float | None = None) -> HTTPException:
    headers = {"Retry-After": str(max(math.ceil(retry_after), 1))} if retry_after is not None else None
    return HTTPException(status, {"code": code, "message": message}, headers)


def client_key(host: str) -> str:
    """Who a rate belongs to: the address, or an IPv6 address's /64, which one visitor has all of. An IPv4
    address written as IPv6 (::ffff:1.2.3.4) is the IPv4 one."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    if address.version == 4:
        return host
    if address.ipv4_mapped:
        return str(address.ipv4_mapped)
    return str(ipaddress.ip_network((address, 64), strict=False))


class Usage(Protocol):
    """Where questions and costs are counted."""

    def asked(self, client: str, at: datetime) -> None: ...

    def spent(self, usd: float, at: datetime) -> None: ...

    def nth_last(self, client: str | None, n: int, since: datetime) -> datetime | None:
        """When the client (None: anyone) asked its nth-last question after `since`; None if fewer."""
        ...

    def total_usd(self, since: datetime, until: datetime) -> float: ...

    def forget(self, before: datetime) -> None: ...


class MemoryUsage:
    """Counts in this process only: for tests."""

    def __init__(self) -> None:
        self._questions: list[tuple[str, datetime]] = []
        self._costs: list[tuple[float, datetime]] = []
        self._lock = Lock()

    def asked(self, client: str, at: datetime) -> None:
        with self._lock:
            self._questions.append((client, at))

    def spent(self, usd: float, at: datetime) -> None:
        with self._lock:
            self._costs.append((usd, at))

    def nth_last(self, client: str | None, n: int, since: datetime) -> datetime | None:
        with self._lock:
            times = sorted(
                (at for c, at in self._questions if client in (None, c) and at > since), reverse=True
            )
        return times[n - 1] if len(times) >= n else None

    def total_usd(self, since: datetime, until: datetime) -> float:
        with self._lock:
            return sum(usd for usd, at in self._costs if since <= at < until)

    def forget(self, before: datetime) -> None:
        with self._lock:
            self._questions = [q for q in self._questions if q[1] >= before]
            self._costs = [c for c in self._costs if c[1] >= before]


class PostgresUsage:
    """Counts in `public.api_usage`. A client is stored as a hash keyed with the database URL, which holds
    a password: an unkeyed hash of an IPv4 address can be undone by trying them all."""

    def __init__(self, pool: ConnectionPool):
        self._pool = pool
        self._key = hashlib.sha256(pool.conninfo.encode()).digest()

    def _hash(self, client: str) -> str:
        return hashlib.blake2b(client.encode(), key=self._key, digest_size=16).hexdigest()

    def asked(self, client: str, at: datetime) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                "insert into public.api_usage (at, client) values (%s, %s)", (at, self._hash(client))
            )

    def spent(self, usd: float, at: datetime) -> None:
        with self._pool.connection() as conn:
            conn.execute("insert into public.api_usage (at, usd) values (%s, %s)", (at, usd))

    def nth_last(self, client: str | None, n: int, since: datetime) -> datetime | None:
        key = None if client is None else self._hash(client)
        with self._pool.connection() as conn:
            row = conn.execute(
                "select at from public.api_usage where client is not null"
                " and (%s::text is null or client = %s) and at > %s order by at desc offset %s limit 1",
                (key, key, since, n - 1),
            ).fetchone()
        return row[0] if row else None

    def total_usd(self, since: datetime, until: datetime) -> float:
        with self._pool.connection() as conn:
            row = conn.execute(
                "select coalesce(sum(usd), 0) from public.api_usage where at >= %s and at < %s",
                (since, until),
            ).fetchone()
        return row[0] if row else 0.0

    def forget(self, before: datetime) -> None:
        with self._pool.connection() as conn:
            conn.execute("delete from public.api_usage where at < %s", (before,))


class Guardrails(BaseCallbackHandler):
    """One per process. Also the callback that charges each model call to the day."""

    def __init__(
        self,
        rate: str = RATE_LIMIT,
        daily_usd: float = DAILY_USD,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        usage: Usage | None = None,
    ):
        if not (math.isfinite(daily_usd) and daily_usd > 0):
            raise ValueError(f"the daily cap must be a positive amount: {daily_usd}")
        self.rates, self.daily_usd, self.now = parse_many(rate), daily_usd, now
        self._usage = usage or MemoryUsage()

    @classmethod
    def from_env(cls, usage: Usage | None = None) -> Guardrails:
        rate, daily = os.environ.get("API_RATE_LIMIT"), os.environ.get("API_DAILY_USD")
        return cls(rate or RATE_LIMIT, float(daily or DAILY_USD), usage=usage)

    def _today(self) -> datetime:
        return self.now().astimezone(KOREA).replace(hour=0, minute=0, second=0, microsecond=0)

    def charge(self, usd: float) -> None:
        self._usage.spent(usd, self.now())

    @property
    def spent_usd(self) -> float:
        """Today's."""
        today = self._today()
        return self._usage.total_usd(today, today + timedelta(days=1))

    def admit(self, host: str) -> None:
        """Counts the question, or refuses it; a refused one isn't counted."""
        client, now = client_key(host), self.now()
        for who, rate in [*((client, r) for r in self.rates), (None, EVERYONE)]:
            window = timedelta(seconds=rate.get_expiry())
            if oldest := self._usage.nth_last(who, rate.amount, now - window):
                wait = (oldest + window - now).total_seconds()
                raise refusal(429, "rate_limit", "Too many questions. Please wait a little.", wait)
        if self.spent_usd >= self.daily_usd:
            wait = (self._today() + timedelta(days=1) - now).total_seconds()
            raise refusal(429, "daily_limit", "Today's budget is used up. Please come back tomorrow.", wait)
        self._usage.asked(client, now)
        longest = max([timedelta(days=1), *(timedelta(seconds=r.get_expiry()) for r in self.rates)])
        self._usage.forget(now - longest)

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        for generations in response.generations:
            for g in generations:
                if isinstance(g, ChatGeneration) and isinstance(g.message, AIMessage):
                    self.charge(cost_usd(g.message))
