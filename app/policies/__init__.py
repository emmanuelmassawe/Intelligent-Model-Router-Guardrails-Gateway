"""app.policies — tenant policy schema & evaluation engine (Phase 2, LLD.md §1.4).

All policy checks run before any model call and never depend on NeMo or an
LLM. An empty ``allowed_providers`` allows nothing (fail closed); an empty
``allowed_models`` allows any model from an allowed provider (LLD.md §1.4).
"""
