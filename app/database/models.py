"""SQLAlchemy models for the Phase 2 tables (LLD.md §2 subset).

Provider/model/pricing/usage tables arrive with their phases (4-6) via new
Alembic migrations; this module owns tenants, API keys, tenant policies,
and audit events. List/dict columns use PostgreSQL ARRAY/JSONB in
production and plain JSON under SQLite (integration tests), via variants.
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Numeric, String, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Uuid

from app.database.base import Base

StringList = JSON().with_variant(ARRAY(String()), "postgresql")
JsonDict = JSON().with_variant(JSONB(), "postgresql")


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Tenant(Base):
    """A customer organisation whose data is isolated by ``tenant_id``."""

    __tablename__ = "tenants"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="active", server_default=text("'active'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
        onupdate=_utcnow,
    )


class ApiKey(Base):
    """Hashed gateway API key. Plaintext keys are never stored (T01)."""

    __tablename__ = "api_keys"
    __table_args__ = (Index("idx_api_keys_tenant", "tenant_id"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    key_prefix: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    key_hash: Mapped[str] = mapped_column(String, nullable=False)
    scopes: Mapped[list[str]] = mapped_column(StringList, nullable=False, default=list)
    status: Mapped[str] = mapped_column(
        String, nullable=False, default="active", server_default=text("'active'")
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class TenantPolicy(Base):
    """Per-tenant policy row (domain form: app.policies.schemas.TenantPolicy)."""

    __tablename__ = "tenant_policies"

    tenant_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    allowed_providers: Mapped[list[str]] = mapped_column(
        StringList, nullable=False, default=list
    )
    allowed_models: Mapped[list[str]] = mapped_column(
        StringList, nullable=False, default=list
    )
    max_request_bytes: Mapped[int] = mapped_column(
        nullable=False, default=1048576, server_default=text("1048576")
    )
    max_context_tokens: Mapped[int] = mapped_column(
        nullable=False, default=32000, server_default=text("32000")
    )
    monthly_spend_limit: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 4), nullable=True
    )
    request_rate_limit: Mapped[dict[str, Any]] = mapped_column(JsonDict, nullable=False)
    token_budget: Mapped[dict[str, Any] | None] = mapped_column(JsonDict, nullable=True)
    privacy: Mapped[dict[str, Any]] = mapped_column(
        JsonDict, nullable=False, default=dict
    )
    model_access: Mapped[dict[str, Any]] = mapped_column(
        JsonDict, nullable=False, default=dict
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
        onupdate=_utcnow,
    )


class UsageRecord(Base):
    """One metered provider completion (Phase 6 accounting, LLD §1.9).

    ``request_id`` is unique: accounting is idempotent on the gateway
    request id, so a retried write can never double-count spend.
    Token counts are provider-reported when the upstream supplies them;
    adapters fall back to labelled local estimates (Phase 5 contract).
    """

    __tablename__ = "usage_records"
    __table_args__ = (
        Index("idx_usage_tenant_time", "tenant_id", "created_at"),
        Index("uq_usage_request_id", "request_id", unique=True),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    api_key_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("api_keys.id", ondelete="SET NULL"), nullable=True
    )
    request_id: Mapped[str] = mapped_column(String, nullable=False)
    provider: Mapped[str] = mapped_column(String, nullable=False)
    model: Mapped[str] = mapped_column(String, nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(nullable=False, default=0)
    estimated_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(14, 6), nullable=False, default=Decimal("0")
    )
    pricing_version: Mapped[str] = mapped_column(String, nullable=False, default="")
    latency_ms: Mapped[float] = mapped_column(nullable=False, default=0.0)
    status: Mapped[str] = mapped_column(String, nullable=False, default="success")
    # Python-side default keeps bind formatting identical between inserts
    # and cursor comparisons (SQLite stores server defaults as plain text,
    # which would break keyset ordering equality against aware binds).
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=text("CURRENT_TIMESTAMP"),
    )


class AuditEvent(Base):
    """Append-only audit trail (auth/policy/guardrail/admin). Metadata is redacted."""

    __tablename__ = "audit_events"
    __table_args__ = (Index("idx_audit_tenant_time", "tenant_id", "created_at"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True
    )
    actor: Mapped[str | None] = mapped_column(String, nullable=True)
    event_type: Mapped[str] = mapped_column(String, nullable=False)
    outcome: Mapped[str] = mapped_column(String, nullable=False)
    event_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JsonDict, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    )
