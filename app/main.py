"""FastAPI application factory.

Wires the request-id middleware, the public error model, root
health/readiness routes, the /v1 API, configured provider adapters
(stub always; real providers by server-env key, Phase 5), guardrails
(Phase 3), the hybrid router (Phase 4), and (when DATABASE_URL is set)
the async database engine/session factory. Phase 6 extends the
lifespan (Redis counters, reliability state) from here.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import cast

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.errors import register_error_handlers
from app.api.middleware import RequestIdMiddleware
from app.api.v1.health import router as health_router
from app.api.v1.metrics import router as metrics_router
from app.api.v1.router import api_v1_router
from app.core.config import Settings
from app.core.logging import configure_logging, get_logger
from app.database.session import create_engine, create_session_factory
from app.guardrails.nemo_adapter import NemoGuardrailsAdapter
from app.guardrails.service import GuardrailsService
from app.observability.metrics import MetricsRegistry
from app.providers.base import ProviderAdapter
from app.providers.openai_compatible import (
    AnthropicAdapter,
    CustomAdapter,
    GeminiAdapter,
    OpenAIAdapter,
)
from app.providers.registry import ProviderRegistry
from app.providers.stub import STUB_MODEL, StubProviderAdapter
from app.rate_limiting.service import (
    InMemoryRateLimiter,
    RateLimiter,
    RedisRateLimiter,
)
from app.reliability.circuit_breaker import CircuitRegistry
from app.reliability.failover import ReliabilityService
from app.reliability.retry import RetryPolicy
from app.routing.catalog import catalog_from_adapters
from app.routing.service import RoutingService
from app.usage.service import UsageService

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Startup/shutdown hooks; owns engine, NeMo, and Redis disposal."""
    yield
    guardrails = cast(GuardrailsService | None, getattr(app.state, "guardrails", None))
    if guardrails is not None:
        await guardrails.shutdown()
    limiter = getattr(app.state, "rate_limiter", None)
    if limiter is not None and hasattr(limiter, "aclose"):
        await limiter.aclose()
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


def _build_providers(settings: Settings) -> list[ProviderAdapter]:
    """Build configured adapters (Phase 5): stub always, real ones by env key.

    Keys/base URLs come from server settings only (env/secret manager).
    Logs name the provider being enabled — never the credential.
    """
    adapters: list[ProviderAdapter] = [StubProviderAdapter()]
    timeout = settings.provider_timeout_seconds
    if settings.openai_api_key:
        adapters.append(
            OpenAIAdapter(api_key=settings.openai_api_key, timeout_seconds=timeout)
        )
        logger.info("Provider configured: openai")
    if settings.gemini_api_key:
        adapters.append(
            GeminiAdapter(api_key=settings.gemini_api_key, timeout_seconds=timeout)
        )
        logger.info("Provider configured: gemini")
    if settings.anthropic_api_key:
        adapters.append(
            AnthropicAdapter(
                api_key=settings.anthropic_api_key, timeout_seconds=timeout
            )
        )
        logger.info("Provider configured: anthropic")
    if settings.custom_provider_base_url:
        models = tuple(
            m.strip() for m in settings.custom_provider_models.split(",") if m.strip()
        )
        adapters.append(
            CustomAdapter(
                base_url=settings.custom_provider_base_url,
                api_key=settings.custom_provider_api_key,
                models=models,
                timeout_seconds=timeout,
            )
        )
        logger.info("Provider configured: custom (%s models)", len(models))
    return adapters


def _build_rate_limiter(settings: Settings) -> RateLimiter:
    """Redis-backed limiter when REDIS_URL is set, else in-memory (dev/test)."""
    if settings.redis_url:
        return RedisRateLimiter(settings.redis_url)
    logger.warning("REDIS_URL not set; using in-memory rate limiter (single process)")
    return InMemoryRateLimiter()


def _build_reliability(settings: Settings) -> ReliabilityService:
    """Bounded retry + circuit-breaker failover executor (Phase 6)."""
    return ReliabilityService(
        policy=RetryPolicy(
            max_attempts_per_candidate=settings.reliability_per_candidate_attempts,
            max_total_attempts=settings.reliability_max_total_attempts,
            base_delay_seconds=settings.reliability_base_backoff_seconds,
            max_delay_seconds=settings.reliability_max_backoff_seconds,
            jitter=settings.reliability_jitter,
        ),
        circuits=CircuitRegistry(
            failure_threshold=settings.circuit_failure_threshold,
            cooldown_seconds=settings.circuit_cooldown_seconds,
        ),
        attempt_timeout_seconds=settings.provider_timeout_seconds,
    )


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
    adapters = _build_providers(resolved)
    registry = ProviderRegistry(adapters)
    application.state.provider_registry = registry
    application.state.guardrails = _build_guardrails(resolved, registry)
    application.state.routing = RoutingService(catalog_from_adapters(adapters))
    application.state.reliability = _build_reliability(resolved)
    application.state.rate_limiter = _build_rate_limiter(resolved)
    application.state.usage_service = UsageService()
    application.state.metrics = MetricsRegistry()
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
    application.include_router(metrics_router)
    application.include_router(api_v1_router)
    logger.info("Gateway application created (Phase 2 gateway core)")
    return application


app = create_app()
