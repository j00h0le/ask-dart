"""What the API refuses (task L.13): a client asking too often, and any question once the day's spend
reaches its cap. Both come on top of the agent's limits per question (`backend.lean.agent.Caps`).

Settings (environment): `API_RATE_LIMIT`, in the `limits` library's notation, and `API_DAILY_USD`. The day
is Korea's.

The spend is added up from every model call as it ends, so a question that fails or whose client leaves is
paid for too. Known limits, all bounds rather than guarantees: questions already running when the cap is
reached finish; a call that fails is not counted, nor is Voyage's reranking; counts are kept in this
process, so a restart starts the day again (the hard stop is the monthly limit in Anthropic's console).
Behind a proxy every visitor has the proxy's address unless uvicorn is told to trust it
(`--forwarded-allow-ips`, step 7).

Sources: https://limits.readthedocs.io/en/stable/quickstart.html (limits 5.8.0);
`BaseCallbackHandler.on_llm_end`, as LangChain's own `UsageMetadataCallbackHandler` reads it
(langchain-core 1.9.1; that one adds up tokens, and the price depends on each call's size).
"""

from __future__ import annotations

import ipaddress
import math
import os
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from threading import Lock
from typing import Any

from fastapi import HTTPException
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from limits import parse_many
from limits.storage import MemoryStorage
from limits.strategies import MovingWindowRateLimiter

from backend.lean.agent import cost_usd

RATE_LIMIT = "5/minute; 50/day"
DAILY_USD = 3.0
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


class Guardrails(BaseCallbackHandler):
    """One per process. Also the callback that charges each model call to the day."""

    def __init__(
        self,
        rate: str = RATE_LIMIT,
        daily_usd: float = DAILY_USD,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        if not (math.isfinite(daily_usd) and daily_usd > 0):
            raise ValueError(f"the daily cap must be a positive amount: {daily_usd}")
        self.rates, self.daily_usd, self.now = parse_many(rate), daily_usd, now
        self._limiter = MovingWindowRateLimiter(MemoryStorage())
        self._lock = Lock()
        self._day, self._spent = self._today(), 0.0

    @classmethod
    def from_env(cls) -> Guardrails:
        rate, daily = os.environ.get("API_RATE_LIMIT"), os.environ.get("API_DAILY_USD")
        return cls(rate or RATE_LIMIT, float(daily or DAILY_USD))

    def _today(self) -> datetime:
        return self.now().astimezone(KOREA).replace(hour=0, minute=0, second=0, microsecond=0)

    def charge(self, usd: float) -> None:
        with self._lock:
            if (today := self._today()) != self._day:
                self._day, self._spent = today, 0.0
            self._spent += usd

    @property
    def spent_usd(self) -> float:
        """Today's."""
        self.charge(0.0)
        return self._spent

    def admit(self, host: str) -> None:
        """Counts the question, or refuses it."""
        for rate in self.rates:  # shortest first as written: a refused question uses up none of the next
            if not self._limiter.hit(rate, client_key(host)):
                wait = self._limiter.get_window_stats(rate, client_key(host)).reset_time - time.time()
                raise refusal(429, "rate_limit", "Too many questions. Please wait a little.", wait)
        if self.spent_usd >= self.daily_usd:
            wait = (self._today() + timedelta(days=1) - self.now()).total_seconds()
            raise refusal(429, "daily_limit", "Today's budget is used up. Please come back tomorrow.", wait)

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        for generations in response.generations:
            for g in generations:
                if isinstance(g, ChatGeneration) and isinstance(g.message, AIMessage):
                    self.charge(cost_usd(g.message))
