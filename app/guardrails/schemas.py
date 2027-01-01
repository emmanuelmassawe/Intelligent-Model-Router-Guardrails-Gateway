"""Guardrail decision types (Phase 3, LLD.md §1.5).

Outcomes are deliberately small and audit-friendly: a status, finding
codes, the NeMo rail name when one fired, and a SHA-256 digest of the
checked text. Raw message content never appears in a decision, so
decisions are safe to persist in ``audit_events`` (SECURITY.md T07).
"""

from dataclasses import dataclass, field
from typing import Literal

RailName = Literal["input", "output"]
RailStatusValue = Literal["passed", "modified", "blocked", "error"]
FindingAction = Literal["blocked", "redacted", "warned"]


@dataclass(frozen=True)
class GuardrailFinding:
    """One deterministic or NeMo finding. ``code`` is stable and public-safe."""

    code: str
    layer: Literal["deterministic", "nemo"]
    action: FindingAction


@dataclass(frozen=True)
class RailCheckResult:
    """Result of checking one rail (input or output) for one request."""

    rail: RailName
    status: RailStatusValue
    findings: tuple[GuardrailFinding, ...] = ()
    nemo_rail: str | None = None
    nemo_error: str | None = None  # exception class name only, never message text
    content_sha256: str = ""
    content_chars: int = 0
    metadata: dict[str, str] = field(default_factory=dict)

    @property
    def blocked(self) -> bool:
        return self.status == "blocked" or (
            self.status == "error" and self.metadata.get("fail_closed") == "true"
        )

    def audit_metadata(self) -> dict[str, object]:
        """Redacted, digest-only metadata safe for audit_events."""
        return {
            "rail": self.rail,
            "status": self.status,
            "findings": [finding.code for finding in self.findings],
            "layers": [finding.layer for finding in self.findings],
            "nemo_rail": self.nemo_rail,
            "nemo_error": self.nemo_error,
            "content_sha256": self.content_sha256,
            "content_chars": self.content_chars,
            "fail_closed": self.metadata.get("fail_closed", "false") == "true",
        }
