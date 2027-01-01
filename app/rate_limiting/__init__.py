"""app.rate_limiting — Redis sliding-window limits (Phase 6, LLD §1.10).

Request-rate limiting fails open (degraded) on Redis outage for normal
tenants and closed for high-risk ones (SECURITY.md §4); spend/token
budgets never depend on Redis (PostgreSQL aggregates are the truth).
"""

from app.rate_limiting.service import (
    InMemoryRateLimiter,
    RateLimiter,
    RateLimitResult,
    RedisRateLimiter,
    rate_limit_from_policy,
    rejection_error,
)

__all__ = [
    "InMemoryRateLimiter",
    "RateLimitResult",
    "RateLimiter",
    "RedisRateLimiter",
    "rate_limit_from_policy",
    "rejection_error",
]
