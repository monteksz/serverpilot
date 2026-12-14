"""SECRET_KEY validation (Phase 1 finding: the validator used to be a no-op)."""

from __future__ import annotations

import secrets

import pytest
from pydantic import ValidationError

from serverpilot.core.config import (
    DEV_SECRET_KEY,
    MIN_SECRET_DISTINCT_CHARS,
    MIN_SECRET_LENGTH,
    Settings,
    ensure_runtime_secrets,
    validate_production_secret,
)

# Generated once per run so the file never contains a token that looks like a real
# credential (and so the value is guaranteed to pass the strength check).
SIGNING = secrets.token_urlsafe(48)
FERNET = "x" * 44
PRODUCTION = "production"
DEVELOPMENT = "development"
TEST_ENV = "test"


def build(environment: str = DEVELOPMENT, **overrides) -> Settings:
    """Construct Settings without reading the ambient .env file."""
    values = {"environment": environment, "encryption_key": FERNET}
    values.update(overrides)
    return Settings(_env_file=None, **values)


def production(**overrides) -> Settings:
    return build(PRODUCTION, **overrides)


def test_production_accepts_a_strong_secret():
    settings = production()
    assert len(settings.secret_key) >= MIN_SECRET_LENGTH
    assert settings.is_production is True


def test_production_rejects_the_shipped_default():
    with pytest.raises(ValidationError) as excinfo:
        production(secret_key=DEV_SECRET_KEY)
    message = str(excinfo.value)
    assert "placeholder" in message or "default" in message


@pytest.mark.parametrize(
    "placeholder",
    [
        "change-me-to-a-random-48-byte-string-please-really",
        "your-secret-here-but-long-enough-to-pass-length",
        "supersecret-supersecret-supersecret-supersecret",
        "EXAMPLE-EXAMPLE-EXAMPLE-EXAMPLE-EXAMPLE-1",
        "placeholder-placeholder-placeholder-placeholder",
    ],
)
def test_production_rejects_other_placeholders(placeholder):
    with pytest.raises(ValidationError):
        production(secret_key=placeholder)


def test_production_rejects_a_short_secret():
    short = "Ab3" * 5  # 15 characters
    with pytest.raises(ValidationError) as excinfo:
        production(secret_key=short)
    assert str(MIN_SECRET_LENGTH) in str(excinfo.value)


