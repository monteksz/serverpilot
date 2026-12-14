"""Management jobs: the only way to mutate a server from the API."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import Depends, APIRouter, HTTPException, Query, Request, status
from sqlalchemy import desc, select
from sqlalchemy.orm import selectinload

from serverpilot.api.deps import CurrentUser, DbSession, PageQuery, require_permission
from serverpilot.core.rbac import Permission, has_permission
from serverpilot.models import ExecutionJob, ExecutionLog, Server, User
from serverpilot.models.enums import ApprovalDecision, JobStatus
from serverpilot.operations import CATALOG, get_operation
from serverpilot.schemas.common import Page
from serverpilot.schemas.execution import JobApprove, JobCreate, JobDetail, JobOut
from serverpilot.services import execution as execution_service
from serverpilot.services.audit import record_audit
from serverpilot.transports.registry import NoTransportAvailable, select_transport

router = APIRouter(prefix="/management", tags=["management"])


async def reload_job(db, job: ExecutionJob) -> ExecutionJob:
    """Re-select a job with relationships loaded (lazy loads are illegal in async)."""
    return (
        await db.execute(
            select(ExecutionJob)
            .options(selectinload(ExecutionJob.approvals), selectinload(ExecutionJob.logs))
            .where(ExecutionJob.id == job.id)
        )
    ).scalar_one()


def job_out(job: ExecutionJob, server_name: str | None = None) -> JobOut:
    return JobOut(
        id=job.id,
        server_id=job.server_id,
        server_name=server_name,
        operation=job.operation,
        params=job.params or {},
        transport=job.transport,
        status=job.status,
        requires_approval=job.requires_approval,
        requested_by_email=job.requested_by_email,
        approved_by_email=job.approved_by_email,
        approved_at=job.approved_at,
        idempotency_key=job.idempotency_key,
        result=job.result,
        error=job.error,
        attempt=job.attempt,
        timeout_seconds=job.timeout_seconds,
        queued_at=job.queued_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        duration_ms=job.duration_ms,
        verified=job.verified,
        verification_note=job.verification_note,
        ai_initiated=job.ai_initiated,
        created_at=job.created_at,
        approvals=[
            {
                "id": a.id,
                "user_email": a.user_email,
                "decision": a.decision,
                "comment": a.comment,
                "created_at": a.created_at,
            }
            for a in (job.approvals or [])
        ],
    )


@router.get("/operations", response_model=list[dict])
async def list_operations(_: User = Depends(require_permission(Permission.MANAGEMENT_READ))) -> list[dict]:
    return [
        {
            "name": spec.name,
            "description": spec.description,
            "mutating": spec.mutating,
            "requires_approval": spec.requires_approval,
            "transports": sorted(t.value for t in spec.transports),
            "timeout_seconds": spec.timeout_seconds,
            "params_schema": spec.params_model.model_json_schema(),
        }
        for spec in CATALOG.values()
    ]


@router.post("/jobs", response_model=JobOut, status_code=status.HTTP_201_CREATED)
async def create_job(
    payload: JobCreate,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.MANAGEMENT_EXECUTE)),
) -> JobOut:
    server = await db.get(Server, payload.server_id)
    if server is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "server not found"})
    spec = get_operation(payload.operation)
    if not has_permission(user.role.value, spec.permission):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "forbidden",
                "message": f"role '{user.role.value}' cannot execute '{spec.name}'",
            },
        )
    try:
        choice = await select_transport(server.id, spec)
    except NoTransportAvailable as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "no_transport", "message": f"cannot reach server: {exc}"},
        ) from exc
    capabilities = await choice.transport.capabilities()
    if spec.name not in capabilities:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "unsupported_operation",
                "message": f"{choice.kind.value} transport cannot perform '{spec.name}' here",
            },
        )
    try:
        job = await execution_service.create_job(
            db,
            server=server,
            operation=payload.operation,
            params=payload.params,
            user=user,
            idempotency_key=payload.idempotency_key,
        )
    except execution_service.DuplicateJob as dup:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "duplicate_job",
                "message": "an equivalent job is already queued or running",
                "detail": {"job_id": str(dup.job.id), "status": dup.job.status.value},
            },
        ) from dup
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "invalid_params", "message": str(exc)}
        ) from exc

    approve_now = payload.approve_immediately and not job.requires_approval
    await record_audit(
        db,
        action="management.job.create",
        user=user,
        resource_type="execution_job",
        resource_id=job.id,
        detail={
            "operation": job.operation,
            "params": job.params,
            "transport": choice.kind.value,
            "requires_approval": job.requires_approval,
        },
        request=request,
    )
    await db.commit()
    job = await reload_job(db, job)
    if not job.requires_approval or approve_now:
        await execution_service.schedule_dispatch(db, job)
    return job_out(job, server.name)


@router.get("/jobs", response_model=Page[JobOut])
async def list_jobs(
    db: DbSession,
    page: PageQuery,
    _: User = Depends(require_permission(Permission.MANAGEMENT_READ)),
    server_id: uuid.UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    operation: str | None = Query(default=None),
) -> Page[JobOut]:
    stmt = select(ExecutionJob).options(selectinload(ExecutionJob.approvals))
    if server_id:
        stmt = stmt.where(ExecutionJob.server_id == server_id)
    if status_filter:
        stmt = stmt.where(ExecutionJob.status == JobStatus(status_filter))
    if operation:
        stmt = stmt.where(ExecutionJob.operation == operation)
    total = len((await db.execute(stmt)).scalars().all())
    rows = (
        await db.execute(
            stmt.order_by(desc(ExecutionJob.created_at)).limit(page.limit).offset(page.offset)
        )
    ).scalars().all()
    names = {
        s.id: s.name for s in (await db.execute(select(Server))).scalars().all()
    }
    return Page[JobOut](
        items=[job_out(job, names.get(job.server_id)) for job in rows],
        total=total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get("/jobs/{job_id}", response_model=JobDetail)
async def get_job(
    job_id: uuid.UUID,
    db: DbSession,
    _: User = Depends(require_permission(Permission.MANAGEMENT_READ)),
) -> JobDetail:
    job = (
        await db.execute(
            select(ExecutionJob)
            .options(selectinload(ExecutionJob.approvals), selectinload(ExecutionJob.logs))
            .where(ExecutionJob.id == job_id)
        )
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "job not found"})
    server = await db.get(Server, job.server_id)
    base = job_out(job, server.name if server else None)
    logs = (
        await db.execute(
            select(ExecutionLog)
            .where(ExecutionLog.job_id == job.id)
            .order_by(ExecutionLog.created_at.asc())
            .limit(500)
        )
    ).scalars().all()
    return JobDetail(
        **base.model_dump(),
        logs=[
            {"id": log.id, "level": log.level, "message": log.message, "created_at": log.created_at}
            for log in logs
        ],
    )


@router.post("/jobs/{job_id}/approve", response_model=JobOut)
async def approve_job(
    job_id: uuid.UUID,
    payload: JobApprove,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.MANAGEMENT_APPROVE)),
) -> JobOut:
    job = await db.get(ExecutionJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "job not found"})
    try:
        job = await execution_service.approve_job(
            db, job=job, user=user, decision=payload.decision, comment=payload.comment
        )
    except execution_service.ExecutionError as exc:
        raise HTTPException(status_code=409, detail={"code": "invalid_state", "message": str(exc)}) from exc
    await record_audit(
        db,
        action=f"management.job.{payload.decision.value}",
        user=user,
        resource_type="execution_job",
        resource_id=job.id,
        detail={"operation": job.operation, "comment": payload.comment},
        request=request,
    )
    await db.commit()
    job = await reload_job(db, job)
    if payload.decision is ApprovalDecision.APPROVED:
        await execution_service.schedule_dispatch(db, job)
    server = await db.get(Server, job.server_id)
    return job_out(job, server.name if server else None)


@router.post("/jobs/{job_id}/cancel", response_model=JobOut)
async def cancel_job(
    job_id: uuid.UUID,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.MANAGEMENT_EXECUTE)),
) -> JobOut:
    job = await db.get(ExecutionJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "job not found"})
    try:
        job = await execution_service.cancel_job(db, job=job, user=user)
    except execution_service.ExecutionError as exc:
        raise HTTPException(status_code=409, detail={"code": "invalid_state", "message": str(exc)}) from exc
    await record_audit(
        db,
        action="management.job.cancel",
        user=user,
        resource_type="execution_job",
        resource_id=job.id,
        request=request,
    )
    await db.commit()
    job = await reload_job(db, job)
    server = await db.get(Server, job.server_id)
    return job_out(job, server.name if server else None)


@router.post("/jobs/{job_id}/verify", response_model=JobOut)
async def verify_job(
    job_id: uuid.UUID,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.MANAGEMENT_READ)),
) -> JobOut:
    """Re-check the remote state of a finished/uncertain job (never re-executes it)."""
    job = await db.get(ExecutionJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "job not found"})
    spec = get_operation(job.operation)
    if not spec.mutating:
        raise HTTPException(
            status_code=400,
            detail={"code": "not_verifiable", "message": "only mutating jobs can be verified"},
        )
    try:
        choice = await select_transport(job.server_id, spec)
    except NoTransportAvailable as exc:
        raise HTTPException(status_code=503, detail={"code": "no_transport", "message": str(exc)}) from exc
    ok, note = await execution_service.verify_mutation(job, choice.transport, None)  # type: ignore[arg-type]
    job.verified = ok
    job.verification_note = note
    db.add(
        ExecutionLog(
            job_id=job.id,
            level="info",
            message=f"manual verification: {note}",
            created_at=datetime.now(UTC),
        )
    )
    await record_audit(
        db,
        action="management.job.verify",
        user=user,
        resource_type="execution_job",
        resource_id=job.id,
        detail={"verified": ok, "note": note},
        request=request,
    )
    await db.commit()
    job = await reload_job(db, job)
    server = await db.get(Server, job.server_id)
    return job_out(job, server.name if server else None)
