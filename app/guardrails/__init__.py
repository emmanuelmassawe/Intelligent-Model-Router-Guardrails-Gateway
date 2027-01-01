"""app.guardrails — input/output guardrail pipeline & NeMo adapter (Phase 3).

Deterministic validators run before NeMo and never depend on it
(LLD.md §1.5, ADR-0004). NeMo self-check rails use the gateway's own
routed provider as the safety model; NeMo never owns generation or
credentials here.
"""

from app.guardrails.nemo_adapter import GatewayLLMModel, NemoGuardrailsAdapter
from app.guardrails.schemas import GuardrailFinding, RailCheckResult
from app.guardrails.service import (
    GuardrailsService,
    InputGuardrailOutcome,
    OutputGuardrailOutcome,
)
from app.guardrails.validators import validate_input_text, validate_output_text

__all__ = [
    "GatewayLLMModel",
    "GuardrailFinding",
    "GuardrailsService",
    "InputGuardrailOutcome",
    "NemoGuardrailsAdapter",
    "OutputGuardrailOutcome",
    "RailCheckResult",
    "validate_input_text",
    "validate_output_text",
]
