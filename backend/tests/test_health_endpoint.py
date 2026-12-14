"""The public health payload must stay useful without leaking internals."""

from __future__ import annotations

import logging

from serverpilot import main as main_module


class _BrokenEngine:
    """Stands in for an engine whose connection explodes with a revealing message."""

    def connect(self):
        raise RuntimeError(
            "could not connect to postgresql://serverpilot:s3cr3t@internal-db.prod.local:5432/serverpilot"
        )


async def test_health_ok_reports_only_safe_fields(client):
    response = await client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == {"ok": True, "code": None}
    assert set(body) == {"status", "version", "environment", "database", "dispatch"}
    # No credential-shaped keys anywhere in the payload.
    assert "password" not in response.text.lower()
    assert "postgresql" not in response.text


async def test_health_degraded_hides_the_driver_error_but_logs_it(client, monkeypatch, caplog):
    monkeypatch.setattr(main_module, "get_engine", lambda: _BrokenEngine())

    with caplog.at_level(logging.ERROR, logger="serverpilot"):
        response = await client.get("/health")

    assert response.status_code == 200            # Docker healthcheck keeps working
    body = response.json()
    assert body["status"] == "degraded"
    assert body["database"] == {"ok": False, "code": "database_unavailable"}

    # The secret parts of the exception must not reach the caller...
    assert "s3cr3t" not in response.text
    assert "internal-db" not in response.text
    assert "postgresql://" not in response.text
    # ...but the operator needs the detail in the server log.
    assert "database unreachable" in caplog.text
    assert "internal-db.prod.local" in caplog.text


async def test_health_is_reachable_without_authentication(client):
    """Docker, load balancers and uptime checks cannot authenticate."""
    anonymous = await client.get("/health", headers={"Authorization": ""})
    assert anonymous.status_code == 200
