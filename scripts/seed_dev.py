"""Seed a disposable local-dev tenant + API key (Phase 2 tooling).

Local development only: creates tenant ``dev-tenant`` with a permissive
stub-only policy and prints a fresh API key exactly once. Requires
``DATABASE_URL`` (tables must exist — run ``alembic upgrade head`` first)
and ``GWG_API_KEY_PEPPER`` in the environment. Never run against shared or
production data; never commit the printed key.
"""

import asyncio
import sys
from uuid import UUID

from app.core.config import Settings
from app.core.security import generate_api_key, hash_api_key
from app.database.repositories import (
    ApiKeyRepository,
    TenantPolicyRepository,
    TenantRepository,
)
from app.database.session import create_engine, create_session_factory

DEV_TENANT_NAME = "dev-tenant"
DEV_SCOPES = ["chat:completions", "models:read", "usage:read"]


async def seed(settings: Settings) -> tuple[UUID, UUID, str]:
    """Create the dev tenant/policy/key; return (tenant_id, key_id, plaintext_key)."""
    pepper = settings.require_api_key_pepper()
    engine = create_engine(settings)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            tenants = TenantRepository()
            tenant = await tenants.get_by_name(session, DEV_TENANT_NAME)
            if tenant is None:
                tenant = await tenants.create(session, DEV_TENANT_NAME)

            policies = TenantPolicyRepository()
            if await policies.get_by_tenant(session, tenant.id) is None:
                await policies.create(
                    session,
                    tenant_id=tenant.id,
                    allowed_providers=["stub"],
                    request_rate_limit={"window_s": 60, "max_requests": 120},
                )

            raw_key, prefix = generate_api_key()
            api_key = await ApiKeyRepository().create(
                session,
                tenant_id=tenant.id,
                key_prefix=prefix,
                key_hash=hash_api_key(raw_key, pepper),
                scopes=DEV_SCOPES,
            )
            await session.commit()
            return tenant.id, api_key.id, raw_key
    finally:
        await engine.dispose()


def main() -> int:
    settings = Settings()
    try:
        tenant_id, api_key_id, raw_key = asyncio.run(seed(settings))
    except RuntimeError as exc:  # configuration errors: names only, no values
        print(f"Seed failed: {exc}", file=sys.stderr)
        return 2
    print("Dev tenant ready (local development only).")
    print(f"tenant_id={tenant_id}")
    print(f"api_key_id={api_key_id}")
    print("API_KEY (shown once - store in your secret manager, never commit):")
    print(raw_key)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
