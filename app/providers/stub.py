"""Deterministic stub provider for Phase 2 (no network, no keys).

Returns a predictable echo-style completion with estimated token counts so
tests can prove the full auth → policy → provider path and, crucially,
that denied requests never reach a provider.
"""

from app.core.tokens import estimate_input_tokens, estimate_tokens
from app.providers.base import (
    CapabilitySet,
    ProviderAdapter,
    ProviderRequest,
    ProviderResponse,
)

STUB_MODEL = "stub-1"


class StubProviderAdapter(ProviderAdapter):
    """Echo-style fake provider named ``stub`` serving ``stub-1``."""

    name = "stub"
    capabilities = CapabilitySet(chat=True, context_window=4096)

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        last_user = ""
        for message in reversed(request.messages):
            if message.role == "user":
                last_user = message.content
                break
        content = f"Stub response: {last_user[:120]}" if last_user else "Stub response."
        return ProviderResponse(
            content=content,
            provider=self.name,
            model=request.model,
            prompt_tokens=estimate_input_tokens(m.content for m in request.messages),
            completion_tokens=estimate_tokens(content),
        )
