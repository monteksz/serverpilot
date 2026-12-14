"""Phase 6 security review: assertions for the controls this service relies on.

Each test states the property, not the implementation, so a future refactor that keeps
the guarantee still passes.
"""

from __future__ import annotations

import logging
import pathlib
import time

import jwt
import pytest

from serverpilot.core.config import settings
from serverpilot.core.rbac import Permission, Role, has_permission
from serverpilot.core.security import (
    TokenError,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_agent_secret,
    hash_password,
    verify_agent_secret,
    verify_password,
)
from serverpilot.main import DOWNLOAD_NAME, RateLimiter, build_cors_config
from serverpilot.operations import CATALOG
from tests.conftest import API


# ------------------------------------------------------------------ CORS

def test_cors_disables_credentials_for_a_wildcard_origin(caplog):
    with caplog.at_level(logging.WARNING):
        config = build_cors_config(["*"])
    assert config["allow_credentials"] is False
    assert "credentials are disabled" in caplog.text


def test_cors_keeps_credentials_for_explicit_origins():
    config = build_cors_config(["https://pilot.example.com"])
    assert config["allow_credentials"] is True
    assert config["allow_origins"] == ["https://pilot.example.com"]


# ------------------------------------------------------------------ artifact downloads

@pytest.mark.parametrize(
    "name,allowed",
    [
        ("serverpilot-agent.tar.gz", True),
        ("serverpilot-0.1.0.zip", True),
        ("serverpilot_0.1.0.whl", True),
        ("agent.tar.gz", False),       # must carry the serverpilot prefix
        ("serverpilot.env", False),   # not an artifact suffix
        (".env", False),
    ],
)
def test_download_name_pattern(name, allowed):
    safe = pathlib.Path(name).name
    matches = bool(DOWNLOAD_NAME.match(safe)) and safe.endswith(
        (".tar.gz", ".tgz", ".zip", ".whl", ".txt", ".sha256")
    )
    assert matches is allowed


@pytest.mark.parametrize("name", ["../../etc/passwd", "..\\..\\secret.env", "/etc/shadow"])
def test_download_path_traversal_cannot_escape_the_directory(name, tmp_path):
    """The route reduces to a basename, so a traversal attempt lands inside downloads/.

    Whatever survives the basename reduction must also fail the artifact name pattern,
    which is why such requests end as 404 rather than serving an unexpected file.
    """
    safe = pathlib.Path(name).name
    resolved = (tmp_path / safe).resolve()
    assert resolved.parent == tmp_path.resolve()
    assert DOWNLOAD_NAME.match(safe) is None


async def test_download_endpoint_serves_published_artifacts_only(client, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "downloads_dir", str(tmp_path))
    (tmp_path / "serverpilot-agent.tar.gz").write_bytes(b"fake-bundle")
    (tmp_path / "leaked-secret.env").write_bytes(b"SECRET=1")

    ok = await client.get("/downloads/serverpilot-agent.tar.gz")
    assert ok.status_code == 200
    assert ok.content == b"fake-bundle"

    blocked = await client.get("/downloads/leaked-secret.env")
    assert blocked.status_code == 404

    missing = await client.get("/downloads/serverpilot-missing.zip")
    assert missing.status_code == 404


# ------------------------------------------------------------------ headers & limiter

