"""POST /v1/chat/completions orchestration (Phases 2-3).

Order is the HLD invariant: authenticate (dependency) → tenant policy →
input guardrails → provider → output guardrails. Denials at any stage
are audited (digests only, never raw content) and raised *before* the
next stage runs; blocked input never reaches a provider adapter.
Phase 4 replaces stub preselection with the hybrid router.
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
from app.providers.stub import STUB_MODEL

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


async def handle_chat_completion(
    payload: ChatCompletionRequest,
    *,
    principal: Principal,
    session: AsyncSession,
    registry: ProviderRegistry,
    request_id: str,
    guardrails: GuardrailsService | None = None,
) -> ChatCompletionResponse:
    """Run one completion through policy, guardrails, then the provider."""
    if payload.stream or payload.tools:
        raise ValidationError(
            "stream/tools are not supported yet (streaming deferred, ADR-0008)."
        )

    policy = await load_policy(session, principal.tenant_id)

    texts = [message.content for message in payload.messages]
    requested_model = payload.model or "auto"
    selected_model = STUB_MODEL if requested_model == "auto" else requested_model
    # Phase 2 stub preselection only; Phase 4 routing decides for real.
    provider_name = "stub"

    context = PolicyRequestContext(
        tenant_id=principal.tenant_id,
        requested_model=requested_model,
        requested_provider=provider_name if selected_model == STUB_MODEL else None,
        request_bytes=sum(len(text.encode("utf-8")) for text in texts),
        estimated_input_tokens=estimate_input_tokens(texts),
    )
    decision = PolicyEngine().evaluate(context, policy)
    if not decision.allowed:
        await AuditRepository().create(
            session,
            tenant_id=principal.tenant_id,
            actor=str(principal.api_key_id),
            event_type="policy",
            outcome="denied",
            metadata={
                "violated_rules": list(decision.violated_rules),
                "requested_model": requested_model,
                "provider": provider_name,
            },
        )
        raise TenantPolicyError()

    if requested_model not in ("auto", STUB_MODEL):
        raise ModelNotFoundError()

    adapter = registry.get(provider_name)
    if adapter is None:
        raise ProviderUnavailableError()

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

    result = await adapter.generate(
        ProviderRequest(
            model=selected_model,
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
            routing=RoutingOut(
                strategy=payload.routing.strategy,
                category="stub",
                reason="Phase 2 stub provider; routing arrives in Phase 4.",
                fallback_candidates=[],
            ),
            guardrails=GuardrailsOut(input=input_status, output=output_status),
            estimated_cost_usd="0.000000",
        ),
    )


@router.post("/chat/completions", response_model=ChatCompletionResponse)
async def create_chat_completion(
    payload: ChatCompletionRequest,
    request: StarletteRequest,
    principal: Annotated[Principal, Depends(get_current_principal)],
    _scope: Annotated[Principal, Depends(RequireScopes("chat:completions"))],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ChatCompletionResponse:
    """Create a completion through the Phase 2 stub provider."""
    registry: ProviderRegistry = request.app.state.provider_registry
    guardrails: GuardrailsService | None = request.app.state.guardrails
    return await handle_chat_completion(
        payload,
        principal=principal,
        session=session,
        registry=registry,
        request_id=get_request_id() or "unknown",
        guardrails=guardrails,
    )
