"""Usage accounting service (Phase 6): record, aggregate, list.

Writes are idempotent on ``request_id`` (LLD §1.9): a crash-retry of
the accounting write can never double-count a completion. Month
totals feed the policy engine's spend/token-budget checks from the
PostgreSQL source of truth (ADR-0003 — Redis never holds accounting
truth), which is also why spend enforcement does not depend on Redis.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import UsageRecord
from app.database.repositories import UsageRepository
from app.usage.token_tracking import resolve_counts


def month_start(now: datetime) -> datetime:
    """First instant of ``now``'s UTC month (aware)."""
    aware = now.replace(tzinfo=UTC) if now.tzinfo is None else now
    return aware.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


class UsageService:
    """Record and read metered completions for tenants."""

    def __init__(self) -> None:
        self._repository = UsageRepository()

    async def record(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        api_key_id: UUID | None,
        request_id: str,
        provider: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        estimated_cost_usd: Decimal,
        pricing_version: str,
        latency_ms: float,
        status: str,
    ) -> UsageRecord | None:
        """Persist one completion's usage; None when already recorded."""
        counts = resolve_counts(prompt_tokens, completion_tokens)
        cost = estimated_cost_usd if estimated_cost_usd >= 0 else Decimal("0")
        return await self._repository.create_idempotent(
            session,
            tenant_id=tenant_id,
            api_key_id=api_key_id,
            request_id=request_id,
            provider=provider,
            model=model,
            prompt_tokens=counts.prompt_tokens,
            completion_tokens=counts.completion_tokens,
            estimated_cost_usd=cost,
            pricing_version=pricing_version,
            latency_ms=latency_ms,
            status=status,
        )

    async def month_totals(
        self, session: AsyncSession, tenant_id: UUID, *, now: datetime | None = None
    ) -> tuple[Decimal, int]:
        """(spend USD, tokens) for the current UTC month — policy counter feed."""
        current = now or datetime.now(UTC)
        return await self._repository.month_totals(
            session, tenant_id, since=month_start(current)
        )

    async def list_for_tenant(
        self,
        session: AsyncSession,
        tenant_id: UUID,
        *,
        from_ts: datetime | None = None,
        to_ts: datetime | None = None,
        limit: int = 50,
        cursor: tuple[datetime, UUID] | None = None,
    ) -> Sequence[UsageRecord]:
        """Newest-first page of one tenant's usage records."""
        return await self._repository.list_for_tenant(
            session,
            tenant_id,
            from_ts=from_ts,
            to_ts=to_ts,
            limit=limit,
            cursor=cursor,
        )
