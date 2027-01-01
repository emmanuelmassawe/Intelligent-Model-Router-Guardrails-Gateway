"""Liveness/readiness endpoints (API_SPEC.md §3.4, DEPLOYMENT.md §7).

``/health`` is pure liveness (no dependency checks) and works in Phase 1.
``/ready`` honestly reports 503 in the skeleton: real database/Redis/NeMo
checks are implemented with the Phase 2 gateway core.
"""

from typing import cast

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.core.config import Settings

router = APIRouter(tags=["health"])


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
def ready(request: Request) -> JSONResponse:
    """Readiness probe (Phase 2 implements real dependency checks)."""
    _settings(request)  # settings are wired by the app factory
    return JSONResponse(
        status_code=503,
        content={
            "status": "not_ready",
            "checks": {
                "database": "not_configured",
                "redis": "not_configured",
                "nemo": "not_configured",
            },
            "detail": "Dependency readiness checks are implemented in Phase 2.",
        },
    )
