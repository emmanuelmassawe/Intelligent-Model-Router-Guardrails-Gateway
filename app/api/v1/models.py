"""GET /v1/models — tenant-policy-filtered catalog (Phase 4: routing registry)."""

from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas import ModelInfoOut, ModelListOut
from app.auth.dependencies import RequireScopes
from app.auth.service import Principal
from app.database.session import get_db_session
from app.policies.schemas import TenantPolicy
from app.policies.service import load_policy
from app.routing.catalog import ModelEntry
from app.routing.service import RoutingService

router = APIRouter(tags=["models"])


def _visible_entries(routing: RoutingService, policy: TenantPolicy) -> list[ModelEntry]:
    """Catalog entries the tenant policy allows (provider + model allowlists)."""
    allowed_providers = policy.allowed_providers
    allowed_models = policy.allowed_models
    blocked = set(policy.privacy.get("blocked_providers") or [])
    visible: list[ModelEntry] = []
    for entry in routing.catalog:
        if entry.provider not in allowed_providers or entry.provider in blocked:
            continue
        if allowed_models and entry.model_id not in allowed_models:
            continue
        visible.append(entry)
    return visible


@router.get("/models", response_model=ModelListOut)
async def list_models(
    request: Request,
    principal: Annotated[Principal, Depends(RequireScopes("models:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ModelListOut:
    """List models visible to the calling tenant (policy-filtered)."""
    policy = await load_policy(session, principal.tenant_id)
    routing = cast(RoutingService, request.app.state.routing)
    data = [
        ModelInfoOut(
            id=entry.model_id,
            provider=entry.provider,
            capabilities={
                "chat": entry.capabilities.chat,
                "tools": entry.capabilities.tools,
                "vision": entry.capabilities.vision,
                "structured_output": entry.capabilities.structured_output,
                "streaming": entry.capabilities.streaming,
            },
            context_window=entry.capabilities.context_window,
        )
        for entry in _visible_entries(routing, policy)
    ]
    return ModelListOut(data=data)
