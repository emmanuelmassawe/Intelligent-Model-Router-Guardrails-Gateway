"""FastAPI application factory (Phase 2 gateway core).

Wires the request-id middleware, the public error model, root
health/readiness routes, the /v1 API, the Phase 2 stub provider registry,
and (when DATABASE_URL is set) the async database engine/session factory.
Phases 3-6 extend the lifespan (NeMo, Redis, providers) from here.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import cast

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.errors import register_error_handlers
from app.api.middleware import RequestIdMiddleware
from app.api.v1.health import router as health_router
from app.api.v1.router import api_v1_router
from app.core.config import Settings
from app.core.logging import configure_logging, get_logger
from app.database.session import create_engine, create_session_factory
from app.guardrails.nemo_adapter import NemoGuardrailsAdapter
from app.guardrails.service import GuardrailsService
from app.providers.registry import ProviderRegistry
from app.providers.stub import STUB_MODEL, StubProviderAdapter
from app.routing.catalog import default_catalog
from app.routing.service import RoutingService

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Startup/shutdown hooks; owns engine and NeMo disposal."""
    yield
    guardrails = cast(GuardrailsService | None, getattr(app.state, "guardrails", None))
    if guardrails is not None:
        await guardrails.shutdown()
    engine = cast(AsyncEngine | None, getattr(app.state, "engine", None))
    if engine is not None:
        await engine.dispose()


def _build_guardrails(
    settings: Settings, registry: ProviderRegistry
) -> GuardrailsService:
    """Build the Phase 3 guardrails service (always present).

    Deterministic validators always run. NeMo is built only when
    ``GUARDRAILS_ENABLED`` is true; disabling it leaves the
    deterministic layer standing alone. A build failure with NeMo
    required keeps the deterministic layer and is reported via
    ``/ready``; with ``GUARDRAILS_FAIL_CLOSED`` the NeMo rail then
    blocks instead of passing (ADR-0004). The safety model is the
    gateway's own routed stub provider in this phase (real judge
    models arrive with Phase 5 providers).
    """
    nemo: NemoGuardrailsAdapter | None = None
    if settings.guardrails_enabled:
        judge = registry.get(StubProviderAdapter.name)
        if judge is not None:
            try:
                nemo = NemoGuardrailsAdapter(
                    config_path=settings.nemo_config_path,
                    judge=judge,
                    judge_model=STUB_MODEL,
                    timeout_seconds=settings.guardrails_timeout_seconds,
                )
            except Exception:
                logger.warning(
                    "NeMo Guardrails failed to build; deterministic rail only",
                    exc_info=True,
                )
    return GuardrailsService(settings, nemo=nemo)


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
    registry = ProviderRegistry([StubProviderAdapter()])
    application.state.provider_registry = registry
    application.state.guardrails = _build_guardrails(resolved, registry)
    application.state.routing = RoutingService(default_catalog())
    if resolved.database_url:
        engine = create_engine(resolved)
        application.state.engine = engine
        application.state.session_factory = create_session_factory(engine)
    else:
        application.state.engine = None
        application.state.session_factory = None

    application.add_middleware(RequestIdMiddleware)
    register_error_handlers(application)
    application.include_router(health_router)
    application.include_router(api_v1_router)
    logger.info("Gateway application created (Phase 2 gateway core)")
    return application


app = create_app()
