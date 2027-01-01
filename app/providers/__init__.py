"""app.providers — provider registry & capability adapters.

Phase 2 provides the normalized interface (base), a deterministic stub
adapter, and a tiny registry so the gateway core can be exercised end to
end without real provider keys. Real OpenAI/Gemini/Anthropic/custom
adapters land in Phase 5 behind this same interface (LLD.md §1.7, ADR-0006).
"""
