"""Settings: safe defaults, environment overrides, secret-free failures."""

import pytest
from app.core.config import Settings

ENV_KEYS = [
    "APP_NAME",
    "APP_VERSION",
    "APP_ENV",
    "LOG_LEVEL",
    "HOST",
    "PORT",
    "DATABASE_URL",
    "REDIS_URL",
    "GWG_API_KEY_PEPPER",
]


def clean_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    return Settings()


def test_defaults_are_safe_and_local(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = clean_settings(monkeypatch)
    assert settings.environment == "local"
    assert settings.port == 8000
    assert settings.database_url is None
    assert settings.redis_url is None
    assert settings.api_key_pepper is None


def test_environment_variables_override_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("APP_ENV", "ci")
    monkeypatch.setenv("PORT", "9000")
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+psycopg://gwg:example@localhost:5432/gwg"
    )

    settings = Settings()

    assert settings.environment == "ci"
    assert settings.port == 9000
    assert settings.database_url is not None
    assert settings.database_url.endswith("/gwg")


def test_require_database_url_fails_fast_without_leaking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = clean_settings(monkeypatch)
    with pytest.raises(RuntimeError, match="DATABASE_URL is not configured"):
        settings.require_database_url()


def test_require_database_url_returns_configured_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = clean_settings(monkeypatch)
    monkeypatch.setattr(settings, "database_url", "postgresql+psycopg://u:p@h/db")
    assert settings.require_database_url().endswith("@h/db")


def test_pepper_env_override_and_requirement(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = clean_settings(monkeypatch)
    with pytest.raises(RuntimeError, match="GWG_API_KEY_PEPPER is not configured"):
        settings.require_api_key_pepper()

    monkeypatch.setenv("GWG_API_KEY_PEPPER", "test-pepper-value")
    assert Settings().require_api_key_pepper() == "test-pepper-value"
