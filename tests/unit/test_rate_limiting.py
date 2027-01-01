"""Unit tests for Phase 6 rate limiting (in-memory + Redis Lua semantics)."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from app.core.exceptions import DependencyUnavailableError
from app.rate_limiting.service import (
    InMemoryRateLimiter,
    RateLimitResult,
    RedisRateLimiter,
    rate_limit_from_policy,
    rejection_error,
)


class FakeRedis:
    """Minimal async Redis double mirroring the sliding-window Lua script.

    Lua semantics: drop scores <= now-window, add member at `now`,
    return [count_after_add, oldest_score_or_-1].
    """

    def __init__(self) -> None:
        self.zsets: dict[str, list[tuple[float, str]]] = {}

    async def eval(self, script: str, numkeys: int, *args: Any) -> list[float]:
        key = str(args[0])
        now = float(args[1])
        window = float(args[2])
        member = str(args[3])
        members = [m for m in self.zsets.get(key, []) if m[0] > now - window]
        members.append((now, member))
        self.zsets[key] = members
        oldest = min(m[0] for m in members) if members else -1.0
        return [float(len(members)), float(oldest)]

    async def aclose(self) -> None:
        return None


class BrokenRedis:
    async def eval(self, *args: Any) -> Any:
        raise ConnectionError("redis down")


async def _check(limiter: Any, tenant: UUID, key: UUID, limit: int = 2) -> Any:
    return await limiter.check(
        tenant_id=tenant,
        api_key_id=key,
        max_requests=limit,
        window_seconds=60,
    )


def test_rate_limit_from_policy() -> None:
    assert rate_limit_from_policy({}) == (120, 60)
    assert rate_limit_from_policy({"max_requests": 5, "window_s": 30}) == (5, 30)
    assert rate_limit_from_policy({"nope": 1}) == (120, 60)
    assert rate_limit_from_policy({"max_requests": True}) == (120, 60)


async def test_in_memory_window() -> None:
    limiter = InMemoryRateLimiter()
    tenant, key = uuid4(), uuid4()
    first = await _check(limiter, tenant, key)
    second = await _check(limiter, tenant, key)
    third = await _check(limiter, tenant, key)
    assert first.allowed and second.allowed
    assert not third.allowed
    assert third.retry_after_seconds is not None
    assert third.retry_after_seconds >= 1

    # A different tenant+key pair has its own counters.
    other = await _check(limiter, uuid4(), uuid4())
    assert other.allowed


async def test_redis_window_via_fake() -> None:
    limiter = RedisRateLimiter("redis://unused", client=FakeRedis())
    tenant, key = uuid4(), uuid4()
    results = [await _check(limiter, tenant, key) for _ in range(3)]
    assert results[0].allowed and results[1].allowed
    assert not results[2].allowed
    assert results[2].retry_after_seconds is not None


async def test_redis_down_fails_open_degraded() -> None:
    limiter = RedisRateLimiter("redis://unused", client=BrokenRedis())
    result = await _check(limiter, uuid4(), uuid4())
    assert result.allowed
    assert result.degraded


async def test_redis_down_high_risk_fails_closed() -> None:
    limiter = RedisRateLimiter("redis://unused", client=BrokenRedis())
    with pytest.raises(DependencyUnavailableError):
        await limiter.check(
            tenant_id=uuid4(),
            api_key_id=uuid4(),
            max_requests=2,
            window_seconds=60,
            high_risk=True,
        )


def test_rejection_error_shape() -> None:
    err = rejection_error(RateLimitResult(False, 42.0, 0))
    assert err.code == "rate_limit_exceeded"
    assert err.http_status == 429
    assert err.retry_after == 43
