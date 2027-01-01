"""Normalized provider interface (LLD.md §1.7).

Adapters hold no tenant state, take credentials only from server config,
and never see client-supplied URLs. Streaming is part of the Phase 5
design space but is not exposed in v1 (ADR-0008).
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class CapabilitySet:
    """Machine-readable capabilities the router matches against."""

    chat: bool = False
    tools: bool = False
    vision: bool = False
    structured_output: bool = False
    streaming: bool = False
    context_window: int | None = None


@dataclass(frozen=True)
class ProviderMessage:
    role: str
    content: str


@dataclass(frozen=True)
class ProviderRequest:
    """Normalized generation request handed to an adapter."""

    model: str
    messages: tuple[ProviderMessage, ...]
    temperature: float | None = None
    max_tokens: int | None = None
    response_format: str | None = None  # "text" | "json_object" (Phase 3)


@dataclass(frozen=True)
class ProviderResponse:
    """Normalized generation result (token counts may be estimates in Phase 2)."""

    content: str
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    finish_reason: str = "stop"

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class ProviderAdapter(ABC):
    """One logical provider (e.g. a single OpenAI-compatible endpoint).

    ``name``/``capabilities`` may be class attributes (stub) or instance
    attributes set in ``__init__`` (configured HTTP adapters, Phase 5).
    """

    name: str
    capabilities: CapabilitySet = CapabilitySet()

    @abstractmethod
    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        """Run one chat completion and return the normalized response."""
        raise NotImplementedError
