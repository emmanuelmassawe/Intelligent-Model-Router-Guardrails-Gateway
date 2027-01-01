"""POST /v1/chat/completions orchestration (Phases 2-6).

Order: authenticate (dependency) → load tenant policy → rate limit →
policy evaluation (with live spend/token counters) → input guardrails →
hybrid routing (Layer A validity incl. circuit snapshot, Layer B
ranking) → reliability execution (bounded retry, circuit, failover to
Layer-A-valid fallbacks only) → output guardrails → usage accounting.
Every stage audits codes/digests only (never raw content) and raises
before the next stage runs. Successful completions are metered
idempotently on ``request_id``; output-blocked completions are still
metered (the tokens were spent) with ``status="output_blocked"``.
"""

import time
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request as StarletteRequest

from app.api.v1.schemas import (
    ChatCompletionRequest,
    ChatCompletionResponse,
    ChoiceMessage,
    CompletionChoice,
    GatewayOut,
    GuardrailsOut,
    RoutingOut,
    UsageOut,
)
from app.auth.dependencies import RequireScopes, get_current_principal
from app.auth.service import Principal
from app.core.context import get_request_id
from app.core.exceptions import (
    GatewayError,
    GuardrailBlockedError,
    ModelNotFoundError,
    ProviderUnavailableError,
    TenantPolicyError,
    ValidationError,
)
from app.core.tokens import estimate_input_tokens
from app.database.repositories import AuditRepository
from app.database.session import get_db_session
from app.guardrails.schemas import RailCheckResult
from app.guardrails.service import GuardrailsService
from app.observability.metrics import MetricsRegistry
from app.policies.engine import PolicyEngine, PolicyRequestContext, RuntimeState
from app.policies.service import load_policy
from app.providers.base import ProviderMessage, ProviderRequest
from app.providers.registry import ProviderRegistry
from app.rate_limiting.service import (
    RateLimiter,
    rate_limit_from_policy,
    rejection_error,
)
from app.reliability.failover import (
    AttemptOutcome,
    Candidate,
    ReliabilityExhaustedError,
    ReliabilityService,
)
from app.routing.engine import NoCandidateError, UnknownModelError
from app.routing.schemas import RoutingDecision
from app.routing.service import RoutingService
from app.usage.cost_calculator import PRICING_VERSION, estimate_cost_usd
from app.usage.service import UsageService

router = APIRouter(tags=["chat"])


async def _audit(
    session: AsyncSession,
    principal: Principal,
    *,
    event_type: str,
    outcome: str,
    metadata: dict[str, object],
) -> None:
    """Persist one audit row (metadata is codes/digests/estimates only)."""
    await AuditRepository().create(
        session,
        tenant_id=principal.tenant_id,
        actor=str(principal.api_key_id),
        event_type=event_type,
        outcome=outcome,
        metadata=metadata,
    )


async def _audit_guardrail(
    session: AsyncSession,
    principal: Principal,
    result: RailCheckResult,
    metrics: MetricsRegistry,
) -> None:
    """Persist one guardrail decision and its metric (no raw text)."""
    await _audit(
        session,
        principal,
        event_type="guardrail",
        outcome=result.status,
        metadata=result.audit_metadata(),
    )
    metrics.inc(
        "guardrail_decisions_total", {"rail": result.rail, "outcome": result.status}
    )


def _record_attempt_metrics(
    metrics: MetricsRegistry, attempts: tuple[AttemptOutcome, ...]
) -> None:
    """Provider attempt/latency/retry metrics from an execution trail."""
    seen: set[tuple[str, str]] = set()
    for attempt in attempts:
        metrics.inc(
            "provider_attempts_total",
            {"provider": attempt.provider, "outcome": attempt.outcome},
        )
        if attempt.outcome != "circuit_open":
            metrics.observe(
                "provider_latency_seconds",
                {"provider": attempt.provider},
                attempt.latency_ms / 1000.0,
            )
        key = (attempt.provider, attempt.model)
        if key in seen:
            metrics.inc("provider_retries_total", {"provider": attempt.provider})
        seen.add(key)


