"""Recovery of approved work across an API restart.

Invariant under test: `queued` means *no executor ever received the job*, so it is safe to
re-dispatch; `dispatched`/`running` may already have mutated the server, so those become
UNCERTAIN and are never retried automatically.
"""

from __future__ import annotations

from datetime import timedelta

from serverpilot.core.security import utcnow
from serverpilot.db.session import session_scope
from serverpilot.models import ExecutionJob
from serverpilot.models.enums import JobStatus
from serverpilot.services import execution as execution_service
from tests.conftest import API, wait_for_job


async def _age_job(job_id: str, **fields) -> None:
    """Backdate a job so time-based recovery logic sees it as abandoned."""
    async with session_scope() as db:
        job = await db.get(ExecutionJob, job_id)
        assert job is not None
        job.created_at = utcnow() - timedelta(minutes=10)
        for key, value in fields.items():
            setattr(job, key, value)
        await db.flush()


async def _create_job_without_dispatch(client, admin, server, monkeypatch, operation="get_system_metrics") -> str:
    """Create a job but keep the in-process dispatcher from touching it.

    Read-only operations are auto-approved and dispatched in the background the moment
    they are created. These tests then rewrite the row to simulate a crash window, so a
    live dispatcher would race with that rewrite (it can win and leave the job
    `dispatched`). Suppressing `spawn` only for the create call recreates the real
    window: the job was accepted, but no executor ever received it.
    """
    with monkeypatch.context() as patch:
        patch.setattr(execution_service, "spawn", lambda job_id: None)
        created = await client.post(
            f"{API}/management/jobs",
            json={"server_id": server["id"], "operation": operation, "params": {}},
            headers=admin,
        )
    assert created.status_code == 201, created.text
    return created.json()["id"]


async def test_queued_job_never_dispatched_is_recovered(client, admin, server, agent, monkeypatch):
    job_id = await _create_job_without_dispatch(client, admin, server, monkeypatch)
    # Recreate the crash window: the job was accepted but no executor ever took it.
    await _age_job(job_id, status=JobStatus.QUEUED, attempt=1)

    async with session_scope() as db:
        recovered = await execution_service.recover_unclaimed_jobs(db)
    assert job_id in [str(item) for item in recovered]

    for recovered_id in recovered:
        execution_service.spawn(recovered_id)
    job = await wait_for_job(client, admin, job_id)
    assert job["status"] == "succeeded", job
    assert any("recovered unclaimed job" in log["message"] for log in job["logs"])


async def test_job_awaiting_approval_is_not_recovered(client, admin, server, agent):
    created = await client.post(
        f"{API}/management/jobs",
        json={"server_id": server["id"], "operation": "restart_service",
              "params": {"name": "cron.service"}},
        headers=admin,
    )
    job_id = created.json()["id"]
    await _age_job(job_id, status=JobStatus.AWAITING_APPROVAL)

    async with session_scope() as db:
        recovered = await execution_service.recover_unclaimed_jobs(db)
    assert job_id not in [str(item) for item in recovered]
    # Nothing may run without an approval decision.
    assert "restart_service" not in agent["simulator"].handled


async def test_expired_queued_job_is_not_resurrected(client, admin, server, agent, monkeypatch):
    job_id = await _create_job_without_dispatch(client, admin, server, monkeypatch)
    await _age_job(
        job_id,
        status=JobStatus.QUEUED,
        expires_at=utcnow() - timedelta(minutes=1),
    )

    async with session_scope() as db:
        recovered = await execution_service.recover_unclaimed_jobs(db)
    assert job_id not in [str(item) for item in recovered]

    job = (await client.get(f"{API}/management/jobs/{job_id}", headers=admin)).json()
    assert job["status"] == "expired"
    assert "before any executor picked it up" in (job["error"] or "")
    assert any("never dispatched" in log["message"] for log in job["logs"])


async def test_attempt_cap_stops_endless_recovery(client, admin, server, agent, monkeypatch):
    job_id = await _create_job_without_dispatch(client, admin, server, monkeypatch)
    await _age_job(job_id, status=JobStatus.QUEUED, attempt=4)

    async with session_scope() as db:
        recovered = await execution_service.recover_unclaimed_jobs(db, max_attempts=3)
    assert job_id not in [str(item) for item in recovered]


