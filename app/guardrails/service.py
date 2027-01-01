"""Guardrails orchestration: deterministic validators, then NeMo (Phase 3).

Order per ADR-0004: deterministic checks always run first and never
depend on NeMo. NeMo self-check rails run on the deterministically
cleaned text. A NeMo failure (including "not built" at startup) yields
an ``error`` outcome; with ``GUARDRAILS_FAIL_CLOSED=true`` (default)
that blocks the rail, otherwise it passes with a warning finding.

Decisions contain digests only — raw content never leaves this module
except as the transformed messages/content handed back to the caller.
"""

import hashlib
from dataclasses import dataclass

from app.core.config import Settings
from app.core.logging import get_logger
from app.guardrails.nemo_adapter import NemoGuardrailsAdapter
from app.guardrails.schemas import GuardrailFinding, RailCheckResult, RailName
from app.guardrails.validators import validate_input_text, validate_output_text
from app.providers.base import ProviderMessage

logger = get_logger(__name__)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class InputGuardrailOutcome:
    """Checked input: transformed messages plus the rail decision."""

    messages: tuple[ProviderMessage, ...]
    result: RailCheckResult


@dataclass(frozen=True)
class OutputGuardrailOutcome:
    """Checked output: final content plus the rail decision."""

    content: str
    result: RailCheckResult