async def _audit_attempts(
    session: AsyncSession,
    principal: Principal,
    attempts: tuple[AttemptOutcome, ...],
    metrics: MetricsRegistry,
) -> None:
    for attempt in attempts:
        await _audit(
            session,
            principal,
            event_type="reliability",
            outcome=attempt.outcome,
            metadata=attempt.audit_metadata(),
        )
    _record_attempt_metrics(metrics, attempts)


async def handle_chat_completion(
    payload: ChatCompletionRequest,
    *,
    principal: Principal,
    session: AsyncSession,
    registry: ProviderRegistry,
    routing: RoutingService,
    reliability: ReliabilityService,
    rate_limiter: RateLimiter,
    usage_service: UsageService,
    metrics: MetricsRegistry,
    request_id: str,
    guardrails: GuardrailsService | None = None,
) -> ChatCompletionResponse:
    """Run one completion; gateway outcome/duration metrics wrap the flow."""
    started = time.perf_counter()
    try:
        response = await _execute_chat(
            payload,
            principal=principal,
            session=session,
            registry=registry,
            routing=routing,
            reliability=reliability,
            rate_limiter=rate_limiter,
            usage_service=usage_service,
            metrics=metrics,
            request_id=request_id,
            guardrails=guardrails,
        )
    except GatewayError as exc:
        metrics.inc("gateway_requests_total", {"outcome": exc.code})
        metrics.observe(
            "gateway_request_duration_seconds",
            {"route": "chat_completions"},
            time.perf_counter() - started,
        )
        raise
    metrics.inc("gateway_requests_total", {"outcome": "success"})
    metrics.observe(
        "gateway_request_duration_seconds",
        {"route": "chat_completions"},
        time.perf_counter() - started,
    )
    return response


