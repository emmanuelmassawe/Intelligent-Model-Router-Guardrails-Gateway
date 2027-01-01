"""Tenant loading and activation rules (LLD.md §1.3)."""

from enum import StrEnum
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import TenantPolicyError
from app.database.models import Tenant
from app.database.repositories import TenantRepository


class TenantStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DISABLED = "disabled"


async def load_active_tenant(session: AsyncSession, tenant_id: UUID) -> Tenant:
    """Load a tenant and require it to be active (fail closed otherwise)."""
    tenant = await TenantRepository().get_by_id(session, tenant_id)
    if tenant is None or tenant.status != TenantStatus.ACTIVE.value:
        raise TenantPolicyError("Tenant is not active.")
    return tenant
