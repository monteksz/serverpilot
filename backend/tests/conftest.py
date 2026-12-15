"""Test harness.

Tests run against a real PostgreSQL database (SERVERPILOT_TEST_DATABASE_URL) because
the schema uses JSONB, array-ish aggregates and window functions that SQLite would not
exercise faithfully. Set SERVERPILOT_TEST_DATABASE_URL or run `make test-db` first.
"""

from __future__ import annotations

import asyncio
import os

os.environ.setdefault(
    "SERVERPILOT_TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:testpostgres@localhost:55432/serverpilot_test",
)
os.environ["SERVERPILOT_DATABASE_URL"] = os.environ["SERVERPILOT_TEST_DATABASE_URL"]
os.environ["SERVERPILOT_ENVIRONMENT"] = "test"
os.environ["SERVERPILOT_SECRET_KEY"] = "test-secret-key-please-change-0123456789abcdef"
os.environ["SERVERPILOT_ENCRYPTION_KEY"] = "q-IwzZ7wjLenCqiJUOPLt2ByLEc9uvKvGmUUqIyIIXg="
os.environ["SERVERPILOT_SCHEDULER_ENABLED"] = "false"
os.environ["SERVERPILOT_RATE_LIMIT_PER_MINUTE"] = "100000"
os.environ["SERVERPILOT_AGENT_LONG_POLL_SECONDS"] = "1"
os.environ["SERVERPILOT_AGENT_OFFLINE_AFTER_SECONDS"] = "90"

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text

from serverpilot.core.config import settings
from serverpilot.db.base import Base
from serverpilot.db.session import get_engine, reset_engine
from serverpilot.main import app

API = settings.api_prefix


@pytest_asyncio.fixture(scope="session")
async def _schema():
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pgcrypto"))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await reset_engine()


@pytest_asyncio.fixture(autouse=True)
async def clean_db(_schema):
    engine = get_engine()
    tables = ", ".join(f'"{t}"' for t in Base.metadata.tables)
    async with engine.begin() as conn:
        # Fail fast instead of hanging if something still holds a lock on these tables.
        await conn.execute(text("SET LOCAL lock_timeout = '15s'"))
        await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    yield


@pytest_asyncio.fixture(autouse=True)
async def _stop_dispatch_tasks():
    """Never let an in-process dispatch task outlive the test that started it."""
    yield
    from serverpilot.services import execution as execution_service

    await execution_service.cancel_background_tasks()


@pytest_asyncio.fixture
async def client(_schema):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:
        yield http


@pytest_asyncio.fixture
async def admin(client) -> dict[str, str]:
    response = await client.post(
        f"{API}/auth/register",
        json={
            "email": "admin@example.com",
            "password": "Sup3rSecret!pass",
            "full_name": "Admin",
            "timezone": "UTC",
        },
    )
    assert response.status_code == 201, response.text
    data = response.json()
    return {"Authorization": f"Bearer {data['access_token']}", "refresh": data["refresh_token"]}


@pytest_asyncio.fixture
async def viewer(client, admin) -> dict[str, str]:
    response = await client.post(
        f"{API}/auth/register",
        json={"email": "viewer@example.com", "password": "Another!pass9x", "full_name": "Viewer"},
    )
    assert response.status_code == 201, response.text
    from sqlalchemy import select

    from serverpilot.db.session import session_scope
    from serverpilot.models import User
    from serverpilot.models.enums import RoleEnum

    async with session_scope() as db:
        user = (
            await db.execute(select(User).where(User.email == "viewer@example.com"))
        ).scalar_one()
        user.role = RoleEnum.VIEWER
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest_asyncio.fixture
async def server(client, admin) -> dict[str, Any]:
    response = await client.post(
        f"{API}/servers",
        json={"name": "web-1", "hostname": "10.0.0.10", "tags": ["prod"], "group_name": "web"},
        headers=admin,
    )
    assert response.status_code == 201, response.text
    return response.json()