async def _execute_chat(
    payload: ChatCompletionRequest,
    *,
    principal: Principal,
    session: AsyncSession,
    registry: ProviderRegistry,
    routing: RoutingService,
    reliability: ReliabilityService,
    rate_limiter: RateLimiter,
    usage_service: UsageService,
    metrics: MetricsRegistry,
    request_id: str,
    guardrails: GuardrailsService | None,
) -> ChatCompletionResponse:
    """The staged chat flow (policy → limits → guardrails → routing → provider)."""
    if payload.stream or payload.tools:
        raise ValidationError(
            "stream/tools are not supported yet (streaming deferred, ADR-0008)."
        )

    policy = await load_policy(session, principal.tenant_id)

    # Request-rate limit (availability control; fail-open degraded on
    # Redis outage for normal tenants, fail-closed for high-risk).
    max_requests, window_seconds = rate_limit_from_policy(policy.request_rate_limit)
    limit_result = await rate_limiter.check(
        tenant_id=principal.tenant_id,
        api_key_id=principal.api_key_id,
        max_requests=max_requests,
        window_seconds=window_seconds,
        high_risk=bool(policy.privacy.get("high_risk")),
    )
    if limit_result.degraded:
        metrics.inc("rate_limit_degraded_total")
    if not limit_result.allowed:
        metrics.inc("rate_limit_rejections_total", {"outcome": "rejected"})
        await _audit(
            session,
            principal,
            event_type="rate_limit",
            outcome="rejected",
            metadata={
                "max_requests": max_requests,
                "window_seconds": window_seconds,
                "retry_after_seconds": limit_result.retry_after_seconds,
            },
        )
        raise rejection_error(limit_result)

    texts = [message.content for message in payload.messages]
    requested_model = payload.model or "auto"
    explicit_entry = (
        routing.find_model(requested_model) if requested_model != "auto" else None
    )
    requested_provider = explicit_entry.provider if explicit_entry else None

    month_spend, month_tokens = await usage_service.month_totals(
        session, principal.tenant_id
    )
    context = PolicyRequestContext(
        tenant_id=principal.tenant_id,
        requested_model=requested_model,
        requested_provider=requested_provider,
        request_bytes=sum(len(text.encode("utf-8")) for text in texts),
        estimated_input_tokens=estimate_input_tokens(texts),
    )
    policy_decision = PolicyEngine().evaluate(
        context,
        policy,
        RuntimeState(month_spend_usd=month_spend, month_tokens=month_tokens),
    )
    if not policy_decision.allowed:
        await _audit(
            session,
            principal,
            event_type="policy",
            outcome="denied",
            metadata={
                "violated_rules": list(policy_decision.violated_rules),
                "requested_model": requested_model,
                "provider": requested_provider or "auto",
            },
        )
        raise TenantPolicyError()

    provider_messages = tuple(
        ProviderMessage(role=m.role, content=m.content) for m in payload.messages
    )
    input_status = "disabled"
    output_status = "disabled"
    if guardrails is not None:
        checked_input = await guardrails.check_input(provider_messages)
        await _audit_guardrail(session, principal, checked_input.result, metrics)
        input_status = checked_input.result.status
        if checked_input.result.blocked:
            raise GuardrailBlockedError()
        provider_messages = checked_input.messages

    # Hybrid routing on guardrail-cleaned texts; circuit-open providers
    # are excluded at Layer A via the reliability snapshot.
    cleaned_texts = [message.content for message in provider_messages]
    try:
        decision = routing.route(
            texts=cleaned_texts,
            policy=policy,
            policy_decision=policy_decision,
            requested_model=requested_model,
            strategy=payload.routing.strategy,
            estimated_input_tokens=estimate_input_tokens(cleaned_texts),
            max_tokens=payload.max_tokens,
            response_format=payload.response_format.type
            if payload.response_format is not None
            else None,
            excluded_providers=reliability.circuits.open_providers(),
        )
    except UnknownModelError:
        metrics.inc(
            "routing_decisions_total",
            {
                "strategy": payload.routing.strategy,
                "category": "unknown",
                "outcome": "unknown_model",
            },
        )
        await _audit(
            session,
            principal,
            event_type="routing",
            outcome="unknown_model",
            metadata={
                "strategy": payload.routing.strategy,
                "requested_model": requested_model,
            },
        )
        raise ModelNotFoundError() from None
    except NoCandidateError as exc:
        metrics.inc(
            "routing_decisions_total",
            {
                "strategy": payload.routing.strategy,
                "category": "none",
                "outcome": "no_candidate",
            },
        )
        await _audit(
            session,
            principal,
            event_type="routing",
            outcome="no_candidate",
            metadata={
                "strategy": payload.routing.strategy,
                "requested_model": requested_model,
                "codes": list(exc.codes),
            },
        )
        raise ProviderUnavailableError() from None

    await _audit(
        session,
        principal,
        event_type="routing",
        outcome="selected",
        metadata=decision.audit_metadata(),
    )
    metrics.inc(
        "routing_decisions_total",
        {
            "strategy": decision.strategy,
            "category": decision.category,
            "outcome": "selected",
        },
    )

    # Ordered candidates: selected first, then Layer-A-valid fallbacks.
    candidates: list[Candidate] = []
    route_options = [(decision.provider, decision.model)] + [
        (fallback.provider, fallback.model) for fallback in decision.fallbacks
    ]
    for provider_name, model_id in route_options:
        adapter = registry.get(provider_name)
        if adapter is not None:
            candidates.append((adapter, model_id))
    if not candidates:
        raise ProviderUnavailableError()

    response_format = (
        payload.response_format.type if payload.response_format is not None else None
    )

    def make_request(model_id: str) -> ProviderRequest:
        return ProviderRequest(
            model=model_id,
            messages=provider_messages,
            temperature=payload.temperature,
            max_tokens=payload.max_tokens,
            response_format=response_format,
        )

    provider_started = time.perf_counter()
    try:
        execution = await reliability.execute(
            candidates=candidates,
            make_request=make_request,
        )
    except ReliabilityExhaustedError as exhausted:
        await _audit_attempts(session, principal, exhausted.attempts, metrics)
        raise exhausted.last_error from None
    await _audit_attempts(session, principal, execution.attempts, metrics)
    result = execution.response
    provider_latency_ms = (time.perf_counter() - provider_started) * 1000.0

    final_content = result.content
    output_blocked = False
    if guardrails is not None:
        checked_output = await guardrails.check_output(
            provider_messages, result.content
        )
        await _audit_guardrail(session, principal, checked_output.result, metrics)
        output_status = checked_output.result.status
        output_blocked = checked_output.result.blocked
        if not output_blocked:
            final_content = checked_output.content

    # Meter the completion (tokens were spent even if output rails block).
    entry = routing.find_model(result.model)
    recorded = await usage_service.record(
        session,
        tenant_id=principal.tenant_id,
        api_key_id=principal.api_key_id,
        request_id=request_id,
        provider=result.provider,
        model=result.model,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        estimated_cost_usd=estimate_cost_usd(
            entry, result.prompt_tokens, result.completion_tokens
        ),
        pricing_version=PRICING_VERSION,
        latency_ms=provider_latency_ms,
        status="output_blocked" if output_blocked else "success",
    )
    actual_cost = estimate_cost_usd(
        entry, result.prompt_tokens, result.completion_tokens
    )
    if recorded is not None:
        metrics.inc(
            "usage_tokens_total",
            {"provider": result.provider, "model": result.model, "kind": "input"},
            amount=float(result.prompt_tokens),
        )
        metrics.inc(
            "usage_tokens_total",
            {"provider": result.provider, "model": result.model, "kind": "output"},
            amount=float(result.completion_tokens),
        )
        metrics.inc(
            "usage_estimated_cost_usd_total",
            {"provider": result.provider, "model": result.model},
            amount=float(actual_cost),
        )

    if output_blocked:
        raise GuardrailBlockedError()

    return ChatCompletionResponse(
        id=f"chatcmpl-gwg-{uuid4().hex[:24]}",
        created=int(time.time()),
        model=result.model,
        provider=result.provider,
        choices=[
            CompletionChoice(
                index=0,
                message=ChoiceMessage(role="assistant", content=final_content),
                finish_reason=result.finish_reason,
            )
        ],
        usage=UsageOut(
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            total_tokens=result.total_tokens,
        ),
        gateway=GatewayOut(
            request_id=request_id,
            routing=_routing_out(decision),
            guardrails=GuardrailsOut(input=input_status, output=output_status),
            estimated_cost_usd=f"{actual_cost:.6f}",
        ),
    )


