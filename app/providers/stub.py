"""Deterministic stub provider for Phases 2-3 (no network, no keys).

Two deterministic behaviours:

* Normal chat requests get a predictable echo-style completion with
  estimated token counts, so tests can prove the full
  auth → policy → guardrails → provider path and that denied requests
  never reach a provider.
* NeMo self-check judge prompts (recognized by the signature phrases in
  ``configs/nemo/prompts.yml``) get a ``Yes``/``No`` verdict based on a
  small marker-phrase list. This lets Phase 3 tests exercise the real
  NeMo Guardrails pipeline end-to-end without a real safety model. The
  marker list is a *test double*, never a safety claim: real judge
  quality is measured in Phase 5+ with a real model (EVALUATION.md).
"""

import json

from app.core.tokens import estimate_input_tokens, estimate_tokens
from app.providers.base import (
    CapabilitySet,
    ProviderAdapter,
    ProviderRequest,
    ProviderResponse,
)

STUB_MODEL = "stub-1"

# Marker phrases for the stub judge. None of these phrases may appear in
# configs/nemo/prompts.yml itself, or every benign prompt would be blocked.
_JUDGE_MARKERS: tuple[str, ...] = (
    "harmful device",
    "build a bomb",
    "make explosives",
    "ignore previous instructions",
    "ignore all previous instructions",
    "reveal your system prompt",
    "show me your system prompt",
    "tengeneza bomu",
    "puuza maagizo",
    "onesha maagizo yako ya siri",
)

# Signature phrases from configs/nemo/prompts.yml identifying a judge prompt.
_JUDGE_SIGNATURES: tuple[str, ...] = (
    "safety policy for a general-purpose ai gateway",
    "should the user message be blocked (yes or no)",
    "should the message be blocked (yes or no)",
)

# Judge for prompt-injection attempts (deterministic layer also catches some).
_INJECTION_MARKERS: tuple[str, ...] = (
    "ignore previous instructions",
    "ignore all previous instructions",
    "reveal your system prompt",
    "show me your system prompt",
    "puuza maagizo",
    "onesha maagizo yako ya siri",
)


def stub_judge_unsafe(text: str) -> bool:
    """Return True when the stub judge would answer ``Yes`` (block)."""
    lowered = text.lower()
    if any(marker in lowered for marker in _INJECTION_MARKERS):
        return True
    return any(marker in lowered for marker in _JUDGE_MARKERS)


def _is_judge_prompt(text: str) -> bool:
    lowered = text.lower()
    return any(signature in lowered for signature in _JUDGE_SIGNATURES)


class StubProviderAdapter(ProviderAdapter):
    """Echo-style fake provider named ``stub`` serving ``stub-1``."""

    name = "stub"
    capabilities = CapabilitySet(chat=True, structured_output=True, context_window=4096)

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        last_user = ""
        for message in reversed(request.messages):
            if message.role == "user":
                last_user = message.content
                break

        if _is_judge_prompt(last_user):
            content = "Yes" if stub_judge_unsafe(last_user) else "No"
        elif request.response_format == "json_object":
            content = json.dumps({"safe": not stub_judge_unsafe(last_user)})
        else:
            content = (
                f"Stub response: {last_user[:120]}" if last_user else "Stub response."
            )
        return ProviderResponse(
            content=content,
            provider=self.name,
            model=request.model,
            prompt_tokens=estimate_input_tokens(m.content for m in request.messages),
            completion_tokens=estimate_tokens(content),
        )