METRICS_PAYLOAD = {
    "cpu_percent": 42.5,
    "cpu_per_core": [40.0, 45.0],
    "cpu_count": 2,
    "cpu_freq_mhz": 2400.0,
    "load1": 1.2,
    "load5": 1.1,
    "load15": 0.9,
    "memory_total": 8_000_000_000,
    "memory_used": 4_000_000_000,
    "memory_available": 4_000_000_000,
    "memory_percent": 50.0,
    "swap_total": 1_000_000_000,
    "swap_used": 100_000_000,
    "swap_percent": 10.0,
    "disk_total": 100_000_000_000,
    "disk_used": 60_000_000_000,
    "disk_percent": 60.0,
    "filesystems": [{"mount": "/", "total": 100_000_000_000, "used": 60_000_000_000, "percent": 60.0}],
    "disk_read_bytes": 1_000,
    "disk_write_bytes": 2_000,
    "net_rx_bytes": 5_000_000,
    "net_tx_bytes": 3_000_000,
    "interfaces": [{"name": "eth0", "rx_bytes": 5_000_000, "tx_bytes": 3_000_000}],
    "uptime_seconds": 100000,
    "hostname": "web-1",
    "os_name": "Ubuntu 24.04",
    "kernel_version": "6.8.0",
    "architecture": "x86_64",
}


async def enroll_agent(client, admin, server_id: str, *, capabilities: list[str] | None = None):
    enrollment = await client.post(
        f"{API}/servers/{server_id}/enrollments", json={"ttl_minutes": 30}, headers=admin
    )
    assert enrollment.status_code == 200, enrollment.text
    token = enrollment.json()["enrollment_token"]
    response = await client.post(
        f"{API}/agents/enroll",
        json={
            "enrollment_token": token,
            "agent_name": "test-agent",
            "version": "0.1.0",
            "platform": "linux",
            "hostname": "web-1",
            "collectors": ["cpu", "memory", "disk", "network", "processes", "services", "docker"],
            "capabilities": capabilities
            or [
                "get_system_metrics",
                "get_system_info",
                "get_processes",
                "get_services",
                "get_service_status",
                "get_docker_containers",
                "get_container_logs",
                "start_service",
                "stop_service",
                "restart_service",
                "start_container",
                "stop_container",
                "restart_container",
            ],
        },
    )
    assert response.status_code == 201, response.text
    data = response.json()
    return {
        "agent_id": data["agent_id"],
        "secret": data["agent_secret"],
        "headers": {"X-Agent-Id": data["agent_id"], "X-Agent-Secret": data["agent_secret"]},
    }


async def send_heartbeat(client, agent_headers) -> None:
    response = await client.post(f"{API}/agents/heartbeat", json={"agent_version": "0.1.0"}, headers=agent_headers)
    assert response.status_code == 200, response.text


