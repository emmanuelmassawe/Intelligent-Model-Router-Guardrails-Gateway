"""FastAPI application factory (Phase 1 skeleton).

Phase 2 extends the lifespan to open the database pool, Redis client, and
NeMo guardrail service, and mounts the versioned API routers.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.v1.health import router as health_router
from app.core.config import Settings
from app.core.logging import configure_logging, get_logger

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Startup/shutdown hooks. Phase 2 wires DB/Redis/NeMo lifecycle here."""
    yield


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the FastAPI application. Tests pass explicit ``Settings``."""
    resolved = settings if settings is not None else Settings()
    configure_logging(resolved.log_level)
    application = FastAPI(
        title=resolved.app_name,
        version=resolved.app_version,
        lifespan=lifespan,
    )
    application.state.settings = resolved
    application.include_router(health_router)
    logger.info("Gateway application created (Phase 1 skeleton)")
    return application


app = create_app()
