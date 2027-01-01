"""Sliding-window rate limiting (Phase 6, LLD §1.10, ADR-0003).

Two counters per request — tenant and API key — each a sliding window
of timestamps. Redis (production) uses an atomic Lua check-and-add per
key; the in-memory limiter mirrors the same semantics for single-
process dev/test when ``REDIS_URL`` is unset.

Fail behaviour (SECURITY.md §4): request-rate limiting is an
availability control, so a Redis outage **fails open** (degraded
flag set, caller logs/alerts) for normal tenants and **fails closed**
for high-risk tenants (``privacy.high_risk``). Spend/token budgets do
not depend on Redis at all — they read PostgreSQL aggregates — so
financial controls never degrade with Redis (ADR-0003).
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID, uuid4

from redis import asyncio as aioredis

from app.core.exceptions import DependencyUnavailableError, RateLimitExceeded
from app.core.logging import get_logger

logger = get_logger(__name__)

# Sliding-window check-and-add. Returns {count_after_add, oldest_ts_or_-1}.
_LUA_SLIDING_WINDOW = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local member = ARGV[3]
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
redis.call('ZADD', key, now, member)
local entries = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
redis.call('EXPIRE', key, window)
local count = redis.call('ZCARD', key)
local oldest = -1
if entries and #entries >= 2 then oldest = tonumber(entries[2]) end
return {count, oldest}
"""


@dataclass(frozen=True)
class RateLimitResult:
    """Outcome of one rate-limit check (both tenant and key counters)."""

    allowed: bool
    retry_after_seconds: float | None = None
    remaining: int = 0
    degraded: bool = False  # True when fail-open fallback served the check


class RateLimiter(Protocol):
    """Sliding-window limiter for tenant + key request rates."""

    async def check(
        self,
        *,
        tenant_id: UUID,
        api_key_id: UUID,
        max_requests: int,
        window_seconds: int,
        high_risk: bool = False,
    ) -> RateLimitResult:
        """Check-and-record one request against both counters."""
        ...


def _retry_after(oldest_ts: float, window_seconds: int, now: float) -> float:
    return max(0.0, oldest_ts + window_seconds - now)


class InMemoryRateLimiter:
    """Single-process sliding-window limiter (dev/test without Redis)."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._hits: dict[str, list[float]] = {}

    def _add(self, key: str, now: float, window_seconds: int) -> tuple[int, float]:
        hits = [ts for ts in self._hits.get(key, []) if ts > now - window_seconds]
        hits.append(now)
        self._hits[key] = hits
        return len(hits), hits[0]

    async def check(
        self,
        *,
        tenant_id: UUID,
        api_key_id: UUID,
        max_requests: int,
        window_seconds: int,
        high_risk: bool = False,
    ) -> RateLimitResult:
        now = self._clock()
        tenant_count, tenant_oldest = self._add(
            f"tenant:{tenant_id}", now, window_seconds
        )
        key_count, key_oldest = self._add(f"key:{api_key_id}", now, window_seconds)
        if tenant_count > max_requests or key_count > max_requests:
            oldest = min(tenant_oldest, key_oldest)
            return RateLimitResult(
                allowed=False,
                retry_after_seconds=_retry_after(oldest, window_seconds, now),
                remaining=0,
            )
        return RateLimitResult(
            allowed=True,
            remaining=max(0, max_requests - max(tenant_count, key_count)),
        )


class RedisRateLimiter:
    """Redis sliding-window limiter via atomic Lua (ADR-0003)."""

    def __init__(
        self,
        redis_url: str,
        *,
        clock: Callable[[], float] = time.time,
        client: object | None = None,
    ) -> None:
        self._clock = clock
        self._client: Any = client or aioredis.from_url(redis_url)  # type: ignore[no-untyped-call]

    async def _check_key(
        self, key: str, *, max_requests: int, window_seconds: int
    ) -> tuple[bool, float | None, int]:
        now = self._clock()
        member = uuid4().hex
        raw = await self._client.eval(
            _LUA_SLIDING_WINDOW, 1, key, now, window_seconds, member
        )
        count = int(raw[0])
        oldest = float(raw[1])
        if count > max_requests:
            retry_after = (
                _retry_after(oldest, window_seconds, now) if oldest >= 0 else None
            )
            return False, retry_after, 0
        return True, None, max(0, max_requests - count)

    async def check(
        self,
        *,
        tenant_id: UUID,
        api_key_id: UUID,
        max_requests: int,
        window_seconds: int,
        high_risk: bool = False,
    ) -> RateLimitResult:
        try:
            tenant_ok, tenant_retry, tenant_remaining = await self._check_key(
                f"rl:tenant:{tenant_id}",
                max_requests=max_requests,
                window_seconds=window_seconds,
            )
            key_ok, key_retry, key_remaining = await self._check_key(
                f"rl:key:{api_key_id}",
                max_requests=max_requests,
                window_seconds=window_seconds,
            )
        except Exception as exc:
            logger.warning(
                "rate-limit store unavailable (%s); %s",
                type(exc).__name__,
                "failing closed (high-risk tenant)"
                if high_risk
                else "failing open (degraded)",
            )
            if high_risk:
                raise DependencyUnavailableError() from None
            return RateLimitResult(allowed=True, remaining=max_requests, degraded=True)
        if not (tenant_ok and key_ok):
            retry_after = max(
                value for value in (tenant_retry, key_retry) if value is not None
            )
            return RateLimitResult(
                allowed=False, retry_after_seconds=retry_after, remaining=0
            )
        return RateLimitResult(
            allowed=True, remaining=min(tenant_remaining, key_remaining)
        )

    async def aclose(self) -> None:
        """Close the underlying Redis client (app lifespan hook)."""
        close = getattr(self._client, "aclose", None)
        if close is not None:
            await close()


def rate_limit_from_policy(policy_limit: dict[str, object]) -> tuple[int, int]:
    """Extract (max_requests, window_seconds) from the tenant policy shape."""
    max_requests = policy_limit.get("max_requests", 120)
    window_seconds = policy_limit.get("window_s", 60)
    return (
        int(max_requests)
        if isinstance(max_requests, int) and not isinstance(max_requests, bool)
        else 120,
        int(window_seconds)
        if isinstance(window_seconds, int) and not isinstance(window_seconds, bool)
        else 60,
    )


def rejection_error(result: RateLimitResult) -> RateLimitExceeded:
    """Gateway 429 for a rejected check (retry_after in whole seconds)."""
    retry_after = result.retry_after_seconds
    return RateLimitExceeded(
        retry_after=int(retry_after) + 1 if retry_after is not None else None
    )