def test_production_rejects_a_repetitive_secret():
    repetitive = "ab" * (MIN_SECRET_LENGTH // 2)
    assert len(set(repetitive)) < MIN_SECRET_DISTINCT_CHARS
    with pytest.raises(ValidationError):
        production(secret_key=repetitive)


@pytest.mark.parametrize("environment", [DEVELOPMENT, TEST_ENV, PRODUCTION])
def test_empty_secret_is_rejected_in_every_environment(environment):
    with pytest.raises(ValidationError) as excinfo:
        build(environment, secret_key="   ")
    assert "must not be empty" in str(excinfo.value)


def test_development_and_test_stay_frictionless():
    dev = build(DEVELOPMENT, secret_key=DEV_SECRET_KEY)
    assert dev.secret_key == DEV_SECRET_KEY
    test = build(TEST_ENV, secret_key="test-secret-key-please-change-0123456789abcdef")
    assert test.secret_key.startswith("test-secret-key")


def test_our_own_message_never_contains_the_secret():
    """Our error text must not echo the value.

    pydantic's ValidationError repr does include `input_value=...`; that is precisely
    why startup goes through `get_settings()`, which redacts it (tested below).
    """
    value = "change-me-" + secrets.token_urlsafe(24)
    with pytest.raises(ValidationError) as excinfo:
        production(secret_key=value)
    assert value not in excinfo.value.errors()[0]["msg"]


def test_get_settings_redacts_the_secret_from_the_startup_error(monkeypatch):
    from serverpilot.core import config as config_module

    value = "change-me-" + secrets.token_urlsafe(24)
    monkeypatch.setenv("SERVERPILOT_ENVIRONMENT", "production")
    monkeypatch.setenv("SERVERPILOT_SECRET_KEY", value)
    monkeypatch.setenv("SERVERPILOT_ENCRYPTION_KEY", FERNET)
    config_module.get_settings.cache_clear()
    try:
        with pytest.raises(config_module.ConfigurationError) as excinfo:
            config_module.get_settings()
        rendered = str(excinfo.value) + repr(excinfo.value)
        assert value not in rendered
        assert "SERVERPILOT_SECRET_KEY" in rendered
        assert excinfo.value.__cause__ is None  # no chained traceback carrying the value
    finally:
        config_module.get_settings.cache_clear()


def test_validate_production_secret_is_reusable_outside_settings():
    assert validate_production_secret(SIGNING) == SIGNING
    with pytest.raises(ValueError):
        validate_production_secret("short")


def test_ensure_runtime_secrets_requires_encryption_key_in_production():
    settings = production(encryption_key=None)
    with pytest.raises(RuntimeError) as excinfo:
        ensure_runtime_secrets(settings)
    assert "SERVERPILOT_ENCRYPTION_KEY" in str(excinfo.value)


def test_ensure_runtime_secrets_passes_for_a_valid_production_config(caplog):
    settings = production()
    ensure_runtime_secrets(settings)  # must not raise
    assert SIGNING not in caplog.text  # the secret is never logged


def test_ensure_runtime_secrets_rejects_a_weak_production_secret_at_startup():
    settings = production()
    object.__setattr__(settings, "secret_key", "change-me-please-this-is-not-a-secret-value")
    with pytest.raises(ValueError):
        ensure_runtime_secrets(settings)


# ---------------------------------------------------------------- CORS origins parsing
# Found while validating the compose stack: the documented comma-separated form crashed
# startup because pydantic-settings insists on JSON for list fields.

@pytest.mark.parametrize(
    "raw,expected",
    [
        ("http://localhost:3000", ["http://localhost:3000"]),
        ("http://localhost:3000,https://pilot.example.com",
         ["http://localhost:3000", "https://pilot.example.com"]),
        (" http://a.test , https://b.test , ", ["http://a.test", "https://b.test"]),
        ('["http://json.test"]', ["http://json.test"]),
        ("", []),
    ],
)
def test_cors_origins_accept_comma_and_json_forms(raw, expected):
    settings = build(DEVELOPMENT, cors_origins=raw)
    assert settings.cors_origins == expected


def test_cors_origins_accepts_a_real_list():
    settings = build(DEVELOPMENT, cors_origins=["http://one.test", "http://two.test"])
    assert settings.cors_origins == ["http://one.test", "http://two.test"]


def test_broken_json_cors_value_has_a_clear_error():
    with pytest.raises(ValidationError) as excinfo:
        build(DEVELOPMENT, cors_origins='["http://broken.test"')
    assert "comma-separated" in str(excinfo.value)


def test_cors_origins_from_the_environment_accepts_commas(monkeypatch):
    monkeypatch.setenv("SERVERPILOT_CORS_ORIGINS", "http://a.test,https://b.test")
    settings = Settings(_env_file=None)
    assert settings.cors_origins == ["http://a.test", "https://b.test"]


def test_cors_origins_from_the_environment_accepts_json(monkeypatch):
    monkeypatch.setenv("SERVERPILOT_CORS_ORIGINS", '["http://c.test","http://d.test"]')
    settings = Settings(_env_file=None)
    assert settings.cors_origins == ["http://c.test", "http://d.test"]


def test_boolean_and_int_environment_values_still_parse(monkeypatch):
    monkeypatch.setenv("SERVERPILOT_ALLOW_REGISTRATION", "false")
    monkeypatch.setenv("SERVERPILOT_AGENT_LONG_POLL_SECONDS", "7")
    settings = Settings(_env_file=None)
    assert settings.allow_registration is False
    assert settings.agent_long_poll_seconds == 7
