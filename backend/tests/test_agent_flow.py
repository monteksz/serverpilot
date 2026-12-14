"""Agent enrollment, heartbeat, telemetry ingestion and task execution."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select

from serverpilot.db.session import session_scope
from serverpilot.models import AgentHeartbeat, ProcessSnapshot, ServerMetrics
from tests.conftest import API, METRICS_PAYLOAD, enroll_agent, send_heartbeat


async def test_enrollment_returns_credentials_once(client, admin, server):
    enrolled = await enroll_agent(client, admin, server["id"])
    assert enrolled["secret"]
    detail = await client.get(f"{API}/servers/{server['id']}", headers=admin)
    body = detail.json()
    assert body["agent"]["status"] == "pending"
    assert "secret" not in detail.text.lower()


async def test_heartbeat_marks_agent_online(client, admin, server):
    enrolled = await enroll_agent(client, admin, server["id"])
    await send_heartbeat(client, enrolled["headers"])
    status = await client.get(f"{API}/agents/{enrolled['agent_id']}/status", headers=admin)
    assert status.status_code == 200
    assert status.json()["online"] is True
    async with session_scope() as db:
        count = (await db.execute(select(func.count(AgentHeartbeat.id)))).scalar_one()
    assert count == 1


async def test_agent_with_bad_secret_is_rejected(client, admin, server):
    enrolled = await enroll_agent(client, admin, server["id"])
    response = await client.post(
        f"{API}/agents/heartbeat",
        json={},
        headers={"X-Agent-Id": enrolled["agent_id"], "X-Agent-Secret": "wrong-secret"},
    )
    assert response.status_code == 401


async def test_telemetry_stores_metrics_and_updates_server(client, admin, server):
    enrolled = await enroll_agent(client, admin, server["id"])
    response = await client.post(
        f"{API}/agents/telemetry",
        json={
            "collected_at": datetime.now(UTC).isoformat(),
            "metrics": METRICS_PAYLOAD,
            "processes": [{"pid": 42, "name": "nginx", "cpu_percent": 1.5, "memory_percent": 2.0}],
            "services": [
                {"name": "nginx.service", "active_state": "active", "load_state": "loaded",
                 "sub_state": "running", "is_active": True}
            ],
            "docker": [
                {"container_id": "deadbeef", "name": "web", "image": "nginx:latest",
                 "state": "running", "status_text": "Up 2 hours"}
            ],
        },
        headers=enrolled["headers"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stored"]["processes"] == 1
    assert body["stored"]["services"] == 1
    assert body["stored"]["containers"] == 1

    detail = await client.get(f"{API}/servers/{server['id']}", headers=admin)
    assert detail.json()["status"] == "online"
    assert detail.json()["os_name"] == "Ubuntu 24.04"

    metrics = await client.get(f"{API}/servers/{server['id']}/metrics", headers=admin)
    latest = metrics.json()["latest"]
    assert latest["cpu_percent"] == 42.5
    assert latest["memory_percent"] == 50.0

    async with session_scope() as db:
        rows = (await db.execute(select(func.count(ServerMetrics.id)))).scalar_one()
        procs = (await db.execute(select(func.count(ProcessSnapshot.id)))).scalar_one()
    assert rows == 1
    assert procs == 1


async def test_second_telemetry_derives_network_rate(client, admin, server, agent):
    await client.post(
        f"{API}/agents/telemetry", json={"metrics": METRICS_PAYLOAD}, headers=agent["headers"]
    )
    payload2 = dict(METRICS_PAYLOAD)
    payload2["net_rx_bytes"] = METRICS_PAYLOAD["net_rx_bytes"] + 10_000_000
    payload2["net_tx_bytes"] = METRICS_PAYLOAD["net_tx_bytes"] + 5_000_000
    response = await client.post(
        f"{API}/agents/telemetry", json={"metrics": payload2}, headers=agent["headers"]
    )
    assert response.status_code == 200
    history = await client.get(
        f"{API}/monitoring/history?server_id={server['id']}&range=1h&interval=raw", headers=admin
    )
    points = history.json()["points"]
    assert len(points) == 2
    assert points[1]["net_rx_rate"] is not None
    assert points[1]["net_rx_rate"] > 0


async def test_revoked_agent_cannot_post(client, admin, server, agent):
    response = await client.delete(f"{API}/agents/{agent['agent_id']}", headers=admin)
    assert response.status_code == 204
    rejected = await client.post(
        f"{API}/agents/heartbeat", json={}, headers=agent["headers"]
    )
    assert rejected.status_code == 401


async def test_agent_task_pull_requires_claim(client, admin, server, agent):
    """A queued agent job is claimed once, then marked running."""
    created = await client.post(
        f"{API}/management/jobs",
        json={"server_id": server["id"], "operation": "get_processes", "params": {"limit": 5}},
        headers=admin,
    )
    assert created.status_code == 201, created.text
    job_id = created.json()["id"]
    assert created.json()["status"] == "queued"
    from tests.conftest import wait_for_job

    job = await wait_for_job(client, admin, job_id)
    assert job["status"] == "succeeded"
    assert job["transport"] == "agent"
    assert job["result"]["count"] == 2
