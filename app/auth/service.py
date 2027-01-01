"""API-key authentication against hashed keys (LLD.md §1.2, SECURITY.md T01).

Every outcome (success or failure) writes an audit event containing only a
reason code — never key material. Hash verification is constant-time, and a
prefix miss still performs a dummy verification to blunt timing oracles.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    AuthenticationError,
    GatewayError,
    MissingApiKeyError,
    RevokedApiKeyError,
    TenantPolicyError,
)
from app.core.security import key_prefix, verify_api_key
from app.database.repositories import ApiKeyRepository, AuditRepository
from app.tenants.service import load_active_tenant


@dataclass(frozen=True)
class Principal:
    """The authenticated caller for one request."""

    tenant_id: UUID
    api_key_id: UUID
    scopes: frozenset[str]


async def _audit_auth(
    audit: AuditRepository,
    session: AsyncSession,
    *,
    tenant_id: UUID | None,
    actor: str | None,
    outcome: str,
    reason: str,
) -> None:
    await audit.create(
        session,
        tenant_id=tenant_id,
        actor=actor,
        event_type="auth",
        outcome=outcome,
        metadata={"reason": reason} if reason else {},
    )


async def authenticate(
    session: AsyncSession, authorization: str | None, pepper: str
) -> Principal:
    """Authenticate an ``Authorization: Bearer <key>`` header value."""
    if not pepper:
        raise GatewayError("Authentication is not configured.")
    audit = AuditRepository()
    keys = ApiKeyRepository()

    if not authorization or not authorization.startswith("Bearer "):
        await _audit_auth(
            audit,
            session,
            tenant_id=None,
            actor=None,
            outcome="failure",
            reason="missing_credentials",
        )
        raise MissingApiKeyError()

    raw_key = authorization.removeprefix("Bearer ").strip()
    if not raw_key:
        await _audit_auth(
            audit,
            session,
            tenant_id=None,
            actor=None,
            outcome="failure",
            reason="missing_credentials",
        )
        raise MissingApiKeyError()

    api_key = await keys.get_by_prefix(session, key_prefix(raw_key))
    if api_key is None:
        verify_api_key(raw_key, "0" * 64, pepper)  # timing equalisation
        await _audit_auth(
            audit,
            session,
            tenant_id=None,
            actor=None,
            outcome="failure",
            reason="invalid_api_key",
        )
        raise AuthenticationError()

    actor = str(api_key.id)
    if not verify_api_key(raw_key, api_key.key_hash, pepper):
        await _audit_auth(
            audit,
            session,
            tenant_id=api_key.tenant_id,
            actor=actor,
            outcome="failure",
            reason="invalid_api_key",
        )
        raise AuthenticationError()

    if api_key.status == "revoked":
        await _audit_auth(
            audit,
            session,
            tenant_id=api_key.tenant_id,
            actor=actor,
            outcome="failure",
            reason="revoked_api_key",
        )
        raise RevokedApiKeyError()

    expires_at = api_key.expires_at
    # SQLite returns naive datetimes; PostgreSQL returns aware ones.
    # Normalise naive values to UTC so the comparison never crashes.
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at is not None and expires_at <= datetime.now(UTC):
        await _audit_auth(
            audit,
            session,
            tenant_id=api_key.tenant_id,
            actor=actor,
            outcome="failure",
            reason="expired_api_key",
        )
        raise AuthenticationError()

    try:
        await load_active_tenant(session, api_key.tenant_id)
    except TenantPolicyError:
        await _audit_auth(
            audit,
            session,
            tenant_id=api_key.tenant_id,
            actor=actor,
            outcome="failure",
            reason="tenant_unavailable",
        )
        raise

    await _audit_auth(
        audit,
        session,
        tenant_id=api_key.tenant_id,
        actor=actor,
        outcome="success",
        reason="",
    )
    return Principal(
        tenant_id=api_key.tenant_id,
        api_key_id=api_key.id,
        scopes=frozenset(api_key.scopes),
    )
