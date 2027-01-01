"""Tenant-scoped repositories (LLD.md §1.12, SECURITY.md T02).

Every query that touches tenant-owned rows takes an explicit ``tenant_id``
and filters by it. There are deliberately no unscoped "list everything"
helpers for tenant data.
"""

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import ApiKey, AuditEvent, Tenant, TenantPolicy, UsageRecord


class TenantRepository:
    """Tenant rows (global by nature; access is still explicit by id/name)."""

    async def create(
        self, session: AsyncSession, name: str, status: str = "active"
    ) -> Tenant:
        tenant = Tenant(name=name, status=status)
        session.add(tenant)
        await session.flush()
        return tenant

    async def get_by_id(self, session: AsyncSession, tenant_id: UUID) -> Tenant | None:
        return await session.get(Tenant, tenant_id)

    async def get_by_name(self, session: AsyncSession, name: str) -> Tenant | None:
        result = await session.scalars(select(Tenant).where(Tenant.name == name))
        return result.first()


class ApiKeyRepository:
    """API-key rows. Lookup by non-secret prefix; verification by hash."""

    async def create(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        key_prefix: str,
        key_hash: str,
        scopes: Iterable[str],
    ) -> ApiKey:
        api_key = ApiKey(
            tenant_id=tenant_id,
            key_prefix=key_prefix,
            key_hash=key_hash,
            scopes=list(scopes),
        )
        session.add(api_key)
        await session.flush()
        return api_key

    async def get_by_prefix(self, session: AsyncSession, prefix: str) -> ApiKey | None:
        result = await session.scalars(
            select(ApiKey).where(ApiKey.key_prefix == prefix)
        )
        return result.first()

    async def list_by_tenant(
        self, session: AsyncSession, tenant_id: UUID
    ) -> list[ApiKey]:
        result = await session.scalars(
            select(ApiKey)
            .where(ApiKey.tenant_id == tenant_id)
            .order_by(ApiKey.created_at, ApiKey.id)
        )
        return list(result.all())


class TenantPolicyRepository:
    """One policy row per tenant, always fetched by tenant id."""

    async def create(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID,
        allowed_providers: Iterable[str],
        allowed_models: Iterable[str] = (),
        max_request_bytes: int = 1048576,
        max_context_tokens: int = 32000,
        monthly_spend_limit: Decimal | None = None,
        request_rate_limit: dict[str, Any] | None = None,
        token_budget: dict[str, Any] | None = None,
        privacy: dict[str, Any] | None = None,
        model_access: dict[str, Any] | None = None,
    ) -> TenantPolicy:
        policy = TenantPolicy(
            tenant_id=tenant_id,
            allowed_providers=list(allowed_providers),
            allowed_models=list(allowed_models),
            max_request_bytes=max_request_bytes,
            max_context_tokens=max_context_tokens,
            monthly_spend_limit=monthly_spend_limit,
            request_rate_limit=request_rate_limit
            or {"window_s": 60, "max_requests": 120},
            token_budget=token_budget,
            privacy=privacy or {},
            model_access=model_access or {},
        )
        session.add(policy)
        await session.flush()
        return policy

    async def get_by_tenant(
        self, session: AsyncSession, tenant_id: UUID
    ) -> TenantPolicy | None:
        return await session.get(TenantPolicy, tenant_id)


def _as_aware(value: datetime) -> datetime:
    """Normalize SQLite naive datetimes to aware UTC (PostgreSQL returns aware)."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


class UsageRepository:
    """Metered completion rows (Phase 6). Every read is tenant-scoped."""

    async def create_idempotent(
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
        """Insert one usage row; return None when request_id already recorded.

        Idempotency is enforced by the uq_usage_request_id unique index
        inside a savepoint, so a duplicate write can never double-count.
        """
        row = UsageRecord(
            tenant_id=tenant_id,
            api_key_id=api_key_id,
            request_id=request_id,
            provider=provider,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
            estimated_cost_usd=estimated_cost_usd,
            pricing_version=pricing_version,
            latency_ms=latency_ms,
            status=status,
        )
        try:
            async with session.begin_nested():
                session.add(row)
                await session.flush()
        except IntegrityError:
            return None
        return row

    async def month_totals(
        self, session: AsyncSession, tenant_id: UUID, *, since: datetime
    ) -> tuple[Decimal, int]:
        """(estimated spend USD, total tokens) for one tenant since ``since``.

        Rows are fetched with a 2-day buffer and filtered in Python so the
        comparison is correct on both PostgreSQL (aware) and SQLite
        (naive) datetimes.
        """
        buffer_start = since - timedelta(days=2)
        result = await session.scalars(
            select(UsageRecord)
            .where(UsageRecord.tenant_id == tenant_id)
            .where(UsageRecord.created_at >= buffer_start)
        )
        spend = Decimal("0")
        tokens = 0
        for row in result.all():
            if _as_aware(row.created_at) >= since:
                spend += row.estimated_cost_usd
                tokens += row.total_tokens
        return spend, tokens

    async def list_for_tenant(
        self,
        session: AsyncSession,
        tenant_id: UUID,
        *,
        from_ts: datetime | None = None,
        to_ts: datetime | None = None,
        limit: int = 50,
        cursor: tuple[datetime, UUID] | None = None,
    ) -> list[UsageRecord]:
        """Newest-first page of one tenant's usage (keyset cursor)."""
        query = select(UsageRecord).where(UsageRecord.tenant_id == tenant_id)
        if from_ts is not None:
            query = query.where(UsageRecord.created_at >= from_ts)
        if to_ts is not None:
            query = query.where(UsageRecord.created_at <= to_ts)
        if cursor is not None:
            cursor_ts, cursor_id = cursor
            query = query.where(
                (UsageRecord.created_at < cursor_ts)
                | ((UsageRecord.created_at == cursor_ts) & (UsageRecord.id < cursor_id))
            )
        query = query.order_by(UsageRecord.created_at.desc(), UsageRecord.id.desc())
        result = await session.scalars(query.limit(limit))
        return list(result.all())


class AuditRepository:
    """Append-only audit events; writes are flushed, callers commit."""

    async def create(
        self,
        session: AsyncSession,
        *,
        tenant_id: UUID | None,
        actor: str | None,
        event_type: str,
        outcome: str,
        metadata: dict[str, Any] | None = None,
    ) -> AuditEvent:
        event = AuditEvent(
            tenant_id=tenant_id,
            actor=actor,
            event_type=event_type,
            outcome=outcome,
            event_metadata=metadata or {},
        )
        session.add(event)
        await session.flush()
        return event

    async def list_by_tenant(
        self, session: AsyncSession, tenant_id: UUID, limit: int = 100
    ) -> list[AuditEvent]:
        result = await session.scalars(
            select(AuditEvent)
            .where(AuditEvent.tenant_id == tenant_id)
            .order_by(AuditEvent.created_at, AuditEvent.id)
            .limit(limit)
        )
        return list(result.all())
