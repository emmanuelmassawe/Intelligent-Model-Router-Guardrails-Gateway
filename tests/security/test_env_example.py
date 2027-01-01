"""Guardrail: .env.example must only ever contain dummy local values."""

import re
from pathlib import Path


def test_env_example_contains_only_dummy_values() -> None:
    text = Path(".env.example").read_text(encoding="utf-8")

    # The local-dev dummy marker must be present (proves values are placeholders).
    assert "devonly_local_change_me" in text
    # No real-looking provider keys, passwords, or private keys.
    assert re.search(r"sk-[A-Za-z0-9]{16,}", text) is None
    assert "-----BEGIN" not in text
    assert "AKIA" not in text