def _routing_out(decision: RoutingDecision) -> RoutingOut:
    """Project a routing decision into the public gateway block."""
    return RoutingOut(
        strategy=decision.strategy,
        category=decision.category,
        reason=decision.reason,
        fallback_candidates=[f"{f.provider}/{f.model}" for f in decision.fallbacks],
    )


@router.post("/chat/completions", response_model=ChatCompletionResponse)
async def create_chat_completion(
    payload: ChatCompletionRequest,
    request: StarletteRequest,
    principal: Annotated[Principal, Depends(get_current_principal)],
    _scope: Annotated[Principal, Depends(RequireScopes("chat:completions"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ChatCompletionResponse:
    """Create a completion through limits, policy, guardrails, routing, provider."""
    registry: ProviderRegistry = request.app.state.provider_registry
    guardrails: GuardrailsService | None = request.app.state.guardrails
    routing: RoutingService = request.app.state.routing
    reliability: ReliabilityService = request.app.state.reliability
    rate_limiter: RateLimiter = request.app.state.rate_limiter
    usage_service: UsageService = request.app.state.usage_service
    metrics: MetricsRegistry = request.app.state.metrics
    return await handle_chat_completion(
        payload,
        principal=principal,
        session=session,
        registry=registry,
        routing=routing,
        reliability=reliability,
        rate_limiter=rate_limiter,
        usage_service=usage_service,
        metrics=metrics,
        request_id=get_request_id() or "unknown",
        guardrails=guardrails,
    )
