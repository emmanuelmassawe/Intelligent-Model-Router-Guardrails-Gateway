"""API-key generation/hashing (LLD.md §1.1): peppered HMAC, no plaintext."""

import pytest
from app.core.security import generate_api_key, hash_api_key, key_prefix, verify_api_key

PEPPER = "unit-test-pepper"


def test_generate_api_key_format_and_prefix() -> None:
    raw, prefix = generate_api_key()
    assert raw.startswith("gwg_")
    assert prefix == raw[:12]
    assert prefix == key_prefix(raw)
    assert len(raw) > 32


def test_generated_keys_are_unique() -> None:
    keys = {generate_api_key()[0] for _ in range(50)}
    assert len(keys) == 50


def test_hash_verify_roundtrip_and_wrong_key_rejected() -> None:
    raw, _ = generate_api_key()
    stored = hash_api_key(raw, PEPPER)
    assert stored != raw
    assert verify_api_key(raw, stored, PEPPER)
    assert not verify_api_key(raw + "x", stored, PEPPER)
    assert not verify_api_key("gwg_totally-different-key", stored, PEPPER)


def test_hash_depends_on_pepper() -> None:
    raw, _ = generate_api_key()
    assert hash_api_key(raw, PEPPER) != hash_api_key(raw, "other-pepper")


def test_hash_requires_pepper() -> None:
    raw, _ = generate_api_key()
    with pytest.raises(ValueError, match="pepper is not configured"):
        hash_api_key(raw, "")
