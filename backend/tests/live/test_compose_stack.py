"""Live integration tests against a *running* stack (compose or a real deployment).

These are not mocks: every request goes over HTTP to a real API container with a real
PostgreSQL and Redis behind it. They are opt-in because they need that stack:

    SERVERPILOT_LIVE_BASE_URL=http://127.0.0.1:8010 \
    SERVERPILOT_LIVE_DASHBOARD_URL=http://127.0.0.1:3010 \
    pytest tests/live -m live

Skipped by default (`-m "not live"` is the default in pyproject), so the fast suite never
needs Docker.
"""

from __future__ import annotations

import os
import time
import uuid
from datetime import UTC, datetime

import httpx
import pytest

BASE = os.environ.get("SERVERPILOT_LIVE_BASE_URL", "").rstrip("/")
DASHBOARD = os.environ.get("SERVERPILOT_LIVE_DASHBOARD_URL", "").rstrip("/")
# A stable default: the first registration on a fresh stack becomes the administrator, and
# re-runs must reuse that same account (override with SERVERPILOT_LIVE_EMAIL/PASSWORD).
EMAIL = os.environ.get("SERVERPILOT_LIVE_EMAIL", "live-admin@example.com")
PASSWORD = os.environ.get("SERVERPILOT_LIVE_PASSWORD", "LivePassword!2026")

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not BASE, reason="SERVERPILOT_LIVE_BASE_URL is not set"),
]

API = f"{BASE}/api/v1"

# State shared between tests in this file: the server this run enrolled an agent on. Falling
# back to "the first agent-backed server" makes the suite depend on whatever earlier runs left
# behind (offline agents, in-flight jobs), which produced false failures.
_THIS_RUN: dict[str, str] = {}


@pytest.fixture(scope="module")
def client():
    with httpx.Client(timeout=20.0, follow_redirects=True) as http:
        yield http


@pytest.fixture(scope="module")
def admin(client) -> dict[str, str]:
    """An administrator token from the live stack (registered on first run)."""
    login = client.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD})
    if login.status_code != 200:
        created = client.post(f"{API}/auth/register", json={"email": EMAIL, "password": PASSWORD})
        if created.status_code not in (200, 201):
            pytest.skip(f"cannot obtain an account on the live stack: {created.status_code} {created.text[:200]}")
        token = created.json()["access_token"]
    else:
        token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    me = client.get(f"{API}/auth/me", headers=headers).json()
    if me.get("role") != "admin":
        pytest.skip(f"live account {EMAIL} is '{me.get('role')}', not admin")
    return headers


def test_live_health_reports_the_running_stack(client):
    response = client.get(f"{BASE}/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"]["ok"] is True
    # No driver text in the public payload.
    assert "postgresql://" not in response.text
    assert body["dispatch"]["mode"] in {"celery", "in-process"}


def test_live_authentication_and_overview(client, admin):
    me = client.get(f"{API}/auth/me", headers=admin)
    assert me.status_code == 200
    overview = client.get(f"{API}/monitoring/overview", headers=admin)
    assert overview.status_code == 200, overview.text
    assert "total_servers" in overview.json()


