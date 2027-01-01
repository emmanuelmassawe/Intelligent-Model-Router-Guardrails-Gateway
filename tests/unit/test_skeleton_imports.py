"""Every skeleton module imports cleanly without side effects (no DB/network)."""

import importlib

import pytest

MODULES = [
    "app.main",
    "app.core.config",
    "app.core.exceptions",
    "app.core.logging",
    "app.database.base",
    "app.database.session",
    "app.api.v1.health",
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
def test_skeleton_module_imports(module_name: str) -> None:
    importlib.import_module(module_name)
