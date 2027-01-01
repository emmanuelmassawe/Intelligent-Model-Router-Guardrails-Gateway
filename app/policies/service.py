"""Loading the effective tenant policy (fail closed when unconfigured)."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import TenantPolicyError
from app.database.repositories import TenantPolicyRepository
from app.policies.schemas import TenantPolicy


async def load_policy(session: AsyncSession, tenant_id: UUID) -> TenantPolicy:
    """Return the tenant's policy; a tenant without one may do nothing."""
    row = await TenantPolicyRepository().get_by_tenant(session, tenant_id)
    if row is None:
        raise TenantPolicyError("Tenant policy is not configured.")
    return TenantPolicy.from_row(row)
