"""GET /v1/usage — own-tenant usage records (Phase 6, API_SPEC §3.3).

Tenant comes from the authenticated key only; cross-tenant access is
impossible by construction (repository filters every query by
``tenant_id``). Pagination is keyset-based via an opaque cursor.
"""

import base64
import json
from datetime import UTC, datetime
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas import UsageListOut, UsageRecordOut
from app.auth.dependencies import RequireScopes
from app.auth.service import Principal
from app.core.exceptions import ValidationError
from app.database.models import UsageRecord
from app.database.session import get_db_session
from app.usage.service import UsageService

router = APIRouter(tags=["usage"])


def _parse_ts(value: str | None, name: str) -> datetime | None:
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValidationError(f"Invalid {name} timestamp.") from None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed


def _encode_cursor(row: UsageRecord) -> str:
    payload = json.dumps([row.created_at.isoformat(), str(row.id)])
    return base64.urlsafe_b64encode(payload.encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode())
        created_iso, row_id = json.loads(raw.decode())
        created = datetime.fromisoformat(str(created_iso))
        if created.tzinfo is None:
            created = created.replace(tzinfo=UTC)
        return created, UUID(str(row_id))
    except Exception:
        raise ValidationError("Invalid cursor.") from None


def _format_ts(value: datetime) -> str:
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value
    return aware.astimezone(UTC).isoformat().replace("+00:00", "Z")


@router.get("/usage", response_model=UsageListOut)
async def list_usage(
    request: Request,
    principal: Annotated[Principal, Depends(RequireScopes("usage:read"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    from_ts: str | None = Query(default=None, alias="from"),
    to_ts: str | None = Query(default=None, alias="to"),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = None,
) -> UsageListOut:
    """List the calling tenant's usage records, newest first."""
    service = cast(UsageService, request.app.state.usage_service)
    rows = await service.list_for_tenant(
        session,
        principal.tenant_id,
        from_ts=_parse_ts(from_ts, "from"),
        to_ts=_parse_ts(to_ts, "to"),
        limit=limit + 1,
        cursor=_decode_cursor(cursor) if cursor else None,
    )
    page = list(rows[:limit])
    next_cursor = _encode_cursor(page[-1]) if len(rows) > limit and page else None
    return UsageListOut(
        data=[
            UsageRecordOut(
                request_id=row.request_id,
                provider=row.provider,
                model=row.model,
                input_tokens=row.prompt_tokens,
                output_tokens=row.completion_tokens,
                total_tokens=row.total_tokens,
                estimated_cost_usd=f"{row.estimated_cost_usd:.6f}",
                latency_ms=row.latency_ms,
                status=row.status,
                created_at=_format_ts(row.created_at),
            )
            for row in page
        ],
        next_cursor=next_cursor,
    )
