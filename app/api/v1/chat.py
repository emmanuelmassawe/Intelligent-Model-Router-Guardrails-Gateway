"""POST /v1/chat/completions orchestration (Phases 2-4).

Order is the HLD invariant: authenticate (dependency) → tenant policy →
input guardrails → hybrid routing (Layer A validity, Layer B ranking)
→ provider → output guardrails. Denials at any stage are audited
(digests/codes only, never raw content) and raised *before* the next
stage runs; blocked input never reaches routing or a provider adapter.
Fallback execution on provider failure is Phase 6 reliability — Phase 4
records the ordered fallbacks in the decision log.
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
from app.policies.engine import PolicyEngine, PolicyRequestContext
from app.policies.service import load_policy
from app.providers.base import ProviderMessage, ProviderRequest
from app.providers.registry import ProviderRegistry
from app.routing.engine import NoCandidateError, UnknownModelError
from app.routing.schemas import RoutingDecision
from app.routing.service import RoutingService

router = APIRouter(tags=["chat"])


async def _audit_guardrail(
    session: AsyncSession, principal: Principal, result: RailCheckResult
) -> None:
    """Persist one guardrail decision (digest-only metadata, no raw text)."""
    await AuditRepository().create(
        session,
        tenant_id=principal.tenant_id,
        actor=str(principal.api_key_id),
        event_type="guardrail",
        outcome=result.status,
        metadata=result.audit_metadata(),
    )


async def _audit_routing(
    session: AsyncSession,
    principal: Principal,
    *,
    outcome: str,
    metadata: dict[str, object],
) -> None:
    """Persist one routing decision-log row (codes/estimates only)."""
    await AuditRepository().create(
        session,
        tenant_id=principal.tenant_id,
        actor=str(principal.api_key_id),
        event_type="routing",
        outcome=outcome,
        metadata=metadata,
    )


async def handle_chat_completion(
    payload: ChatCompletionRequest,
    *,
    principal: Principal,
    session: AsyncSession,
    registry: ProviderRegistry,
    routing: RoutingService,
    request_id: str,
    guardrails: GuardrailsService | None = None,
) -> ChatCompletionResponse:
    """Run one completion through policy, guardrails, routing, provider."""
    if payload.stream or payload.tools:
        raise ValidationError(
            "stream/tools are not supported yet (streaming deferred, ADR-0008)."
        )

    policy = await load_policy(session, principal.tenant_id)

    texts = [message.content for message in payload.messages]
    requested_model = payload.model or "auto"
    explicit_entry = (
        routing.find_model(requested_model) if requested_model != "auto" else None
    )
    requested_provider = explicit_entry.provider if explicit_entry else None

    context = PolicyRequestContext(
        tenant_id=principal.tenant_id,
        requested_model=requested_model,
        requested_provider=requested_provider,
        request_bytes=sum(len(text.encode("utf-8")) for text in texts),
        estimated_input_tokens=estimate_input_tokens(texts),
    )
    policy_decision = PolicyEngine().evaluate(context, policy)
    if not policy_decision.allowed:
        await AuditRepository().create(
            session,
            tenant_id=principal.tenant_id,
            actor=str(principal.api_key_id),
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
        await _audit_guardrail(session, principal, checked_input.result)
        input_status = checked_input.result.status
        if checked_input.result.blocked:
            raise GuardrailBlockedError()
        provider_messages = checked_input.messages

    # Hybrid routing on the guardrail-cleaned texts (Phase 4).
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
        )
    except UnknownModelError:
        await _audit_routing(
            session,
            principal,
            outcome="unknown_model",
            metadata={
                "strategy": payload.routing.strategy,
                "requested_model": requested_model,
            },
        )
        raise ModelNotFoundError() from None
    except NoCandidateError as exc:
        await _audit_routing(
            session,
            principal,
            outcome="no_candidate",
            metadata={
                "strategy": payload.routing.strategy,
                "requested_model": requested_model,
                "codes": list(exc.codes),
            },
        )
        raise ProviderUnavailableError() from None

    await _audit_routing(
        session, principal, outcome="selected", metadata=decision.audit_metadata()
    )

    adapter = registry.get(decision.provider)
    if adapter is None:
        raise ProviderUnavailableError()

    result = await adapter.generate(
        ProviderRequest(
            model=decision.model,
            messages=provider_messages,
            temperature=payload.temperature,
            max_tokens=payload.max_tokens,
            response_format=payload.response_format.type
            if payload.response_format is not None
            else None,
        )
    )

    final_content = result.content
    if guardrails is not None:
        checked_output = await guardrails.check_output(
            provider_messages, result.content
        )
        await _audit_guardrail(session, principal, checked_output.result)
        output_status = checked_output.result.status
        if checked_output.result.blocked:
            raise GuardrailBlockedError()
        final_content = checked_output.content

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
            routing=_routing_out(payload.routing.strategy, decision),
            guardrails=GuardrailsOut(input=input_status, output=output_status),
            estimated_cost_usd=f"{decision.estimated_cost_usd:.6f}",
        ),
    )


def _routing_out(strategy: str, decision: RoutingDecision) -> RoutingOut:
    """Project a routing decision into the public gateway block."""
    return RoutingOut(
        strategy=decision.strategy if decision.strategy else strategy,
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
    """Create a completion through the hybrid router and stub provider."""
    registry: ProviderRegistry = request.app.state.provider_registry
    guardrails: GuardrailsService | None = request.app.state.guardrails
    routing: RoutingService = request.app.state.routing
    return await handle_chat_completion(
        payload,
        principal=principal,
        session=session,
        registry=registry,
        routing=routing,
        request_id=get_request_id() or "unknown",
        guardrails=guardrails,
    )
