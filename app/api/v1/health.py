"""Liveness/readiness endpoints (API_SPEC.md §3.4, DEPLOYMENT.md §7).

``/health`` is pure liveness (no dependency checks). ``/ready`` (Phase 2)
pings the database — the one dependency the gateway core cannot serve
without — and probes Redis when configured. Redis/NeMo gaps are reported
as warnings until their phases (6/3) make them hard requirements; the
503 path is reserved for "database unavailable", failing closed.
"""

from typing import cast

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from redis import asyncio as aioredis
from sqlalchemy import text

from app.core.config import Settings
from app.core.logging import get_logger

router = APIRouter(tags=["health"])
logger = get_logger(__name__)


def _settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


@router.get("/health")
def health(request: Request) -> dict[str, str]:
    """Liveness probe: the process is up. Never touches dependencies."""
    settings = _settings(request)
    return {
        "status": "ok",
        "service": settings.app_name,
        "version": settings.app_version,
    }


@router.get("/ready")
async def ready(request: Request) -> JSONResponse:
    """Readiness probe: database required (Phase 2), Redis/NeMo reported."""
    settings = _settings(request)
    checks: dict[str, str] = {}
    warnings: list[str] = []

    factory = getattr(request.app.state, "session_factory", None)
    database_ok = False
    if factory is None:
        checks["database"] = "not_configured"
    else:
        try:
            async with factory() as session:
                await session.execute(text("SELECT 1"))
            checks["database"] = "ok"
            database_ok = True
        except Exception:
            logger.warning("Readiness database check failed")
            checks["database"] = "error"

    if settings.redis_url:
        client = aioredis.from_url(settings.redis_url, socket_connect_timeout=1.0)  # type: ignore[no-untyped-call]
        try:
            await client.ping()
            checks["redis"] = "ok"
        except Exception:
            logger.warning("Readiness redis check failed")
            checks["redis"] = "error"
            warnings.append("redis_unavailable")
        finally:
            await client.aclose()
    else:
        checks["redis"] = "not_configured"
        warnings.append("redis_not_configured")

    guardrails = getattr(request.app.state, "guardrails", None)
    if guardrails is None:
        checks["nemo"] = "disabled"
        warnings.append("guardrails_disabled")
    else:
        checks["nemo"] = guardrails.nemo_status
        if checks["nemo"] != "ok":
            warnings.append(f"nemo_{checks['nemo']}")

    status_code = 200 if database_ok else 503
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "ok" if database_ok else "not_ready",
            "checks": checks,
            "warnings": warnings,
        },
    )