class AgentSimulator:
    """Acts like a real agent: long-polls for tasks and answers them."""

    def __init__(self, client: httpx.AsyncClient, headers: dict[str, str], service_state: dict[str, bool] | None = None):
        self.client = client
        self.headers = headers
        self.service_state = service_state if service_state is not None else {"cron.service": True}
        self.container_state = {"web": "running"}
        self.handled: list[str] = []
        self.fail_operations: set[str] = set()
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    async def start(self) -> None:
        self._task = asyncio.create_task(self._loop())
        await asyncio.sleep(0.05)

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass

    async def _loop(self) -> None:
        while not self._stop.is_set():
            response = await self.client.get(f"{API}/agents/tasks/next", headers=self.headers)
            if response.status_code != 200 or not response.json():
                await asyncio.sleep(0.05)
                continue
            task = response.json()
            await self.handle(task)

    async def handle(self, task: dict[str, Any]) -> None:
        operation = task["operation"]
        params = task["params"]
        self.handled.append(operation)
        if operation in self.fail_operations:
            body = {"status": "failed", "error": f"simulated failure for {operation}"}
        else:
            result = self._execute(operation, params)
            body = {"status": "succeeded", "result": result, "duration_ms": 12}
        await self.client.post(
            f"{API}/agents/tasks/{task['job_id']}/result", json=body, headers=self.headers
        )

    def _execute(self, operation: str, params: dict[str, Any]) -> dict[str, Any]:
        if operation == "get_system_metrics":
            return METRICS_PAYLOAD
        if operation == "get_system_info":
            return {"hostname": "web-1", "os_name": "Ubuntu 24.04", "kernel_version": "6.8.0",
                    "architecture": "x86_64", "uptime_seconds": 100000}
        if operation == "get_processes":
            return {
                "processes": [
                    {"pid": 1, "name": "systemd", "username": "root", "cpu_percent": 0.1,
                     "memory_percent": 0.5, "memory_rss_bytes": 10_000_000, "status": "running"},
                    {"pid": 4242, "name": "python3", "username": "app", "cpu_percent": 12.5,
                     "memory_percent": 3.0, "memory_rss_bytes": 90_000_000, "status": "running"},
                ],
                "count": 2,
            }
        if operation == "get_services":
            return {
                "services": [
                    {"name": name, "description": f"{name} unit", "load_state": "loaded",
                     "active_state": "active" if active else "inactive",
                     "sub_state": "running" if active else "dead", "is_active": active}
                    for name, active in self.service_state.items()
                ],
                "available": True,
            }
        if operation == "get_service_status":
            name = params["name"]
            active = self.service_state.get(name, False)
            return {"name": name, "load_state": "loaded",
                    "active_state": "active" if active else "inactive",
                    "sub_state": "running" if active else "dead", "is_active": active}
        if operation == "get_docker_containers":
            return {
                "available": True,
                "containers": [
                    {"container_id": f"abc{index}", "name": name, "image": "nginx:latest",
                     "state": state, "status_text": f"Up ({state})"}
                    for index, (name, state) in enumerate(self.container_state.items())
                ],
            }
        if operation == "get_container_logs":
            return {"id": params["id"], "logs": "line1\nline2\n", "tail": params.get("tail", 200)}
        if operation in {"start_service", "restart_service"}:
            self.service_state[params["name"]] = True
            return {"name": params["name"], "action": operation.split("_")[0]}
        if operation == "stop_service":
            self.service_state[params["name"]] = False
            return {"name": params["name"], "action": "stop"}
        if operation in {"start_container", "restart_container"}:
            self.container_state[params["id"]] = "running"
            return {"id": params["id"], "action": operation.split("_")[0]}
        if operation == "stop_container":
            self.container_state[params["id"]] = "exited"
            return {"id": params["id"], "action": "stop"}
        return {"unsupported": operation}


@pytest_asyncio.fixture
async def agent(client, admin, server):
    enrolled = await enroll_agent(client, admin, server["id"])
    await send_heartbeat(client, enrolled["headers"])
    simulator = AgentSimulator(client, enrolled["headers"])
    await simulator.start()
    yield {**enrolled, "simulator": simulator}
    await simulator.stop()


async def wait_for_job(
    client, admin, job_id: str, timeout: float = 10.0, require_verification: bool = False
) -> dict[str, Any]:
    """Poll a job until it is terminal.

    A mutating job reports its transport outcome first; the read-back verification is
    written by the dispatcher a moment later (`verified` stays null in between). Pass
    require_verification=True when the assertion is about the verified state.
    """
    deadline = datetime.now(UTC) + timedelta(seconds=timeout)
    last: dict[str, Any] = {}
    while datetime.now(UTC) < deadline:
        response = await client.get(f"{API}/management/jobs/{job_id}", headers=admin)
        assert response.status_code == 200, response.text
        last = response.json()
        terminal = last["status"] in {"succeeded", "failed", "cancelled", "expired", "uncertain"}
        if terminal and (not require_verification or last["verified"] is not None):
            return last
        await asyncio.sleep(0.1)
    return last
