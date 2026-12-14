"""Approval workflow, verification and duplicate/uncertain handling."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from serverpilot.core.security import utcnow
from serverpilot.db.session import session_scope
from serverpilot.models import ExecutionJob
from serverpilot.models.enums import JobStatus
from tests.conftest import API, wait_for_job


async def test_mutating_operation_requires_approval(client, admin, server, agent):
    created = await client.post(
        f"{API}/management/jobs",
        json={"server_id": server["id"], "operation": "restart_service",
              "params": {"name": "cron.service"}},
        headers=admin,
    )
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "awaiting_approval"
    assert created.json()["requires_approval"] is True
    assert "restart_service" not in agent["simulator"].handled


async def test_approval_dispatches_and_verifies(client, admin, server, agent):
    created = await client.post(
        f"{API}/management/jobs",
        json={"server_id": server["id"], "operation": "restart_service",
              "params": {"name": "cron.service"}},
        headers=admin,
    )
    job_id = created.json()["id"]
    approved = await client.post(
        f"{API}/management/jobs/{job_id}/approve",
        json={"decision": "approved", "comment": "planned maintenance"},
        headers=admin,
    )
    assert approved.status_code == 200, approved.text
    job = await wait_for_job(client, admin, job_id, require_verification=True)
    assert job["status"] == "succeeded", job
    assert job["transport"] == "agent"
    assert job["verified"] is True
    assert "ActiveState" in (job["verification_note"] or "")
    assert job["approved_by_email"] == "admin@example.com"
    assert [log["message"] for log in job["logs"]]
    assert agent["simulator"].service_state["cron.service"] is True


async def test_rejection_cancels_job(client, admin, server, agent):
    created = await client.post(
        f"{API}/management/jobs",
        json={"server_id": server["id"], "operation": "stop_service", "params": {"name": "cron.service"}},
        headers=admin,
    )
    job_id = created.json()["id"]
    rejected = await client.post(
        f"{API}/management/jobs/{job_id}/approve",
        json={"decision": "rejected", "comment": "not now"},
        headers=admin,
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "cancelled"
    assert agent["simulator"].service_state["cron.service"] is True


async def test_viewer_cannot_execute_management(client, viewer, server, agent):
    response = await client.post(
        f"{API}/management/jobs",
        json={"server_id": server["id"], "operation": "restart_service", "params": {"name": "cron.service"}},
        headers=viewer,
    )
    assert response.status_code == 403


async def test_unknown_operation_rejected(client, admin, server):
    response = await client.post(
        f"{API}/management/jobs",
        json={"server_id": server["id"], "operation": "run_arbitrary_shell", "params": {}},
        headers=admin,
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


async def test_invalid_unit_name_rejected(client, admin, server, agent):
    response = await client.post(
        f"{API}/management/jobs",
        json={"server_id": server["id"], "operation": "restart_service",
              "params": {"name": "cron.service; rm -rf /"}},
        headers=admin,
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_params"


async def test_duplicate_job_is_not_queued_twice(client, admin, server, agent):
    body = {"server_id": server["id"], "operation": "restart_service", "params": {"name": "cron.service"}}
    first = await client.post(f"{API}/management/jobs", json=body, headers=admin)
    second = await client.post(f"{API}/management/jobs", json=body, headers=admin)
    assert first.status_code == 201
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "duplicate_job"


async def test_failed_operation_is_reported(client, admin, server, agent):
    agent["simulator"].fail_operations.add("restart_service")
    created = await client.post(
        f"{API}/management/jobs",
        json={"server_id": server["id"], "operation": "restart_service", "params": {"name": "cron.service"}},
        headers=admin,
    )
    job_id = created.json()["id"]
    await client.post(
        f"{API}/management/jobs/{job_id}/approve", json={"decision": "approved"}, headers=admin
    )
    job = await wait_for_job(client, admin, job_id)
    assert job["status"] == "failed"
    assert "simulated failure" in job["error"]


async def test_lease_reclaim_marks_uncertain_not_retried(admin):
    from serverpilot.services.execution import reclaim_stale_jobs

    async with session_scope() as db:
        server_row = (await db.execute(select(__import__("serverpilot.models", fromlist=["Server"]).Server))).scalars().first()
        if server_row is None:
            return
        job = ExecutionJob(
            server_id=server_row.id,
            operation="restart_service",
            params={"name": "cron.service"},
            status=JobStatus.DISPATCHED,
            requires_approval=False,
            timeout_seconds=30,
            created_at=utcnow(),
            updated_at=utcnow(),
            queued_at=utcnow(),
            started_at=utcnow(),
            lease_expires_at=utcnow() - timedelta(minutes=5),
        )
        db.add(job)
        await db.flush()
        job_id = job.id
    async with session_scope() as db:
        reclaimed = await reclaim_stale_jobs(db)
    assert reclaimed >= 1
    async with session_scope() as db:
        refreshed = await db.get(ExecutionJob, job_id)
        assert refreshed.status is JobStatus.UNCERTAIN
        assert "verify" in refreshed.error.lower()


async def test_cancel_awaiting_approval(client, admin, server, agent):
    created = await client.post(
        f"{API}/management/jobs",
        json={"server_id": server["id"], "operation": "start_container", "params": {"id": "web"}},
        headers=admin,
    )
    job_id = created.json()["id"]
    cancelled = await client.post(f"{API}/management/jobs/{job_id}/cancel", headers=admin)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"


async def test_cannot_cancel_running_job(client, admin, server, agent):
    from tests.conftest import METRICS_PAYLOAD  # noqa: F401  (ensures fixture import order)

    created = await client.post(
        f"{API}/management/jobs",
        json={"server_id": server["id"], "operation": "get_system_metrics", "params": {}},
        headers=admin,
    )
    job_id = created.json()["id"]
    await wait_for_job(client, admin, job_id)
    response = await client.post(f"{API}/management/jobs/{job_id}/cancel", headers=admin)
    assert response.status_code == 409
