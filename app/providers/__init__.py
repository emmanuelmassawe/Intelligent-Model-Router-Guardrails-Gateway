"""app.providers — provider registry & capability adapters.

The normalized interface (base), deterministic stub adapter, and tiny
registry came from Phase 2; Phase 5 adds OpenAI/Gemini/Anthropic/custom
OpenAI-compatible HTTP adapters (``openai_compatible``) behind the same
interface (LLD.md §1.7, ADR-0006). Credentials and base URLs come from
server configuration only; transports are injectable for contract tests.
"""