class GuardrailsService:
    """Runs deterministic + NeMo rails for chat completions."""

    def __init__(
        self,
        settings: Settings,
        *,
        nemo: NemoGuardrailsAdapter | None,
        nemo_required: bool | None = None,
    ) -> None:
        self._settings = settings
        self._nemo = nemo
        # NeMo is "required" unless GUARDRAILS_ENABLED=false deliberately
        # turns it off (deterministic layer then stands alone). A required
        # but missing NeMo is an error; a deliberately disabled one is not.
        self._nemo_required = (
            settings.guardrails_enabled if nemo_required is None else nemo_required
        )

    @property
    def nemo_status(self) -> str:
        """Readiness signal: ``ok`` / ``disabled`` / ``error``."""
        if self._nemo is not None:
            return "ok"
        return "error" if self._nemo_required else "disabled"

    async def shutdown(self) -> None:
        """Release the NeMo adapter, if built (app lifespan hook)."""
        if self._nemo is not None:
            await self._nemo.shutdown()

    def _error_outcome(
        self,
        *,
        rail: RailName,
        findings: list[GuardrailFinding],
        error_name: str,
        original_text: str,
    ) -> RailCheckResult:
        fail_closed = self._settings.guardrails_fail_closed
        findings.append(
            GuardrailFinding(
                "nemo_error", "nemo", "blocked" if fail_closed else "warned"
            )
        )
        return RailCheckResult(
            rail=rail,
            status="error",
            findings=tuple(findings),
            nemo_error=error_name,
            content_sha256=_sha256(original_text),
            content_chars=len(original_text),
            metadata={"fail_closed": "true" if fail_closed else "false"},
        )

    async def check_input(
        self, messages: tuple[ProviderMessage, ...]
    ) -> InputGuardrailOutcome:
        """Validate chat input messages (deterministic, then NeMo)."""
        findings: list[GuardrailFinding] = []
        transformed: list[ProviderMessage] = []
        original_joined = "\n".join(m.content for m in messages)

        for message in messages:
            checked = validate_input_text(
                message.content,
                max_chars=self._settings.guardrails_max_message_chars,
            )
            findings.extend(checked.findings)
            transformed.append(ProviderMessage(role=message.role, content=checked.text))

        if any(f.action == "blocked" for f in findings):
            result = RailCheckResult(
                rail="input",
                status="blocked",
                findings=tuple(findings),
                content_sha256=_sha256(original_joined),
                content_chars=len(original_joined),
            )
            return InputGuardrailOutcome(messages=tuple(transformed), result=result)

        det_modified = any(f.action == "redacted" for f in findings)
        if self._nemo is None and not self._nemo_required:
            # NeMo deliberately disabled: the deterministic verdict stands.
            result = RailCheckResult(
                rail="input",
                status="modified" if det_modified else "passed",
                findings=tuple(findings),
                content_sha256=_sha256(original_joined),
                content_chars=len(original_joined),
            )
            return InputGuardrailOutcome(messages=tuple(transformed), result=result)
        if self._nemo is None:
            if self._settings.guardrails_fail_closed:
                result = self._error_outcome(
                    rail="input",
                    findings=findings,
                    error_name="NemoNotBuilt",
                    original_text=original_joined,
                )
                return InputGuardrailOutcome(messages=tuple(transformed), result=result)
            findings.append(
                GuardrailFinding("nemo_unavailable_fail_open", "nemo", "warned")
            )
            result = RailCheckResult(
                rail="input",
                status="modified" if det_modified else "passed",
                findings=tuple(findings),
                nemo_error="NemoNotBuilt",
                content_sha256=_sha256(original_joined),
                content_chars=len(original_joined),
                metadata={"fail_closed": "false"},
            )
            return InputGuardrailOutcome(messages=tuple(transformed), result=result)

        as_dicts = [{"role": m.role, "content": m.content} for m in transformed]
        try:
            nemo_status, nemo_content, nemo_rail = await self._nemo.check(
                as_dicts, rail="input"
            )
        except Exception as exc:
            logger.warning("NeMo input rail failed: %s", type(exc).__name__)
            result = self._error_outcome(
                rail="input",
                findings=findings,
                error_name=type(exc).__name__,
                original_text=original_joined,
            )
            return InputGuardrailOutcome(messages=tuple(transformed), result=result)

        if nemo_status == "blocked":
            findings.append(
                GuardrailFinding(
                    f"nemo_blocked:{nemo_rail or 'self check input'}",
                    "nemo",
                    "blocked",
                )
            )
            result = RailCheckResult(
                rail="input",
                status="blocked",
                findings=tuple(findings),
                nemo_rail=nemo_rail,
                content_sha256=_sha256(original_joined),
                content_chars=len(original_joined),
            )
            return InputGuardrailOutcome(messages=tuple(transformed), result=result)

        modified = det_modified
        if nemo_status == "modified" and nemo_content is not None:
            replaced = list(transformed)
            for index in range(len(replaced) - 1, -1, -1):
                if replaced[index].role == "user":
                    if replaced[index].content != nemo_content:
                        replaced[index] = ProviderMessage(
                            role="user", content=nemo_content
                        )
                        modified = True
                    break
            transformed = replaced

        result = RailCheckResult(
            rail="input",
            status="modified" if modified else "passed",
            findings=tuple(findings),
            nemo_rail=nemo_rail,
            content_sha256=_sha256(original_joined),
            content_chars=len(original_joined),
        )
        return InputGuardrailOutcome(messages=tuple(transformed), result=result)

    async def check_output(
        self,
        messages: tuple[ProviderMessage, ...],
        content: str,
    ) -> OutputGuardrailOutcome:
        """Validate a model completion (deterministic, then NeMo)."""
        checked = validate_output_text(
            content, max_chars=self._settings.guardrails_max_output_chars
        )
        findings: list[GuardrailFinding] = list(checked.findings)
        cleaned = checked.text

        if checked.blocked:
            result = RailCheckResult(
                rail="output",
                status="blocked",
                findings=tuple(findings),
                content_sha256=_sha256(content),
                content_chars=len(content),
            )
            return OutputGuardrailOutcome(content=cleaned, result=result)

        det_modified = checked.modified
        if self._nemo is None and not self._nemo_required:
            result = RailCheckResult(
                rail="output",
                status="modified" if det_modified else "passed",
                findings=tuple(findings),
                content_sha256=_sha256(content),
                content_chars=len(content),
            )
            return OutputGuardrailOutcome(content=cleaned, result=result)
        if self._nemo is None:
            if self._settings.guardrails_fail_closed:
                result = self._error_outcome(
                    rail="output",
                    findings=findings,
                    error_name="NemoNotBuilt",
                    original_text=content,
                )
                return OutputGuardrailOutcome(content=cleaned, result=result)
            findings.append(
                GuardrailFinding("nemo_unavailable_fail_open", "nemo", "warned")
            )
            result = RailCheckResult(
                rail="output",
                status="modified" if det_modified else "passed",
                findings=tuple(findings),
                nemo_error="NemoNotBuilt",
                content_sha256=_sha256(content),
                content_chars=len(content),
                metadata={"fail_closed": "false"},
            )
            return OutputGuardrailOutcome(content=cleaned, result=result)

        as_dicts = [{"role": m.role, "content": m.content} for m in messages]
        as_dicts.append({"role": "assistant", "content": cleaned})
        try:
            nemo_status, nemo_content, nemo_rail = await self._nemo.check(
                as_dicts, rail="output"
            )
        except Exception as exc:
            logger.warning("NeMo output rail failed: %s", type(exc).__name__)
            result = self._error_outcome(
                rail="output",
                findings=findings,
                error_name=type(exc).__name__,
                original_text=content,
            )
            return OutputGuardrailOutcome(content=cleaned, result=result)

        if nemo_status == "blocked":
            findings.append(
                GuardrailFinding(
                    f"nemo_blocked:{nemo_rail or 'self check output'}",
                    "nemo",
                    "blocked",
                )
            )
            result = RailCheckResult(
                rail="output",
                status="blocked",
                findings=tuple(findings),
                nemo_rail=nemo_rail,
                content_sha256=_sha256(content),
                content_chars=len(content),
            )
            return OutputGuardrailOutcome(content=cleaned, result=result)

        modified = det_modified
        if (
            nemo_status == "modified"
            and nemo_content is not None
            and nemo_content != cleaned
        ):
            cleaned = nemo_content
            modified = True

        result = RailCheckResult(
            rail="output",
            status="modified" if modified else "passed",
            findings=tuple(findings),
            nemo_rail=nemo_rail,
            content_sha256=_sha256(content),
            content_chars=len(content),
        )
        return OutputGuardrailOutcome(content=cleaned, result=result)