def test_live_agent_enrollment_heartbeat_and_telemetry(client, admin):
    """The agent path end to end against the real database."""
    created = client.post(
        f"{API}/servers",
        json={
            "name": f"live-{uuid.uuid4().hex[:6]}",
            # hostname must be unique across the deployment, and it is not an address we
            # ever connect to (the agent connects outbound).
            "hostname": f"live-{uuid.uuid4().hex[:8]}.example.com",
            "transport_preference": "agent_only",
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    server_id = created.json()["id"]

    enrollment = client.post(f"{API}/servers/{server_id}/enrollments", json={"ttl_minutes": 15}, headers=admin)
    assert enrollment.status_code == 200, enrollment.text
    token = enrollment.json()["enrollment_token"]

    enrolled = client.post(
        f"{API}/agents/enroll",
        json={
            "enrollment_token": token,
            "agent_name": "live-agent",
            "version": "0.1.2",
            "platform": "linux",
            "hostname": "127.0.0.1",
            "collectors": ["cpu", "memory", "disk", "network", "processes"],
            "capabilities": [
                "get_system_metrics",
                "get_processes",
                "get_system_info",
                "get_services",
                "get_service_status",
                "restart_service",
            ],
        },
    )
    assert enrolled.status_code == 201, enrolled.text
    agent_id = enrolled.json()["agent_id"]
    agent_headers = {"X-Agent-Id": agent_id, "X-Agent-Secret": enrolled.json()["agent_secret"]}

    heartbeat = client.post(f"{API}/agents/heartbeat", json={"agent_version": "0.1.2"}, headers=agent_headers)
    assert heartbeat.status_code == 200, heartbeat.text

    telemetry = client.post(
        f"{API}/agents/telemetry",
        json={
            "collected_at": datetime.now(UTC).isoformat(),
            "metrics": {
                "cpu_percent": 12.5,
                "cpu_count": 2,
                "load_1": 0.4,
                "load_5": 0.3,
                "load_15": 0.2,
                "memory_total": 2_147_483_648,
                "memory_used": 524_288_000,
                "memory_available": 1_623_195_648,
                "memory_percent": 24.4,
                "swap_total": 0,
                "swap_used": 0,
                "swap_percent": 0.0,
                "disk_total": 10_737_418_240,
                "disk_used": 1_073_741_824,
                "disk_free": 9_663_676_416,
                "disk_percent": 10.0,
                "net_rx_bytes": 1024,
                "net_tx_bytes": 2048,
                "net_rx_packets": 10,
                "net_tx_packets": 20,
                "uptime_seconds": 3600,
            },
            "processes": [{"pid": 1, "name": "systemd", "cpu_percent": 0.1, "memory_percent": 0.5}],
            "services": [],
            "docker": [],
        },
        headers=agent_headers,
    )
    assert telemetry.status_code in (200, 201), telemetry.text

    _THIS_RUN["server_id"] = server_id

    detail = client.get(f"{API}/servers/{server_id}", headers=admin).json()
    assert detail["agent"]["status"] in {"online", "pending"}
    metrics = client.get(f"{API}/servers/{server_id}/metrics", headers=admin)
    assert metrics.status_code == 200, metrics.text
    assert metrics.json()["latest"]["cpu_percent"] == pytest.approx(12.5, abs=0.01)


def test_live_management_job_needs_approval_then_dispatches(client, admin):
    server_id = _THIS_RUN.get("server_id")
    if server_id is None:
        servers = client.get(f"{API}/servers", headers=admin).json()
        items = servers.get("items", servers)
        online = [
            item for item in items
            if item.get("agent") and item["agent"].get("status") == "online"
        ]
        if not online:
            pytest.skip("no server with an online agent on the live stack")
        server_id = online[0]["id"]

    # A unique target per run keeps the duplicate guard from rejecting a legitimate new
    # request; the duplicate itself is asserted separately below.
    unit = f"live-{uuid.uuid4().hex[:8]}.service"
    payload = {"server_id": server_id, "operation": "restart_service", "params": {"name": unit}}
    created = client.post(f"{API}/management/jobs", json=payload, headers=admin)
    assert created.status_code == 201, created.text
    job = created.json()
    assert job["status"] == "awaiting_approval"
    assert job["requires_approval"] is True

    # The dedupe guarantee, live: re-submitting the same mutation while it is in flight
    # must not create a second job.
    duplicate = client.post(f"{API}/management/jobs", json=payload, headers=admin)
    assert duplicate.status_code == 409, duplicate.text
    assert duplicate.json()["error"]["code"] == "duplicate_job"

    approved = client.post(
        f"{API}/management/jobs/{job['id']}/approve",
        json={"decision": "approved", "comment": "live integration test"},
        headers=admin,
    )
    assert approved.status_code == 200, approved.text

    # The job must leave the approval state; a live agent may or may not exist to answer,
    # so "dispatched" is the assertion - never "succeeded".
    deadline = time.time() + 15
    status = None
    while time.time() < deadline:
        status = client.get(f"{API}/management/jobs/{job['id']}", headers=admin).json()["status"]
        if status != "awaiting_approval":
            break
        time.sleep(0.3)
    assert status in {"dispatched", "running", "succeeded", "failed", "uncertain", "expired"}, status
    logs = client.get(f"{API}/management/jobs/{job['id']}", headers=admin).json()["logs"]
    assert any("approved" in entry["message"].lower() for entry in logs)


@pytest.mark.skipif(not DASHBOARD, reason="SERVERPILOT_LIVE_DASHBOARD_URL is not set")
def test_live_dashboard_and_its_api_proxy(client):
    page = client.get(f"{DASHBOARD}/login")
    assert page.status_code == 200
    assert "ServerPilot" in page.text
    proxied = client.get(f"{DASHBOARD}/api/v1/auth/me")
    assert proxied.status_code == 401
    assert proxied.json()["error"]["code"] == "unauthorized"
