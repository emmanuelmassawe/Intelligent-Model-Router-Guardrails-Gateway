"""Per-attempt timeout helper (Phase 6, LLD §1.8).

Adapters enforce their own transport timeouts; the reliability layer
additionally bounds each attempt so a hung adapter can never stall
failover. Cancellation propagates to the awaited call via wait_for.
"""

import asyncio
from collections.abc import Coroutine
from typing import TypeVar

from app.core.exceptions import GatewayTimeoutError

T = TypeVar("T")


async def with_attempt_timeout(
    coro: Coroutine[object, object, T], timeout_seconds: float
) -> T:
    """Await ``coro`` with a hard timeout; timeouts normalize to 504."""
    try:
        return await asyncio.wait_for(coro, timeout=timeout_seconds)
    except TimeoutError:
        raise GatewayTimeoutError() from None
