"""FastAPI dependencies for authentication (LLD.md §1.2).

``get_current_principal`` yields the principal and manages the tenant
context variable for the exact duration of the request.
"""

from collections.abc import AsyncIterator
from typing import Annotated, cast

from fastapi import Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.auth.service import Principal, authenticate
from app.core.config import Settings
from app.core.context import tenant_id_var
from app.core.exceptions import AuthorizationError, GatewayError
from app.database.session import get_db_session


async def get_current_principal(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    authorization: Annotated[str | None, Header()] = None,
) -> AsyncIterator[Principal]:
    """Authenticate the request's Bearer key and bind tenant context."""
    settings = cast(Settings, request.app.state.settings)
    try:
        pepper = settings.require_api_key_pepper()
    except RuntimeError:
        raise GatewayError("Authentication is not configured.") from None

    principal = await authenticate(session, authorization, pepper)
    token = tenant_id_var.set(principal.tenant_id)
    try:
        yield principal
    finally:
        tenant_id_var.reset(token)


class RequireScopes:
    """Scope guard dependency: ``Depends(RequireScopes('chat:completions'))``."""

    def __init__(self, *required: str) -> None:
        self.required = frozenset(required)

    async def __call__(
        self, principal: Annotated[Principal, Depends(get_current_principal)]
    ) -> Principal:
        if "*" not in principal.scopes and not self.required.issubset(principal.scopes):
            raise AuthorizationError()
        return principal