async def test_in_flight_mutation_becomes_uncertain_and_is_not_retried(client, admin, server, agent):
    """The dangerous case: the transport may have restarted the service already."""
    created = await client.post(
        f"{API}/management/jobs",
        json={"server_id": server["id"], "operation": "restart_service",
              "params": {"name": "cron.service"}},
        headers=admin,
    )
    job_id = created.json()["id"]
    await client.post(
        f"{API}/management/jobs/{job_id}/approve",
        json={"decision": "approved"},
        headers=admin,
    )
    await wait_for_job(client, admin, job_id)
    restarts_before = agent["simulator"].handled.count("restart_service")

    await _age_job(
        job_id,
        status=JobStatus.RUNNING,
        attempt=1,
        lease_expires_at=utcnow() - timedelta(minutes=5),
        finished_at=None,
    )
    async with session_scope() as db:
        reclaimed = await execution_service.reclaim_stale_jobs(db)
    assert reclaimed >= 1

    job = (await client.get(f"{API}/management/jobs/{job_id}", headers=admin)).json()
    assert job["status"] == "uncertain"
    assert "must be verified before retry" in (job["error"] or "")
    # Recovery must not have executed the mutation a second time.
    assert agent["simulator"].handled.count("restart_service") == restarts_before
    # And a subsequent recovery pass must leave it alone.
    async with session_scope() as db:
        assert await execution_service.recover_unclaimed_jobs(db) == []


async def test_stale_read_only_job_expires_instead_of_uncertain(client, admin, server, agent):
    created = await client.post(
        f"{API}/management/jobs",
        json={"server_id": server["id"], "operation": "get_system_metrics", "params": {}},
        headers=admin,
    )
    job_id = created.json()["id"]
    await wait_for_job(client, admin, job_id)
    await _age_job(
        job_id,
        status=JobStatus.DISPATCHED,
        lease_expires_at=utcnow() - timedelta(minutes=5),
        finished_at=None,
    )
    async with session_scope() as db:
        await execution_service.reclaim_stale_jobs(db)

    job = (await client.get(f"{API}/management/jobs/{job_id}", headers=admin)).json()
    assert job["status"] == "expired"


async def test_broker_accept_marks_job_dispatched(monkeypatch, client, admin, server, agent):
    """Once the broker has the message an executor may run it, so it stops being `queued`."""
    from serverpilot.worker.queue import EnqueueResult

    monkeypatch.setattr("serverpilot.worker.queue.enqueue_task", lambda *a, **k: EnqueueResult(ok=True, task_id="t-1"))
    monkeypatch.setattr("serverpilot.core.config.settings.celery_dispatch_enabled", True, raising=False)

    created = await client.post(
        f"{API}/management/jobs",
        json={"server_id": server["id"], "operation": "get_system_metrics", "params": {}},
        headers=admin,
    )
    job_id = created.json()["id"]
    await _age_job(job_id, status=JobStatus.QUEUED, attempt=1)

    async with session_scope() as db:
        job = await db.get(ExecutionJob, job_id)
        assert job is not None
        dispatcher = await execution_service.schedule_dispatch(db, job)
    assert dispatcher == "celery"
    job = (await client.get(f"{API}/management/jobs/{job_id}", headers=admin)).json()
    assert job["status"] == "dispatched"
    assert any("celery broker" in log["message"] for log in job["logs"])


async def test_dispatch_sees_the_commit_before_running(client, admin, server, agent, monkeypatch):
    """Regression: the in-process dispatcher opens its own connection.

    Before the fix, `schedule_dispatch` spawned the dispatch task while the caller's
    transaction was still open, so the task read the pre-approval row, returned early, and
    the job sat in `queued` until the recovery sweeper noticed it a minute later.
    """
    spawned: list[str] = []
    monkeypatch.setattr(execution_service, "spawn", lambda job_id: spawned.append(str(job_id)))

    created = await client.post(
        f"{API}/management/jobs",
        json={"server_id": server["id"], "operation": "restart_service",
              "params": {"name": "commit-order.service"}},
        headers=admin,
    )
    job_id = created.json()["id"]
    assert (await client.post(
        f"{API}/management/jobs/{job_id}/approve",
        json={"decision": "approved"},
        headers=admin,
    )).status_code == 200

    assert spawned == [job_id]
    # A brand-new session must already see the approval: that is what the dispatcher reads.
    async with session_scope() as db:
        job = await db.get(ExecutionJob, job_id)
        assert job is not None
        assert job.approved_at is not None
        assert job.status in {JobStatus.QUEUED, JobStatus.DISPATCHED}
