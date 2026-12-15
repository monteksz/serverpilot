"""Unified execution layer.

Everything that mutates a server - manual, scheduled or proposed by the AI - goes
through exactly one path:

    create_job -> (approval) -> dispatch -> transport.execute -> verify -> log/audit

Transport choice lives in serverpilot.transports.registry so callers never import
the agent or SSH implementations.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from serverpilot.core.config import settings
from serverpilot.core.security import utcnow
from serverpilot.db.session import session_scope
from serverpilot.models import ExecutionApproval, ExecutionJob, ExecutionLog, Server, User
from serverpilot.models.enums import (
    ApprovalDecision,
    JobStatus,
    TERMINAL_JOB_STATUSES,
    TransportKind,
)
from serverpilot.operations import OperationSpec, get_operation, validate_params
from serverpilot.transports.base import OperationResult
from serverpilot.transports.registry import NoTransportAvailable, select_transport

logger = logging.getLogger(__name__)

READ_OP_FOR_MUTATION = {
    "start_service": "get_service_status",
    "stop_service": "get_service_status",
    "restart_service": "get_service_status",
    "start_container": "get_docker_containers",
    "stop_container": "get_docker_containers",
    "restart_container": "get_docker_containers",
}


class ExecutionError(Exception):
    """Bad request from the caller (unknown operation, missing capability, duplicate)."""


class DuplicateJob(ExecutionError):
    def __init__(self, job: ExecutionJob) -> None:
        super().__init__("an equivalent job is already in flight")
        self.job = job


async def _log(
    db: AsyncSession,
    job: ExecutionJob,
    message: str,
    *,
    level: str = "info",
    detail: dict[str, Any] | None = None,
) -> None:
    db.add(
        ExecutionLog(
            job_id=job.id, level=level, message=message[:2000], detail=detail, created_at=utcnow()
        )
    )


async def find_duplicate(
    db: AsyncSession,
    *,
    server_id: uuid.UUID,
    operation: str,
    params: dict[str, Any],
    idempotency_key: str | None,
) -> ExecutionJob | None:
    """Do not stack a second copy of an operation that is still running or awaiting approval."""
    open_states = [
        JobStatus.QUEUED,
        JobStatus.AWAITING_APPROVAL,
        JobStatus.DISPATCHED,
        JobStatus.RUNNING,
    ]
    stmt = select(ExecutionJob).where(
        ExecutionJob.server_id == server_id,
        ExecutionJob.operation == operation,
        ExecutionJob.status.in_(open_states),
    )
    rows = (await db.execute(stmt)).scalars().all()
    for row in rows:
        if idempotency_key and row.idempotency_key == idempotency_key:
            return row
        if row.params == params:
            return row
    return None


async def create_job(
    db: AsyncSession,
    *,
    server: Server,
    operation: str,
    params: dict[str, Any] | None,
    user: User | None,
    idempotency_key: str | None = None,
    ai_initiated: bool = False,
    requires_approval_override: bool | None = None,
    approval_comment: str | None = None,
) -> ExecutionJob:
    spec: OperationSpec = get_operation(operation)
    clean_params = validate_params(operation, params)

    duplicate = await find_duplicate(
        db,
        server_id=server.id,
        operation=operation,
        params=clean_params,
        idempotency_key=idempotency_key,
    )
    if duplicate is not None:
        raise DuplicateJob(duplicate)

    requires_approval = (
        spec.requires_approval if requires_approval_override is None else requires_approval_override
    )
    if ai_initiated:
        # AI never gets a shortcut: its proposals always need a human decision.
        requires_approval = True

    now = utcnow()
    job = ExecutionJob(
        server_id=server.id,
        operation=operation,
        params=clean_params,
        status=JobStatus.AWAITING_APPROVAL if requires_approval else JobStatus.QUEUED,
        requires_approval=requires_approval,
        requested_by=user.id if user else None,
        requested_by_email=user.email if user else "system",
        idempotency_key=idempotency_key,
        timeout_seconds=spec.timeout_seconds or settings.default_operation_timeout_seconds,
        queued_at=now,
        created_at=now,
        updated_at=now,
        ai_initiated=ai_initiated,
    )
    db.add(job)
    await db.flush()
    await _log(
        db,
        job,
        f"job created for {operation} ({'approval required' if requires_approval else 'auto-dispatch'})",
        detail={"params": clean_params, "ai_initiated": ai_initiated},
    )
    return job


async def approve_job(
    db: AsyncSession,
    *,
    job: ExecutionJob,
    user: User,
    decision: ApprovalDecision,
    comment: str | None = None,
) -> ExecutionJob:
    if job.status is not JobStatus.AWAITING_APPROVAL:
        raise ExecutionError(f"job is {job.status}, not awaiting approval")
    now = utcnow()
    db.add(
        ExecutionApproval(
            job_id=job.id,
            user_id=user.id,
            user_email=user.email,
            decision=decision,
            comment=comment,
            created_at=now,
        )
    )
    job.approved_by = user.id
    job.approved_by_email = user.email
    job.approved_at = now
    if decision is ApprovalDecision.APPROVED:
        job.status = JobStatus.QUEUED
        await _log(db, job, f"approved by {user.email}")
    else:
        job.status = JobStatus.CANCELLED
        job.finished_at = now
        await _log(db, job, f"rejected by {user.email}", level="warning")
    await db.flush()
    return job


async def cancel_job(db: AsyncSession, *, job: ExecutionJob, user: User | None) -> ExecutionJob:
    if job.status in TERMINAL_JOB_STATUSES:
        raise ExecutionError(f"job already {job.status}")
    if job.status in {JobStatus.DISPATCHED, JobStatus.RUNNING}:
        raise ExecutionError(
            "job is already executing; it cannot be cancelled safely and will be verified instead"
        )
    job.status = JobStatus.CANCELLED
    job.finished_at = utcnow()
    await _log(db, job, f"cancelled by {user.email if user else 'system'}")
    await db.flush()
    return job


async def _create_read_job(
    db: AsyncSession, job: ExecutionJob, operation: str, params: dict[str, Any]
) -> uuid.UUID:
    read_job = ExecutionJob(
        server_id=job.server_id,
        operation=operation,
        params=params,
        status=JobStatus.DISPATCHED,
        requires_approval=False,
        requested_by_email="system:verification",
        timeout_seconds=30,
        queued_at=utcnow(),
        created_at=utcnow(),
        updated_at=utcnow(),
        transport=job.transport,
    )
    db.add(read_job)
    await db.flush()
    return read_job.id


async def verify_mutation(
    job: ExecutionJob, transport: Any, result: OperationResult
) -> tuple[bool | None, str | None]:
    """Read the remote state back so "succeeded" means observed, not assumed."""
    verify = getattr(transport, "verify", None)
    if callable(verify):
        try:
            ok, note = await verify(job.operation, job.params)
            if ok is not None:
                return ok, note
        except Exception as exc:  # verification must never mask a successful result
            logger.warning("verification failed for job %s: %s", job.id, exc)
    read_op = READ_OP_FOR_MUTATION.get(job.operation)
    if read_op is None:
        return None, None
    read_params: dict[str, Any] = {}
    if read_op == "get_service_status":
        read_params = {"name": job.params.get("name")}
    async with session_scope() as db:
        read_job_id = await _create_read_job(db, job, read_op, read_params)
    try:
        read_result = await transport.execute(read_op, read_params, timeout=30, job_id=read_job_id)
    except Exception as exc:
        return None, f"verification read failed: {exc}"
    async with session_scope() as db:
        read_job = await db.get(ExecutionJob, read_job_id)
        if read_job is not None and read_job.status not in TERMINAL_JOB_STATUSES:
            read_job.status = JobStatus.EXPIRED
            read_job.error = "verification read did not complete"
            read_job.finished_at = utcnow()
    if not read_result.ok:
        return None, f"verification read failed: {read_result.error}"
    data = read_result.data or {}
    if read_op == "get_service_status":
        active = data.get("is_active")
        expected = job.operation != "stop_service"
        return (bool(active) == expected), f"systemd ActiveState={data.get('active_state')}"
    containers = data.get("containers") or []
    target = job.params.get("id")
    for container in containers:
        if target in {container.get("container_id"), container.get("name")}:
            state = (container.get("state") or "").lower()
            expected_running = job.operation != "stop_container"
            ok = state in {"running", "restarting"} if expected_running else state in {"exited", "created"}
            return ok, f"container state={state}"
    return None, "container not present in the verification listing"


async def dispatch(job_id: uuid.UUID) -> None:
    """Background worker: pick a transport, run the operation, persist the outcome."""
    async with session_scope() as db:
        job = await db.get(ExecutionJob, job_id)
        if job is None or job.status not in {JobStatus.QUEUED, JobStatus.DISPATCHED}:
            return
        server = await db.get(Server, job.server_id)
        if server is None:
            job.status = JobStatus.FAILED
            job.error = "server no longer exists"
            job.finished_at = utcnow()
            return
        try:
            choice = await select_transport(job.server_id, job.operation)
        except NoTransportAvailable as exc:
            job.status = JobStatus.FAILED
            job.error = f"no transport available: {exc}"
            job.finished_at = utcnow()
            await _log(db, job, job.error, level="error")
            return
        job.transport = choice.kind
        job.status = JobStatus.DISPATCHED
        job.started_at = utcnow()
        job.lease_expires_at = utcnow() + timedelta(seconds=job.timeout_seconds)
        await _log(db, job, f"dispatched via {choice.kind}: {choice.reason}")
        transport = choice.transport
        operation = job.operation
        params = dict(job.params or {})
        timeout = job.timeout_seconds

    try:
        result = await transport.execute(operation, params, timeout=timeout, job_id=job_id)
    except Exception as exc:  # pragma: no cover - transport bug guard
        logger.exception("transport raised for job %s", job_id)
        result = OperationResult.failure(TransportKind.AGENT, f"transport error: {exc}", certain=False)

    verified: bool | None = None
    verification_note: str | None = None
    if result.ok and get_operation(operation).mutating:
        async with session_scope() as db:
            job = await db.get(ExecutionJob, job_id)
        if job is not None:
            try:
                verified, verification_note = await verify_mutation(job, transport, result)
            except Exception as exc:  # pragma: no cover
                logger.warning("verify_mutation failed: %s", exc)
                verification_note = f"verification error: {exc}"

    async with session_scope() as db:
        job = await db.get(ExecutionJob, job_id)
        if job is None:
            return
        finished = utcnow()
        job.finished_at = finished
        job.duration_ms = result.duration_ms or (
            int((finished - (job.started_at or finished)).total_seconds() * 1000)
        )
        job.result = result.data or None
        job.verified = verified
        job.verification_note = verification_note
        if result.ok:
            job.status = JobStatus.SUCCEEDED
            job.error = None
            await _log(db, job, "operation succeeded", detail={"verified": verified})
        elif not result.certain:
            job.status = JobStatus.UNCERTAIN
            job.error = result.error or "outcome could not be determined"
            await _log(
                db,
                job,
                "outcome uncertain - the change may or may not have been applied; "
                "verify manually before retrying",
                level="warning",
            )
        else:
            job.status = JobStatus.FAILED
            job.error = result.error
            await _log(db, job, f"operation failed: {result.error}", level="error")
        if verification_note:
            await _log(db, job, f"verification: {verification_note}")
        await db.flush()


async def schedule_dispatch(db: AsyncSession, job: ExecutionJob) -> str:
    """Hand a queued job to the configured dispatcher.

    With Celery enabled the job is published to the broker; if the broker refuses the
    message (Redis down or full under noeviction) the failure is written to the job log
    and the operation is dispatched in-process instead, so a monitoring platform never
    loses a user's approved action because a queue was unavailable.
    """
    if settings.celery_dispatch_enabled:
        from serverpilot.worker.queue import enqueue_task

        result = enqueue_task("serverpilot.dispatch_job", str(job.id))
        if result.ok:
            # The broker accepted the message, so an executor may already be running it.
            # Marking the job DISPATCHED here is what keeps `queued` meaning "nothing has
            # received this job yet" - the property startup recovery relies on.
            job.status = JobStatus.DISPATCHED
            job.queued_at = job.queued_at or utcnow()
            await _log(
                db,
                job,
                f"queued on the celery broker (task {result.task_id})",
                detail={"dispatcher": "celery", "task_id": result.task_id},
            )
            await db.commit()
            return "celery"
        await _log(
            db,
            job,
            f"celery enqueue failed ({result.error}); falling back to in-process dispatch",
            level="warning",
            detail={"dispatcher": "in-process", "queue_error": result.error},
        )
        await db.commit()
    # The dispatcher runs in its own session/connection: the approval must be visible to it,
    # otherwise `dispatch()` reads the pre-approval row, returns early, and the job sits in
    # `queued` until the recovery sweeper picks it up a minute later. Committing here is safe
    # because the caller only writes its HTTP response afterwards.
    await db.commit()
    spawn(job.id)
    return "in-process"


_background_tasks: set[asyncio.Task[None]] = set()


def spawn(job_id: uuid.UUID) -> None:
    """Schedule dispatch on the running event loop (fire and forget, logged)."""

    async def _runner() -> None:
        try:
            await dispatch(job_id)
        except Exception:  # pragma: no cover
            logger.exception("dispatch task crashed for job %s", job_id)

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:  # pragma: no cover - no loop (unit tests calling directly)
        return
    task = loop.create_task(_runner())
    # Keep a strong reference: the event loop only holds weak references to tasks, so a
    # fire-and-forget task can otherwise be garbage collected while it is still running.
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)


async def cancel_background_tasks() -> None:
    """Cancel in-flight in-process dispatch tasks and wait until they have stopped.

    Used by the test harness between tests, so that a dispatch task from one test cannot
    keep a database connection or lock alive into the next one.
    """
    pending = [task for task in _background_tasks if not task.done()]
    for task in pending:
        task.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


async def recover_unclaimed_jobs(
    db: AsyncSession,
    *,
    older_than_seconds: int = 60,
    max_attempts: int = 3,
) -> list[uuid.UUID]:
    """Return the ids of jobs that no executor ever received, re-queued for dispatch.

    A job sits in QUEUED only between "approved" and "handed to a dispatcher". If the
    process dies in that window the job would stay there forever, because the in-process
    dispatcher lives in that same process. QUEUED provably means *no* executor has the
    job, so re-spawning it cannot run a mutation twice - unlike DISPATCHED/RUNNING jobs,
    which `reclaim_stale_jobs` marks UNCERTAIN and leaves for a human to verify through
    `POST /management/jobs/{id}/verify`.

    Jobs past `expires_at` are expired rather than resurrected, and `attempt` caps how
    often recovery may retry one job. The caller spawns the returned ids *after* its
    transaction commits (`session_scope` exit), so a rollback leaves nothing running.
    """
    now = utcnow()
    cutoff = now - timedelta(seconds=older_than_seconds)
    rows = (
        await db.execute(
            select(ExecutionJob).where(
                ExecutionJob.status == JobStatus.QUEUED,
                ExecutionJob.created_at < cutoff,
                ExecutionJob.attempt <= max_attempts,
                or_(
                    ExecutionJob.requires_approval.is_(False),
                    ExecutionJob.approved_at.is_not(None),
                ),
            )
        )
    ).scalars().all()

    recovered: list[uuid.UUID] = []
    for job in rows:
        if job.expires_at is not None and job.expires_at < now:
            job.status = JobStatus.EXPIRED
            job.error = "expired before any executor picked it up"
            job.finished_at = now
            await _log(db, job, "expired during recovery: never dispatched", level="warning")
            continue
        job.attempt += 1
        await _log(
            db,
            job,
            f"recovered unclaimed job (attempt {job.attempt}) and re-queued for dispatch",
            level="warning",
            detail={"reason": "queued_but_never_dispatched", "attempt": job.attempt},
        )
        recovered.append(job.id)

    await db.flush()
    return recovered


async def reclaim_stale_jobs(db: AsyncSession, *, lease_grace_seconds: int = 30) -> int:
    """Jobs whose dispatch died mid-flight are marked UNCERTAIN, never retried blindly."""
    now = utcnow()
    rows = (
        await db.execute(
            select(ExecutionJob).where(
                ExecutionJob.status.in_([JobStatus.DISPATCHED, JobStatus.RUNNING]),
                or_(
                    ExecutionJob.lease_expires_at.is_(None),
                    ExecutionJob.lease_expires_at < now - timedelta(seconds=lease_grace_seconds),
                ),
            )
        )
    ).scalars().all()
    for job in rows:
        if get_operation(job.operation).mutating:
            job.status = JobStatus.UNCERTAIN
            job.error = "lease expired while executing; outcome must be verified before retry"
        else:
            job.status = JobStatus.EXPIRED
            job.error = "lease expired before the transport returned a result"
        job.finished_at = now
        await _log(db, job, f"lease reclaimed by scheduler -> {job.status}", level="warning")
    await db.flush()
    return len(rows)


async def expire_pending_approvals(db: AsyncSession, *, hours: int = 24) -> int:
    cutoff = utcnow() - timedelta(hours=hours)
    rows = (
        await db.execute(
            select(ExecutionJob).where(
                and_(
                    ExecutionJob.status == JobStatus.AWAITING_APPROVAL,
                    ExecutionJob.created_at < cutoff,
                )
            )
        )
    ).scalars().all()
    for job in rows:
        job.status = JobStatus.EXPIRED
        job.error = "approval window expired"
        job.finished_at = utcnow()
        await _log(db, job, "approval expired without a decision", level="warning")
    await db.flush()
    return len(rows)


async def run_operation_now(
    server: Server,
    operation: str,
    params: dict[str, Any] | None = None,
    *,
    timeout: int | None = None,
) -> OperationResult:
    """Read-only convenience used by collectors (SSH polling, health checks)."""
    choice = await select_transport(server.id, operation)
    spec = get_operation(operation)
    return await choice.transport.execute(
        operation, validate_params(operation, params), timeout=timeout or spec.timeout_seconds
    )


async def run_read(
    server_id: uuid.UUID,
    operation: str,
    params: dict[str, Any] | None = None,
    *,
    timeout: int | None = None,
) -> tuple[OperationResult, TransportKind]:
    """Run a read-only catalog operation through whichever transport is available.

    Agent transport is pull-based, so a lightweight job row is created for it; SSH
    runs inline. Read operations never require approval because they mutate nothing.
    """
    spec = get_operation(operation)
    if spec.mutating:
        raise ExecutionError(f"'{operation}' mutates state; use the job/approval flow")
    choice = await select_transport(server_id, spec)
    clean = validate_params(operation, params)
    effective_timeout = timeout or spec.timeout_seconds
    job_id: uuid.UUID | None = None
    if choice.kind is TransportKind.AGENT:
        async with session_scope() as db:
            read_job = ExecutionJob(
                server_id=server_id,
                operation=operation,
                params=clean,
                status=JobStatus.DISPATCHED,
                requires_approval=False,
                requested_by_email="system:read",
                timeout_seconds=effective_timeout,
                transport=TransportKind.AGENT,
                queued_at=utcnow(),
                created_at=utcnow(),
                updated_at=utcnow(),
            )
            db.add(read_job)
            await db.flush()
            job_id = read_job.id
    result = await choice.transport.execute(
        operation, clean, timeout=effective_timeout, job_id=job_id
    )
    if job_id is not None:
        async with session_scope() as db:
            read_job = await db.get(ExecutionJob, job_id)
            if read_job is not None and read_job.status not in TERMINAL_JOB_STATUSES:
                read_job.status = JobStatus.SUCCEEDED if result.ok else JobStatus.FAILED
                read_job.error = result.error
                read_job.result = result.data or None
                read_job.finished_at = utcnow()
    return result, choice.kind
