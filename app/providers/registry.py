"""In-memory provider registry (Phase 4 grows this into the capability registry)."""

from collections.abc import Iterable

from app.providers.base import ProviderAdapter


class ProviderRegistry:
    """Name → adapter lookup. Server-side only; clients cannot register."""

    def __init__(self, adapters: Iterable[ProviderAdapter] = ()) -> None:
        self._adapters: dict[str, ProviderAdapter] = {}
        for adapter in adapters:
            self.register(adapter)

    def register(self, adapter: ProviderAdapter) -> None:
        self._adapters[adapter.name] = adapter

    def get(self, name: str) -> ProviderAdapter | None:
        return self._adapters.get(name)

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._adapters))
