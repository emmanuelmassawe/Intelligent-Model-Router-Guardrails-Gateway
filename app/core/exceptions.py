"""Domain exception base (expanded in Phase 2 per LLD.md §4).

Phase 1 skeleton only: a single structured base so foundation code never
raises unstructured errors that would leak internals to clients.
"""

from typing import ClassVar


class GatewayError(Exception):
    """Base for all gateway-domain errors mapped to the public error model."""

    code: ClassVar[str] = "internal_error"
    default_message: ClassVar[str] = "Internal gateway error."

    def __init__(self, message: str | None = None) -> None:
        self.message = message or self.default_message
        super().__init__(self.message)
