"""NeMo Guardrails 0.25 adapter (Phase 3, ADR-0004).

The gateway injects *its own* routed provider as NeMo's LLM
(``GatewayLLMModel``) so NeMo never owns generation, credentials, or
routing decisions in this gateway. In NeMo 0.25 an injected custom LLM
runs on the LLMRails engine (IORails requires a managed LLM and raises
``ValueError`` with ``require_iorails=True``), so the adapter selects
the engine explicitly instead of silently falling back; see the
ADR-0004 amendment recorded with Phase 3.

Only input/output rails are used (``check_async`` with an explicit
``rail_types``); tool rails are a later phase. Any NeMo-side failure is
surfaced as an ``error`` outcome for the service layer to fail closed
or open per ``GUARDRAILS_FAIL_CLOSED``.
"""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from app.core.logging import get_logger
from app.providers.base import ProviderAdapter, ProviderMessage, ProviderRequest

logger = get_logger(__name__)


class GatewayLLMModel:
    """Bridge from NeMo's LLMModel interface to a gateway ProviderAdapter.

    Duck-typed to match ``nemoguardrails`` 0.25 expectations
    (``generate_async``/``stream_async`` plus ``model_name`` /
    ``provider_name`` / ``provider_url`` attributes).
    """

    def __init__(self, adapter: ProviderAdapter, model: str) -> None:
        self._adapter = adapter
        self._model = model
        self.model_name = model
        self.provider_name = adapter.name
        self.provider_url = "internal://gateway-provider"

    async def generate_async(
        self, prompt: str, stop: list[str] | None = None, **kwargs: Any
    ) -> Any:
        """Run one judge/safety prompt through the gateway provider."""
        from nemoguardrails.types import LLMResponse

        response = await self._adapter.generate(
            ProviderRequest(
                model=self._model,
                messages=(ProviderMessage(role="user", content=prompt),),
            )
        )
        return LLMResponse(content=response.content)

    async def stream_async(
        self, prompt: str, stop: list[str] | None = None, **kwargs: Any
    ) -> AsyncIterator[Any]:
        """Yield the full response as a single chunk (streaming is Phase 5)."""
        from nemoguardrails.types import LLMResponseChunk

        response = await self.generate_async(prompt, stop=stop)
        yield LLMResponseChunk(delta_content=str(response.content))


class NemoGuardrailsAdapter:
    """Thin, containment-focused wrapper around NeMo ``Guardrails``."""

    def __init__(
        self,
        *,
        config_path: str,
        judge: ProviderAdapter,
        judge_model: str,
        timeout_seconds: float,
    ) -> None:
        from nemoguardrails import Guardrails, RailsConfig

        config = RailsConfig.from_path(config_path)
        llm = GatewayLLMModel(judge, judge_model)
        # An injected LLM cannot use IORails in 0.25 (verified against the
        # installed package); select LLMRails explicitly rather than
        # relying on the wrapper's warning-based fallback.
        self._rails: Any = Guardrails(config, llm=llm, use_iorails=False)
        self._timeout_seconds = timeout_seconds
        self.config_path = config_path

    async def check(
        self, messages: list[dict[str, str]], *, rail: str
    ) -> tuple[str, str | None, str | None]:
        """Run one NeMo rail; return (status, content, blocking_rail_name).

        ``status`` is ``passed``/``modified``/``blocked`` per NeMo's
        ``RailStatus``. Raises on any NeMo-side failure (the service
        layer decides fail-closed vs fail-open).
        """
        from nemoguardrails.rails.llm.options import RailType

        rail_type = RailType.INPUT if rail == "input" else RailType.OUTPUT
        result = await asyncio.wait_for(
            self._rails.check_async(messages, rail_types=[rail_type]),
            timeout=self._timeout_seconds,
        )
        status = str(result.status).rsplit(".", 1)[-1].lower()
        content = result.content
        return status, str(content) if content is not None else None, result.rail

    async def shutdown(self) -> None:
        """Release NeMo resources (async in 0.25; failures are logged)."""
        try:
            await self._rails.shutdown()
        except Exception:  # pragma: no cover - shutdown best-effort
            logger.warning("NeMo Guardrails shutdown failed", exc_info=True)
