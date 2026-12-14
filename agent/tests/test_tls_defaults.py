"""TLS verification defaults: the agent must never silently talk plaintext or skip checks."""

from __future__ import annotations

from serverpilot_agent.config import AgentConfig, load_config


def test_tls_verification_is_on_by_default():
    config = AgentConfig(api_url="https://pilot.example.com")
    assert config.verify_tls is True


def test_tls_verification_can_only_be_disabled_explicitly():
    config = AgentConfig(api_url="http://127.0.0.1:8000", verify_tls=False)
    assert config.verify_tls is False


def test_env_can_disable_verification_only_when_asked(monkeypatch, tmp_path):
    monkeypatch.setenv("SERVERPILOT_VERIFY_TLS", "false")
    monkeypatch.setenv("SERVERPILOT_API_URL", "http://127.0.0.1:8000")
    config = load_config(tmp_path / "absent.toml")
    assert config.verify_tls is False
    assert config.api_url == "http://127.0.0.1:8000"


def test_env_does_not_flip_verification_without_a_value(monkeypatch, tmp_path):
    monkeypatch.delenv("SERVERPILOT_VERIFY_TLS", raising=False)
    config = load_config(tmp_path / "absent.toml")
    assert config.verify_tls is True
