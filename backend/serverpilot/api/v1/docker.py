"""Docker inspection endpoints backed by the unified transport (read-only paths)."""

from __future__ import annotations

import uuid

from fastapi import Depends, APIRouter, HTTPException, Query

from serverpilot.api.deps import CurrentUser, DbSession, require_permission
from serverpilot.models import User
from serverpilot.core.rbac import Permission
from sqlalchemy import select

from serverpilot.models import DockerContainer, Server
from serverpilot.core.security import utcnow
from serverpilot.schemas.monitoring import ContainerOut
from serverpilot.services import metrics as metrics_service
from serverpilot.transports.registry import NoTransportAvailable, select_transport

router = APIRouter(prefix="/docker", tags=["docker"])


@router.get("/containers", response_model=list[ContainerOut])
async def list_containers(
    db: DbSession,
    server_id: uuid.UUID,
    live: bool = Query(default=False, description="collect from the server instead of the cache"),
    _: User = Depends(require_permission(Permission.METRICS_READ)),
) -> list[ContainerOut]:
    server = await db.get(Server, server_id)
    if server is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "server not found"})
    if live:
        from serverpilot.services.execution import run_read

        try:
            result, _kind = await run_read(server.id, "get_docker_containers", {}, timeout=45)
        except NoTransportAvailable as exc:
            raise HTTPException(
                status_code=503, detail={"code": "no_transport", "message": str(exc)}
            ) from exc
        if not result.ok:
            raise HTTPException(
                status_code=502, detail={"code": "docker_unavailable", "message": result.error}
            )
        await metrics_service.upsert_docker_containers(
            db, server.id, utcnow(),
            result.data.get("containers", []),
        )
        await db.commit()
    rows = (
        await db.execute(
            select(DockerContainer)
            .where(DockerContainer.server_id == server.id)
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


@router.get("/containers/{container_id}", response_model=ContainerOut)
async def get_container(
    container_id: str,
    db: DbSession,
    server_id: uuid.UUID,
    _: User = Depends(require_permission(Permission.METRICS_READ)),
) -> ContainerOut:
    row = (
        await db.execute(
            select(DockerContainer).where(
                DockerContainer.server_id == server_id,
                (DockerContainer.container_id == container_id) | (DockerContainer.name == container_id),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "container not found"})
    return ContainerOut(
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


@router.get("/containers/{container_id}/logs", response_model=dict)
async def container_logs(
    container_id: str,
    db: DbSession,
    server_id: uuid.UUID,
    tail: int = Query(default=200, ge=1, le=2000),
    _: User = Depends(require_permission(Permission.METRICS_READ)),
) -> dict:
    server = await db.get(Server, server_id)
    if server is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "server not found"})
    from serverpilot.services.execution import run_read

    try:
        result, kind = await run_read(
            server.id, "get_container_logs", {"id": container_id, "tail": tail}, timeout=45
        )
    except NoTransportAvailable as exc:
        raise HTTPException(status_code=503, detail={"code": "no_transport", "message": str(exc)}) from exc
    if not result.ok:
        raise HTTPException(
            status_code=502, detail={"code": "logs_failed", "message": result.error}
        )
    return {
        "container_id": container_id,
        "tail": tail,
        "transport": kind.value,
        "logs": result.data.get("logs", ""),
    }
