"""Overview, history, processes and services endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import Depends, APIRouter, HTTPException, Query
from sqlalchemy import desc, func, select
from sqlalchemy.orm import selectinload

from serverpilot.api.deps import CurrentUser, DbSession, require_permission
from serverpilot.models import User
from serverpilot.core.rbac import Permission
from serverpilot.core.security import utcnow
from serverpilot.models import (
    Alert,
    DockerContainer,
    ExecutionJob,
    ProcessSnapshot,
    Server,
    ServiceSnapshot,
)
from serverpilot.models.enums import AlertStatus, JobStatus, ServerStatus
from serverpilot.schemas.monitoring import (
    ContainerOut,
    HistoryRange,
    HistorySeries,
    OverviewResponse,
    OverviewServer,
    ProcessOut,
    ServiceOut,
)
from serverpilot.services import metrics as metrics_service
from serverpilot.services.alerts import active_counts
from serverpilot.transports.registry import NoTransportAvailable, agent_is_online, select_transport, ssh_configured

router = APIRouter(prefix="/monitoring", tags=["monitoring"])


@router.get("/overview", response_model=OverviewResponse)
async def overview(
    db: DbSession,
    _: User = Depends(require_permission(Permission.METRICS_READ)),
) -> OverviewResponse:
    servers = (
        await db.execute(
            select(Server).options(selectinload(Server.agent)).order_by(Server.name.asc())
        )
    ).scalars().all()
    rows: list[OverviewServer] = []
    cpu_values: list[float] = []
    mem_values: list[float] = []
    disk_values: list[float] = []
    online = offline = degraded = 0
    for server in servers:
        latest = await metrics_service.latest_metrics(db, server.id)
        stale = (
            server.last_seen_at is None
            or (utcnow() - server.last_seen_at).total_seconds() > 90
        )
        status_label = server.status.value
        if server.status is ServerStatus.ONLINE and stale:
            status_label = ServerStatus.DEGRADED.value
            degraded += 1
        elif server.status is ServerStatus.ONLINE:
            online += 1
        elif server.status is ServerStatus.OFFLINE:
            offline += 1
        if latest is not None:
            if latest.cpu_percent is not None:
                cpu_values.append(latest.cpu_percent)
            if latest.memory_percent is not None:
                mem_values.append(latest.memory_percent)
            if latest.disk_percent is not None:
                disk_values.append(latest.disk_percent)
        rows.append(
            OverviewServer(
                id=server.id,
                name=server.name,
                hostname=server.hostname,
                status=status_label,
                group_name=server.group_name,
                agent_status=server.agent.status.value if server.agent else None,
                cpu_percent=latest.cpu_percent if latest else None,
                memory_percent=latest.memory_percent if latest else None,
                disk_percent=latest.disk_percent if latest else None,
                load1=latest.load1 if latest else None,
                last_seen_at=server.last_seen_at,
            )
        )
    alerts_total, alerts_critical = await active_counts(db)
    recent_alerts = (
        await db.execute(
            select(Alert).where(Alert.status != AlertStatus.RESOLVED).order_by(desc(Alert.started_at)).limit(8)
        )
    ).scalars().all()
    server_names = {s.id: s.name for s in servers}
    recent_executions = (
        await db.execute(select(ExecutionJob).order_by(desc(ExecutionJob.created_at)).limit(8))
    ).scalars().all()

    def avg(values: list[float]) -> float | None:
        return round(sum(values) / len(values), 2) if values else None

    return OverviewResponse(
        total_servers=len(servers),
        online_servers=online,
        offline_servers=offline,
        degraded_servers=degraded,
        cpu_average=avg(cpu_values),
        memory_average=avg(mem_values),
        disk_average=avg(disk_values),
        active_alerts=alerts_total,
        critical_alerts=alerts_critical,
        servers=rows,
        recent_alerts=[
            {
                "id": str(a.id),
                "title": a.title,
                "severity": a.severity.value,
                "status": a.status.value,
                "started_at": a.started_at.isoformat(),
                "server": server_names.get(a.server_id) if a.server_id else None,
            }
            for a in recent_alerts
        ],
        recent_executions=[
            {
                "id": str(j.id),
                "operation": j.operation,
                "status": j.status.value,
                "server": server_names.get(j.server_id),
                "requested_by": j.requested_by_email,
                "created_at": j.created_at.isoformat(),
            }
            for j in recent_executions
        ],
        generated_at=utcnow(),
    )


@router.get("/history", response_model=HistorySeries)
async def history(
    db: DbSession,
    server_id: uuid.UUID,
    range: str = Query(default="1h", pattern="^(1h|6h|24h|7d|30d|custom)$"),
    start: datetime | None = Query(default=None),
    end: datetime | None = Query(default=None),
    interval: str | None = Query(default=None, pattern="^(raw|1m|5m|15m|1h|1d)$"),
    limit: int = Query(default=600, ge=1, le=5000),
    _: User = Depends(require_permission(Permission.METRICS_READ)),
) -> HistorySeries:
    server = await db.get(Server, server_id)
    if server is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "server not found"})
    if range == "custom" and (start is None or end is None):
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_range", "message": "custom range requires start and end"},
        )
    range_start, range_end, default_interval = metrics_service.resolve_range(range, start, end)
    points, summary = await metrics_service.history(
        db,
        server_id=server.id,
        start=range_start,
        end=range_end,
        interval=interval or default_interval,
        limit=limit,
    )
    return HistorySeries(
        server_id=server.id,
        start=range_start,
        end=range_end,
        interval=interval or default_interval,
        points=points,
        summary=summary,
    )


@router.get("/processes", response_model=list[ProcessOut])
async def processes(
    db: DbSession,
    server_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=500),
    search: str | None = Query(default=None),
    _: User = Depends(require_permission(Permission.METRICS_READ)),
) -> list[ProcessOut]:
    # Only the newest snapshot for this server: a fresh collection replaces the view.
    latest_ts = (
        select(func.max(ProcessSnapshot.ts))
        .where(ProcessSnapshot.server_id == server_id)
        .scalar_subquery()
    )
    stmt = select(ProcessSnapshot).where(
        ProcessSnapshot.server_id == server_id, ProcessSnapshot.ts == latest_ts
    )
    if search:
        stmt = stmt.where(ProcessSnapshot.name.ilike(f"%{search}%"))
    rows = (
        await db.execute(stmt.order_by(desc(ProcessSnapshot.cpu_percent)).limit(limit))
    ).scalars().all()
    return [ProcessOut.model_validate(row) for row in rows]


@router.get("/services", response_model=list[ServiceOut])
async def services(
    db: DbSession,
    server_id: uuid.UUID,
    search: str | None = Query(default=None),
    only_inactive: bool = Query(default=False),
    limit: int = Query(default=200, ge=1, le=1000),
    _: User = Depends(require_permission(Permission.METRICS_READ)),
) -> list[ServiceOut]:
    latest_ts = (
        select(func.max(ServiceSnapshot.ts))
        .where(ServiceSnapshot.server_id == server_id)
        .scalar_subquery()
    )
    stmt = select(ServiceSnapshot).where(
        ServiceSnapshot.server_id == server_id, ServiceSnapshot.ts == latest_ts
    )
    if search:
        stmt = stmt.where(ServiceSnapshot.name.ilike(f"%{search}%"))
    if only_inactive:
        stmt = stmt.where(ServiceSnapshot.is_active.is_(False))
    rows = (
        await db.execute(stmt.order_by(ServiceSnapshot.name).limit(limit))
    ).scalars().all()
    seen: set[str] = set()
    out: list[ServiceOut] = []
    for row in rows:
        if row.name in seen:
            continue
        seen.add(row.name)
        out.append(
            ServiceOut(
                name=row.name,
                description=row.description,
                load_state=row.load_state,
                active_state=row.active_state,
                sub_state=row.sub_state,
                is_active=row.is_active,
                unit_file_state=row.unit_file_state,
            )
        )
    return out


@router.post("/refresh", response_model=dict)
async def refresh_collectors(
    db: DbSession,
    server_id: uuid.UUID,
    what: str = Query(default="all", pattern="^(all|metrics|processes|services|docker)$"),
    user: User = Depends(require_permission(Permission.METRICS_READ)),
) -> dict:
    """Pull live data right now through whichever transport is available."""
    server = await db.get(Server, server_id)
    if server is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "server not found"})
    collected: dict[str, object] = {}
    errors: dict[str, str] = {}
    now = utcnow()
    tasks = {
        "metrics": ("get_system_metrics", {}),
        "processes": ("get_processes", {"limit": 50}),
        "services": ("get_services", {}),
        "docker": ("get_docker_containers", {}),
    }
    selected = tasks if what == "all" else {what: tasks[what]}
    from serverpilot.models.enums import MetricSource

    from serverpilot.services.execution import run_read

    for key, (operation, params) in selected.items():
        try:
            result, kind = await run_read(server.id, operation, params, timeout=45)
        except NoTransportAvailable as exc:
            errors[key] = str(exc)
            continue
        except Exception as exc:  # noqa: BLE001 - surfaced per dataset below
            errors[key] = str(exc)
            continue
        if not result.ok:
            errors[key] = result.error or "unknown error"
            continue
        if key == "metrics":
            sample = await metrics_service.ingest_metrics(
                db, server, result.data,
                source=MetricSource.SSH if kind.value == "ssh" else MetricSource.AGENT,
                collected_at=now,
            )
            collected["metrics"] = str(sample.id)
        elif key == "processes":
            count = await metrics_service.replace_process_snapshot(
                db, server.id, now, result.data.get("processes", [])
            )
            collected["processes"] = count
        elif key == "services":
            count = await metrics_service.replace_service_snapshot(
                db, server.id, now, result.data.get("services", [])
            )
            collected["services"] = count
        elif key == "docker":
            count = await metrics_service.upsert_docker_containers(
                db, server.id, now, result.data.get("containers", [])
            )
            collected["containers"] = count
    if errors and not collected:
        raise HTTPException(
            status_code=502,
            detail={"code": "collection_failed", "message": "no data collected", "detail": errors},
        )
    await db.commit()
    return {"server_id": str(server_id), "collected": collected, "errors": errors, "at": now.isoformat()}


@router.get("/containers", response_model=list[ContainerOut])
async def containers(
    db: DbSession,
    server_id: uuid.UUID,
    _: User = Depends(require_permission(Permission.METRICS_READ)),
) -> list[ContainerOut]:
    rows = (
        await db.execute(
            select(DockerContainer)
            .where(DockerContainer.server_id == server_id)
            .order_by(DockerContainer.name)
        )
    ).scalars().all()
    return [
        ContainerOut(
            id=str(row.id),
            container_id=row.container_id,
            name=row.name,
            image=row.image,
            state=row.state,
            status_text=row.status_text,
            restart_count=row.restart_count,
            cpu_percent=row.cpu_percent,
            memory_usage_bytes=row.memory_usage_bytes,
            memory_limit_bytes=row.memory_limit_bytes,
            updated_at=row.collected_at,
        )
        for row in rows
    ]
