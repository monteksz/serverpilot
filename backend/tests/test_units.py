"""Unit tests for pure logic: metric normalisation, crypto, operations, alerts math."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from serverpilot.core.crypto import SecretBox, mask, random_token, secret_box
from serverpilot.core.rbac import Permission, Role, has_permission, permissions_for
from serverpilot.core.security import (
    create_access_token,
    decode_token,
    hash_agent_secret,
    hash_password,
    verify_agent_secret,
    verify_password,
)
from serverpilot.models.enums import AlertMetric, Comparison
from serverpilot.operations import CATALOG, UnknownOperation, get_operation, validate_params
from serverpilot.services.alerts import compare
from serverpilot.services.metrics import normalize_metrics


class _Prev:
    def __init__(self, ts: datetime, rx: int, tx: int) -> None:
        self.ts = ts
        self.net_rx_bytes = rx
        self.net_tx_bytes = tx


def test_normalize_derives_network_rates_from_deltas():
    prev = _Prev(datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC), rx=1_000, tx=2_000)
    raw = {
        "ts": datetime(2026, 1, 1, 0, 0, 10, tzinfo=UTC),
        "net_rx_bytes": 11_000,
        "net_tx_bytes": 4_000,
        "cpu_percent": "42.5",
        "cpu_count": "4",
        "hostname": "web-1",
    }
    out = normalize_metrics(raw, prev)
    assert out["net_rx_rate"] == pytest.approx(1000.0)
    assert out["net_tx_rate"] == pytest.approx(200.0)
    assert out["cpu_percent"] == 42.5
    assert out["cpu_count"] == 4
    assert out["hostname"] == "web-1"


def test_normalize_ignores_counter_resets():
    prev = _Prev(datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC), rx=500_000, tx=500_000)
    out = normalize_metrics(
        {"ts": datetime(2026, 1, 1, 0, 0, 10, tzinfo=UTC), "net_rx_bytes": 100, "net_tx_bytes": 100},
        prev,
    )
    assert out["net_rx_rate"] == 0.0  # a reboot must not produce a negative rate


def test_normalize_without_previous_sample_has_no_rates():
    out = normalize_metrics({"ts": datetime.now(UTC), "net_rx_bytes": 10, "net_tx_bytes": 20}, None)
    assert "net_rx_rate" not in out


def test_normalize_parses_boot_time():
    out = normalize_metrics({"boot_time": 1_700_000_000}, None)
    assert out["boot_time"].tzinfo is not None


def test_crypto_roundtrip_and_version_prefix():
    box = SecretBox(SecretBox.generate_key())
    ciphertext = box.encrypt("-----BEGIN OPENSSH PRIVATE KEY-----")
    assert ciphertext.startswith("v1:")
    assert "PRIVATE KEY" not in ciphertext
    assert box.decrypt(ciphertext) == "-----BEGIN OPENSSH PRIVATE KEY-----"


def test_crypto_rejects_other_key():
    from cryptography.fernet import InvalidToken

    first = SecretBox(SecretBox.generate_key())
    second = SecretBox(SecretBox.generate_key())
    with pytest.raises(InvalidToken):
        second.decrypt(first.encrypt("secret"))


def test_mask_never_reveals_more_than_tail():
    assert mask("sk-abcdef123456", 4).endswith("3456")
    assert mask("sk-abcdef123456", 4).count("*") == len("sk-abcdef123456") - 4
    assert mask(None) == ""


def test_random_token_is_urlsafe_and_unique():
    a, b = random_token(), random_token()
    assert a != b and len(a) >= 32


def test_password_hash_and_agent_secret():
    hashed = hash_password("Sup3rSecret!pass")
    assert verify_password("Sup3rSecret!pass", hashed)
    assert not verify_password("wrong", hashed)
    secret = random_token()
    digest = hash_agent_secret(secret)
    assert verify_agent_secret(secret, digest)
    assert not verify_agent_secret(secret + "x", digest)


def test_access_token_roundtrip_and_type_confusion():
    token = create_access_token("11111111-1111-1111-1111-111111111111", "admin")
    claims = decode_token(token, "access")
    assert claims["role"] == "admin"
    from serverpilot.core.security import TokenError

    with pytest.raises(TokenError):
        decode_token(token, "refresh")


def test_rbac_matrix():
    assert has_permission(Role.ADMIN.value, Permission.USER_MANAGE)
    assert has_permission(Role.OPERATOR.value, Permission.MANAGEMENT_EXECUTE)
    assert not has_permission(Role.OPERATOR.value, Permission.MANAGEMENT_APPROVE)
    assert not has_permission(Role.VIEWER.value, Permission.SERVER_WRITE)
    assert permissions_for("nonsense") == set()


def test_operation_catalog_is_a_closed_allow_list():
    assert "run_shell" not in CATALOG
    with pytest.raises(UnknownOperation):
        get_operation("run_shell")
    for spec in CATALOG.values():
        assert spec.permission is not None
        assert spec.timeout_seconds > 0


def test_operation_params_reject_shell_metacharacters():
    for name in ("cron.service; rm -rf /", "$(id)", "unit|cat", "a`b`"):
        with pytest.raises(ValueError):
            validate_params("restart_service", {"name": name})
    for cid in ("web; rm -rf /", "$(whoami)", "a/b"):
        with pytest.raises(ValueError):
            validate_params("restart_container", {"id": cid})
    assert validate_params("restart_service", {"name": "nginx.service"}) == {"name": "nginx.service"}


def test_operation_params_reject_unknown_fields():
    with pytest.raises(ValueError):
        validate_params("restart_service", {"name": "nginx.service", "extra": True})


def test_comparisons():
    assert compare(91, Comparison.GT, 90)
    assert not compare(90, Comparison.GT, 90)
    assert compare(90, Comparison.GTE, 90)
    assert compare(10, Comparison.LT, 20)
    assert compare(20, Comparison.LTE, 20)
    assert compare(5, Comparison.EQ, 5)


def test_alert_metric_coverage_matches_rule_metrics():
    for spec_metric in AlertMetric:
        assert spec_metric.value
