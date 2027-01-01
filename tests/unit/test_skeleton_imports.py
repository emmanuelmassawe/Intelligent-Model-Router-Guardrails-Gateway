"""Every application module imports cleanly without side effects (no DB/network)."""

import importlib

import pytest

MODULES = [
    "app.main",
    "app.core.config",
    "app.core.context",
    "app.core.exceptions",
    "app.core.logging",
    "app.core.security",
    "app.core.tokens",
    "app.database.base",
    "app.database.models",
    "app.database.repositories",
    "app.database.session",
    "app.tenants.service",
    "app.auth.service",
    "app.auth.dependencies",
    "app.policies.schemas",
    "app.policies.engine",
    "app.policies.service",
    "app.providers.base",
    "app.providers.stub",
    "app.providers.registry",
    "app.api.errors",
    "app.api.middleware",
    "app.api.v1.health",
    "app.api.v1.schemas",
    "app.api.v1.chat",
    "app.api.v1.models",
    "app.api.v1.router",
    "app.auth",
    "app.tenants",
    "app.policies",
    "app.guardrails",
    "app.routing",
    "app.providers",
    "app.reliability",
    "app.usage",
    "app.rate_limiting",
    "app.observability",
]


@pytest.mark.parametrize("module_name", MODULES)
def test_module_imports(module_name: str) -> None:
    importlib.import_module(module_name)
