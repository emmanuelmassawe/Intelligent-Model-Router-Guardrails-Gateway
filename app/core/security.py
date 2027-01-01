"""API-key generation, peppered hashing, constant-time verification.

Implements the scheme in LLD.md §1.1: the plaintext key is shown once to
the client; the database stores only a non-secret lookup prefix and an
HMAC-SHA256 hash keyed with a server-side pepper from the environment.
"""

import hashlib
import hmac
import secrets

KEY_PREFIX = "gwg_"
KEY_PREFIX_LENGTH = 12


def key_prefix(raw_key: str) -> str:
    """Return the non-secret lookup prefix stored next to the hash."""
    return raw_key[:KEY_PREFIX_LENGTH]


def generate_api_key() -> tuple[str, str]:
    """Generate a new API key; return ``(plaintext, prefix)``.

    The plaintext must be shown to the tenant exactly once and never stored.
    """
    raw = KEY_PREFIX + secrets.token_urlsafe(32)
    return raw, key_prefix(raw)


def hash_api_key(raw_key: str, pepper: str) -> str:
    """Hash an API key with HMAC-SHA256 using the server-side pepper."""
    if not pepper:
        raise ValueError("API key pepper is not configured")
    return hmac.new(
        pepper.encode("utf-8"), raw_key.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def verify_api_key(raw_key: str, expected_hash: str, pepper: str) -> bool:
    """Constant-time verification of a presented key against its hash."""
    candidate = hash_api_key(raw_key, pepper)
    return hmac.compare_digest(candidate, expected_hash)
