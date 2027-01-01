"""GET /v1/models — tenant-policy-filtered catalog (Phase 2: stub only)."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas import ModelInfoOut, ModelListOut
from app.auth.dependencies import RequireScopes
from app.auth.service import Principal
from app.database.session import get_db_session
from app.policies.service import load_policy
from app.providers.stub import STUB_MODEL

router = APIRouter(tags=["models"])


@router.get("/models", response_model=ModelListOut)
async def list_models(
    principal: Annotated[Principal, Depends(RequireScopes("models:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ModelListOut:
    """List models visible to the calling tenant (policy-filtered)."""
    policy = await load_policy(session, principal.tenant_id)
    data: list[ModelInfoOut] = []
    if "stub" in policy.allowed_providers and (
        not policy.allowed_models or STUB_MODEL in policy.allowed_models
    ):
        data.append(
            ModelInfoOut(
                id=STUB_MODEL,
                provider="stub",
                capabilities={
                    "chat": True,
                    "tools": False,
                    "vision": False,
                    "structured_output": False,
                    "streaming": False,
                },
                context_window=4096,
            )
        )
    return ModelListOut(data=data)
