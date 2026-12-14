"""Agent-facing endpoints (enroll, heartbeat, telemetry, task pull) plus admin views.

Agents authenticate with X-Agent-Id / X-Agent-Secret. The transport is pull-based:
the agent dials out, which keeps managed VPS hosts free of inbound management ports.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta

from fastapi import Depends, APIRouter, HTTPException, Request, status
from sqlalchemy import select

from serverpilot.api.deps import (
    CurrentAgent,
    CurrentUser,
    DbSession,
    mark_agent_online,
    require_permission,
)
from serverpilot.core.config import settings
from serverpilot.models import User
from serverpilot.core.rbac import Permission
from serverpilot.core.security import hash_agent_secret, new_agent_credentials, utcnow
from serverpilot.db.retry import retry_transient
from serverpilot.models import (
    Agent,
    AgentEnrollment,
    AgentHeartbeat,
    ExecutionJob,
    Server,
)
from serverpilot.models.enums import AgentStatus, JobStatus, MetricSource, ServerStatus
from serverpilot.schemas.servers import (
    AgentEnrollRequest,
    AgentEnrollResponse,
    AgentOut,
    AgentTaskOut,
    AgentTaskResult,
    HeartbeatRequest,
    TelemetryRequest,
)
from serverpilot.services import metrics as metrics_service
from serverpilot.services import alerts as alerts_service
from serverpilot.services.audit import record_audit

router = APIRouter(prefix="/agents", tags=["agents"])

TASK_POLL_INTERVAL = 0.5


@router.post("/enroll", response_model=AgentEnrollResponse, status_code=status.HTTP_201_CREATED)
async def enroll(payload: AgentEnrollRequest, db: DbSession, request: Request) -> AgentEnrollResponse:
    """Exchange a single-use enrollment token for long-lived agent credentials."""
    token_hash = hash_agent_secret(payload.enrollment_token)
    enrollment = (
        await db.execute(
            select(AgentEnrollment).where(AgentEnrollment.token_hash == token_hash)
        )
    ).scalar_one_or_none()
    if enrollment is None:
        raise HTTPException(
            status_code=401,
            detail={"code": "invalid_enrollment", "message": "enrollment token is not valid"},
        )
    now = utcnow()
    expires_at = enrollment.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=now.tzinfo)
    if enrollment.used_at is not None:
        raise HTTPException(
            status_code=409,
            detail={"code": "enrollment_used", "message": "enrollment token already used"},
        )
    if expires_at < now:
        raise HTTPException(
            status_code=410,
            detail={"code": "enrollment_expired", "message": "enrollment token expired"},
        )
    server = await db.get(Server, enrollment.server_id)
    if server is None:
        raise HTTPException(
            status_code=410, detail={"code": "server_missing", "message": "server was deleted"}
        )
    existing = (
        await db.execute(select(Agent).where(Agent.server_id == server.id))
    ).scalar_one_or_none()

    secret, secret_hash = new_agent_credentials()
    if existing is not None and existing.revoked_at is None and existing.enabled:
        raise HTTPException(
            status_code=409,
            detail={"code": "agent_exists", "message": "this server already has an active agent"},
        )
    if existing is not None:
        # Re-enrollment after revoke: rotate credentials on the existing record so the
        # server keeps its history, and clear the revocation.
        agent = existing
        agent.secret_hash = secret_hash
        agent.name = payload.agent_name
        agent.status = AgentStatus.PENDING
        agent.version = payload.version
        agent.platform = payload.platform
        agent.collectors = payload.collectors
        agent.capabilities = payload.capabilities
        agent.enabled = True
        agent.revoked_at = None
        agent.enrolled_at = now
        agent.last_heartbeat_at = None
        agent.updated_at = now
        await db.flush()
    else:
        agent = Agent(
            server_id=server.id,
            name=payload.agent_name,
            secret_hash=secret_hash,
            status=AgentStatus.PENDING,
            version=payload.version,
            platform=payload.platform,
            collectors=payload.collectors,
            capabilities=payload.capabilities,
            enabled=True,
            enrolled_at=now,
            created_at=now,
            updated_at=now,
        )
        db.add(agent)
        await db.flush()
    enrollment.used_at = now
    enrollment.used_by_agent_id = agent.id
    server.last_error = None
    await record_audit(
        db,
        action="agent.enrolled",
        user=None,
        resource_type="agent",
        resource_id=agent.id,
        detail={"server_id": str(server.id), "hostname": payload.hostname, "platform": payload.platform},
        request=request,
    )
    await db.commit()
    return AgentEnrollResponse(
        agent_id=agent.id,
        server_id=server.id,
        agent_secret=secret,
        heartbeat_interval=20,
        collection_interval=30,
        enabled_collectors=payload.collectors or [],
    )


@router.post("/heartbeat", response_model=dict)
async def heartbeat(
    payload: HeartbeatRequest, identity: CurrentAgent, db: DbSession
) -> dict:
    agent_id = identity.agent.id
    server_id = identity.server.id

    async def _write() -> None:
        # Re-read inside the closure: a transient error rolls the session back, which expires
        # every ORM instance the dependency handed us.
        agent = await db.get(Agent, agent_id)
        server = await db.get(Server, server_id)
        if agent is None or server is None:  # pragma: no cover - deleted mid-flight
            raise LookupError("agent or server disappeared")
        mark_agent_online(agent)
        if payload.agent_version:
            agent.version = payload.agent_version
        # Only write the server row when it actually changes. Heartbeats arrive every ~20s;
        # updating both rows on every beat was the write pattern that deadlocked against
        # concurrent telemetry ingestion on a real host.
        if server.status is not ServerStatus.ONLINE or server.last_seen_at is None:
            server.status = ServerStatus.ONLINE
        server.last_seen_at = utcnow()
        db.add(
            AgentHeartbeat(
                agent_id=agent.id,
                agent_version=payload.agent_version or agent.version,
                payload={
                    "uptime_seconds": payload.uptime_seconds,
                    "load1": payload.load1,
                    **payload.metrics,
                },
                created_at=utcnow(),
            )
        )
        await db.commit()

    await retry_transient(_write, session=db)
    return {
        "ok": True,
        "server_time": utcnow().isoformat(),
        "collection_interval": 30,
        "heartbeat_interval": 20,
        "pending_tasks": False,
    }


@router.post("/telemetry", response_model=dict)
async def telemetry(
    payload: TelemetryRequest, identity: CurrentAgent, db: DbSession
) -> dict:
    agent_id = identity.agent.id
    server_id = identity.server.id
    now = utcnow()

    async def _store() -> tuple[object, dict[str, int]]:
        # Fresh rows per attempt: the retry helper rolls back on a deadlock, expiring the
        # instances the dependency loaded.
        agent = await db.get(Agent, agent_id)
        server = await db.get(Server, server_id)
        if agent is None or server is None:  # pragma: no cover - deleted mid-flight
            raise LookupError("agent or server disappeared")
        mark_agent_online(agent)
        agent.last_telemetry_at = now
        sample_row = await metrics_service.ingest_metrics(
            db,
            server,
            payload.metrics,
            source=MetricSource.AGENT,
            collected_at=payload.collected_at or now,
        )
        stored = {"processes": 0, "services": 0, "containers": 0}
        if payload.processes is not None:
            stored["processes"] = await metrics_service.replace_process_snapshot(
                db, server.id, sample_row.ts, payload.processes
            )
        if payload.services is not None:
            stored["services"] = await metrics_service.replace_service_snapshot(
                db, server.id, sample_row.ts, payload.services
            )
        if payload.docker is not None:
            stored["containers"] = await metrics_service.upsert_docker_containers(
                db, server.id, sample_row.ts, payload.docker
            )
        await db.commit()
        return sample_row, stored

    sample, counts = await retry_transient(_store, session=db)
    agent = await db.get(Agent, agent_id)
    server = await db.get(Server, server_id)
    # Alert evaluation runs in its own transaction so a slow notification never
    # holds locks on the telemetry rows.
    fired = 0
    try:
        fired = len(await alerts_service.evaluate_metrics(db, server, sample))
        await db.commit()
    except Exception:  # pragma: no cover - alerts must not fail ingestion
        await db.rollback()
    return {
        "ok": True,
        "sample_id": str(sample.id),
        "stored": counts,
        "alerts_fired": fired,
        "server_time": now.isoformat(),
    }


async def _claim_job(server_id: uuid.UUID) -> dict | None:
    """Claim one dispatched job in a short-lived transaction.

    The surrounding long-poll must not hold a database connection while it waits,
    otherwise a fleet of idle agents would exhaust the connection pool.
    """
    from serverpilot.db.session import session_scope

    async with session_scope() as db:
        job = (
            await db.execute(
                select(ExecutionJob)
                .where(
                    ExecutionJob.server_id == server_id,
                    ExecutionJob.status == JobStatus.DISPATCHED,
                )
                .order_by(ExecutionJob.created_at.asc())
                .limit(1)
                .with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()
        if job is None:
            return None
        now = utcnow()
        job.status = JobStatus.RUNNING
        job.started_at = now
        job.lease_expires_at = now + timedelta(seconds=job.timeout_seconds)
        await db.flush()
        return {
            "job_id": job.id,
            "operation": job.operation,
            "params": job.params or {},
            "timeout_seconds": job.timeout_seconds,
            "lease_expires_at": job.lease_expires_at,
        }


@router.get("/tasks/next", response_model=AgentTaskOut | None)
async def next_task(identity: CurrentAgent, db: DbSession) -> AgentTaskOut | None:
    """Long-poll for one management task. Returns null when idle."""
    deadline = utcnow() + timedelta(seconds=settings.agent_long_poll_seconds)
    mark_agent_online(identity.agent)
    while utcnow() < deadline:
        claimed = await _claim_job(identity.server_id)
        if claimed is not None:
            return AgentTaskOut(**claimed)
        await asyncio.sleep(TASK_POLL_INTERVAL)
    return None


@router.post("/tasks/{job_id}/result", response_model=dict)
async def submit_task_result(
    job_id: uuid.UUID, payload: AgentTaskResult, identity: CurrentAgent, db: DbSession
) -> dict:
    job = await db.get(ExecutionJob, job_id)
    if job is None or job.server_id != identity.server_id:
        raise HTTPException(
            status_code=404, detail={"code": "not_found", "message": "task not found for this agent"}
        )
    if job.status in {JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED}:
        raise HTTPException(
            status_code=409,
            detail={"code": "already_finished", "message": f"task already {job.status.value}"},
        )
    now = utcnow()
    job.status = JobStatus.SUCCEEDED if payload.status == "succeeded" else JobStatus.FAILED
    job.result = payload.result
    job.error = payload.error
    job.duration_ms = payload.duration_ms or (
        int((now - job.started_at).total_seconds() * 1000) if job.started_at else None
    )
    job.finished_at = now
    await db.commit()
    return {"ok": True, "job_id": str(job.id), "status": job.status.value}


@router.get("/{agent_id}", response_model=AgentOut)
async def get_agent(
    agent_id: uuid.UUID,
    db: DbSession,
    _: User = Depends(require_permission(Permission.SERVER_READ)),
) -> AgentOut:
    agent = await db.get(Agent, agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "agent not found"})
    return AgentOut.model_validate(agent)


@router.get("/{agent_id}/status", response_model=dict)
async def agent_status(
    agent_id: uuid.UUID,
    db: DbSession,
    _: User = Depends(require_permission(Permission.SERVER_READ)),
) -> dict:
    agent = await db.get(Agent, agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "agent not found"})
    heartbeat_age = (
        (utcnow() - agent.last_heartbeat_at).total_seconds() if agent.last_heartbeat_at else None
    )
    from serverpilot.transports.registry import agent_is_online

    return {
        "agent_id": str(agent.id),
        "server_id": str(agent.server_id),
        "status": agent.status.value,
        "online": agent_is_online(agent),
        "heartbeat_age_seconds": heartbeat_age,
        "version": agent.version,
        "platform": agent.platform,
        "capabilities": agent.capabilities,
        "collectors": agent.collectors,
    }


@router.delete("/{agent_id}", status_code=204, response_model=None)
async def revoke_agent(
    agent_id: uuid.UUID,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.SERVER_WRITE)),
) -> None:
    agent = await db.get(Agent, agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "agent not found"})
    agent.revoked_at = utcnow()
    agent.enabled = False
    agent.status = AgentStatus.DISABLED
    agent.secret_hash = hash_agent_secret(uuid.uuid4().hex)  # invalidate existing secret
    await record_audit(
        db,
        action="agent.revoke",
        user=user,
        resource_type="agent",
        resource_id=agent.id,
        detail={"server_id": str(agent.server_id)},
        request=request,
    )
    await db.commit()
    return None