async def test_security_headers_are_present(client):
    response = await client.get("/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"


def test_rate_limiter_blocks_after_the_limit():
    limiter = RateLimiter(2)
    assert limiter.allow("1.2.3.4") is True
    assert limiter.allow("1.2.3.4") is True
    assert limiter.allow("1.2.3.4") is False
    assert limiter.allow("5.6.7.8") is True  # independent bucket per client


# ------------------------------------------------------------------ tokens

def test_token_signed_with_another_key_is_rejected():
    forged = jwt.encode({"sub": "x", "type": "access"}, "not-the-server-key", algorithm="HS256")
    with pytest.raises(TokenError):
        decode_token(forged, "access")


def test_alg_none_token_is_rejected():
    unsigned = jwt.encode({"sub": "x", "type": "access"}, key="", algorithm="none")
    with pytest.raises(TokenError):
        decode_token(unsigned, "access")


def test_expired_access_token_is_rejected():
    expired = jwt.encode(
        {"sub": "x", "type": "access", "exp": int(time.time()) - 60},
        settings.secret_key,
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(TokenError):
        decode_token(expired, "access")


def test_refresh_and_access_tokens_are_not_interchangeable():
    user_id = "11111111-1111-1111-1111-111111111111"
    refresh, _jti, _exp = create_refresh_token(user_id)
    with pytest.raises(TokenError):
        decode_token(refresh, "access")
    access = create_access_token(user_id, "admin")
    with pytest.raises(TokenError):
        decode_token(access, "refresh")


# ------------------------------------------------------------------ secrets & RBAC

def test_agent_secret_comparison_is_constant_time_helper():
    secret = "s3cr3t-value"
    digest = hash_agent_secret(secret)
    assert verify_agent_secret(secret, digest) is True
    assert verify_agent_secret(secret + "x", digest) is False


def test_password_hash_is_salted():
    first = hash_password("Sup3rSecret!pass")
    second = hash_password("Sup3rSecret!pass")
    assert first != second
    assert verify_password("Sup3rSecret!pass", first)


def test_viewer_and_operator_cannot_reach_privileged_permissions():
    assert not has_permission(Role.VIEWER.value, Permission.MANAGEMENT_EXECUTE)
    assert not has_permission(Role.VIEWER.value, Permission.SERVER_WRITE)
    assert not has_permission(Role.OPERATOR.value, Permission.MANAGEMENT_APPROVE)
    assert not has_permission(Role.OPERATOR.value, Permission.AI_CONFIGURE)
    assert not has_permission(Role.OPERATOR.value, Permission.USER_MANAGE)


def test_no_operation_executes_arbitrary_commands():
    banned = {"run_command", "shell", "exec", "run_shell", "sudo", "system"}
    assert banned.isdisjoint(CATALOG)
    for spec in CATALOG.values():
        assert spec.params_model.model_config.get("extra") == "forbid"


# ------------------------------------------------------------------ API authorization

async def test_unauthenticated_access_is_rejected_everywhere(client):
    for path in (
        "/api/v1/servers",
        "/api/v1/monitoring/overview",
        "/api/v1/management/jobs",
        "/api/v1/alerts",
        "/api/v1/ai/providers",
        "/api/v1/audit-logs",
        "/api/v1/users",
        "/api/v1/settings",
    ):
        response = await client.get(path)
        assert response.status_code == 401, path


async def test_viewer_gets_403_on_mutating_endpoints(client, viewer, server, agent):
    calls = [
        ("post", "/api/v1/management/jobs",
         {"server_id": server["id"], "operation": "restart_service", "params": {"name": "cron.service"}}),
        ("post", "/api/v1/alerts/rules",
         {"name": "x", "metric": "cpu_percent", "comparison": "gt", "threshold": 1}),
        ("post", f"/api/v1/servers/{server['id']}/enrollments", {}),
        ("delete", f"/api/v1/servers/{server['id']}", None),
        ("post", "/api/v1/ai/providers",
         {"name": "p", "kind": "ollama", "base_url": "http://127.0.0.1:1", "model": "m"}),
    ]
    for method, path, body in calls:
        kwargs = {"headers": viewer}
        if body is not None:
            kwargs["json"] = body
        response = await getattr(client, method)(path, **kwargs)
        assert response.status_code in (401, 403), (path, response.status_code, response.text)


async def test_self_registered_account_cannot_mutate(client, admin, server):
    """Real-host finding: a stranger could self-register and then create servers.

    Registration used to assign OPERATOR (which holds SERVER_WRITE). It now assigns the
    configured default, VIEWER, so an open registration endpoint grants read-only access.
    """
    email = "selfservice@example.com"
    created = await client.post(
        f"{API}/auth/register", json={"email": email, "password": "SelfService!2026x"}
    )
    assert created.status_code == 201, created.text
    assert created.json()["user"]["role"] == "viewer"
    headers = {"Authorization": f"Bearer {created.json()['access_token']}"}

    # Read-only paths still work.
    assert (await client.get(f"{API}/servers", headers=headers)).status_code == 200

    # Everything that changes state must be refused.
    assert (await client.post(
        f"{API}/servers", json={"name": "smuggled", "hostname": "10.9.9.9"}, headers=headers
    )).status_code == 403
    assert (await client.post(
        f"{API}/management/jobs",
        json={"server_id": server["id"], "operation": "restart_service",
              "params": {"name": "cron.service"}},
        headers=headers,
    )).status_code == 403
    assert (await client.patch(
        f"{API}/users/00000000-0000-0000-0000-000000000000", json={"role": "admin"},
        headers=headers,
    )).status_code in (403, 404)


async def test_registration_role_is_configurable(monkeypatch, client, admin):
    from serverpilot.core.config import settings

    monkeypatch.setattr(settings, "default_registration_role", "operator", raising=False)
    created = await client.post(
        f"{API}/auth/register",
        json={"email": "optin-operator@example.com", "password": "OptInOperator!2026"},
    )
    assert created.status_code == 201, created.text
    assert created.json()["user"]["role"] == "operator"


async def test_agent_endpoints_reject_missing_credentials(client):
    for method, path in (
        ("post", "/api/v1/agents/heartbeat"),
        ("post", "/api/v1/agents/telemetry"),
        ("get", "/api/v1/agents/tasks/next"),
        ("post", "/api/v1/agents/tasks/11111111-1111-1111-1111-111111111111/result"),
    ):
        kwargs = {} if method == "get" else {"json": {}}
        response = await getattr(client, method)(path, **kwargs)
        assert response.status_code == 401, (path, response.status_code)
