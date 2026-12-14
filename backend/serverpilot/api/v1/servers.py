"""Server registration, SSH credentials, agent enrollment, connection tests."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from fastapi import Depends, APIRouter, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from serverpilot.api.deps import CurrentUser, DbSession, PageQuery, require_permission
from serverpilot.core.config import settings
from serverpilot.core.crypto import mask, random_token, secret_box
from serverpilot.models import User
from serverpilot.core.rbac import Permission
from serverpilot.core.security import hash_agent_secret, utcnow
from serverpilot.db.session import session_scope
from serverpilot.models import Agent, AgentEnrollment, AgentHeartbeat, Server, ServerCredential
from serverpilot.models.enums import AgentStatus, ServerStatus, TransportPreference
from serverpilot.schemas.common import Page
from serverpilot.schemas.monitoring import MetricSample
from serverpilot.schemas.servers import (
    AgentOut,
    ConnectionTestResult,
    EnrollmentCreate,
    EnrollmentOut,
    ServerCreate,
    ServerHealth,
    ServerOut,
    ServerUpdate,
    SshConfigIn,
    SshConfigOut,
)
from serverpilot.services import metrics as metrics_service
from serverpilot.services.audit import record_audit
from serverpilot.transports.agent import AgentTransport
from serverpilot.transports.registry import (
    NoTransportAvailable,
    agent_is_online,
    select_transport,
    ssh_configured,
)
from serverpilot.transports.ssh import SSHTransport, TransportError

router = APIRouter(prefix="/servers", tags=["servers"])


def to_out(server: Server, active_transport: str | None = None) -> ServerOut:
    return ServerOut(
        id=server.id,
        name=server.name,
        hostname=server.hostname,
        description=server.description,
        group_name=server.group_name,
        tags=server.tags or [],
        status=server.status,
        transport_preference=server.transport_preference,
        os_name=server.os_name,
        kernel_version=server.kernel_version,
        architecture=server.architecture,
        last_seen_at=server.last_seen_at,
        last_error=server.last_error,
        is_active=server.is_active,
        created_at=server.created_at,
        agent=AgentOut.model_validate(server.agent) if server.agent else None,
        has_ssh=ssh_configured(server),
        active_transport=active_transport,
    )


async def load_server(db, server_id: uuid.UUID) -> Server:
    server = (
        await db.execute(
            select(Server)
            .options(selectinload(Server.agent), selectinload(Server.credential))
            .where(Server.id == server_id)
        )
    ).scalar_one_or_none()
    if server is None:
        raise HTTPException(
            status_code=404, detail={"code": "not_found", "message": "server not found"}
        )
    return server


@router.get("", response_model=Page[ServerOut])
async def list_servers(
    db: DbSession,
    page: PageQuery,
    _: User = Depends(require_permission(Permission.SERVER_READ)),
    group: str | None = Query(default=None),
    tag: str | None = Query(default=None),
    search: str | None = Query(default=None),
) -> Page[ServerOut]:
    stmt = select(Server).options(selectinload(Server.agent), selectinload(Server.credential))
    if group:
        stmt = stmt.where(Server.group_name == group)
    if search:
        like = f"%{search.lower()}%"
        stmt = stmt.where(func.lower(Server.name).like(like) | func.lower(Server.hostname).like(like))
    rows = (await db.execute(stmt.order_by(Server.name.asc()))).scalars().all()
    if tag:
        rows = [row for row in rows if tag in (row.tags or [])]
    total = len(rows)
    window = rows[page.offset : page.offset + page.limit]
    items = []
    for server in window:
        transport = "agent" if agent_is_online(server.agent) else ("ssh" if ssh_configured(server) else None)
        items.append(to_out(server, transport))
    return Page[ServerOut](items=items, total=total, limit=page.limit, offset=page.offset)


@router.post("", response_model=ServerOut, status_code=status.HTTP_201_CREATED)
async def create_server(
    payload: ServerCreate,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.SERVER_WRITE)),
) -> ServerOut:
    duplicate = (
        await db.execute(select(Server).where(func.lower(Server.hostname) == payload.hostname.lower()))
    ).scalar_one_or_none()
    if duplicate is not None:
        raise HTTPException(
            status_code=409,
            detail={"code": "duplicate_host", "message": "a server with this hostname already exists"},
        )
    server = Server(
        name=payload.name,
        hostname=payload.hostname.lower(),
        description=payload.description,
        group_name=payload.group_name,
        tags=payload.tags,
        transport_preference=payload.transport_preference,
        status=ServerStatus.UNKNOWN,
        is_active=True,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    db.add(server)
    await db.flush()
    await record_audit(
        db,
        action="server.create",
        user=user,
        resource_type="server",
        resource_id=server.id,
        detail={"name": server.name, "hostname": server.hostname},
        request=request,
    )
    await db.commit()
    fresh = await load_server(db, server.id)
    return to_out(fresh)


@router.get("/{server_id}", response_model=ServerOut)
async def get_server_detail(
    server_id: uuid.UUID,
    db: DbSession,
    _: User = Depends(require_permission(Permission.SERVER_READ)),
) -> ServerOut:
    server = await load_server(db, server_id)
    transport = "agent" if agent_is_online(server.agent) else ("ssh" if ssh_configured(server) else None)
    return to_out(server, transport)


@router.patch("/{server_id}", response_model=ServerOut)
async def update_server(
    server_id: uuid.UUID,
    payload: ServerUpdate,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.SERVER_WRITE)),
) -> ServerOut:
    server = await load_server(db, server_id)
    changes: dict[str, object] = {}
    for field in ("name", "description", "group_name"):
        value = getattr(payload, field)
        if value is not None:
            setattr(server, field, value)
            changes[field] = value
    if payload.hostname is not None:
        server.hostname = payload.hostname.lower()
        changes["hostname"] = server.hostname
    if payload.tags is not None:
        server.tags = payload.tags
        changes["tags"] = payload.tags
    if payload.transport_preference is not None:
        server.transport_preference = payload.transport_preference
        changes["transport_preference"] = payload.transport_preference.value
    if payload.is_active is not None:
        server.is_active = payload.is_active
        changes["is_active"] = payload.is_active
    await record_audit(
        db,
        action="server.update",
        user=user,
        resource_type="server",
        resource_id=server.id,
        detail=changes,
        request=request,
    )
    await db.commit()
    return to_out(server)


@router.delete("/{server_id}", status_code=204, response_model=None)
async def delete_server(
    server_id: uuid.UUID,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.SERVER_DELETE)),
) -> None:
    server = await load_server(db, server_id)
    await record_audit(
        db,
        action="server.delete",
        user=user,
        resource_type="server",
        resource_id=server.id,
        detail={"name": server.name, "hostname": server.hostname},
        request=request,
    )
    await db.delete(server)
    await db.commit()
    return None


@router.put("/{server_id}/ssh", response_model=SshConfigOut)
async def put_ssh_config(
    server_id: uuid.UUID,
    payload: SshConfigIn,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.SERVER_WRITE)),
) -> SshConfigOut:
    server = await load_server(db, server_id)
    cred = server.credential
    if cred is None:
        cred = ServerCredential(server_id=server.id)
        db.add(cred)
        server.credential = cred
    cred.username = payload.username
    cred.port = payload.port
    cred.use_sudo = payload.use_sudo
    if payload.private_key:
        try:
            import asyncssh

            asyncssh.import_private_key(payload.private_key, passphrase=payload.private_key_passphrase)
        except Exception as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "invalid_private_key", "message": f"private key rejected: {exc}"},
            ) from exc
        cred.private_key_encrypted = secret_box.encrypt(payload.private_key)
        cred.passphrase_encrypted = secret_box.encrypt(payload.private_key_passphrase)
        cred.auth_method = "key"
        cred.password_encrypted = None
    elif payload.password:
        cred.password_encrypted = secret_box.encrypt(payload.password)
        cred.private_key_encrypted = None
        cred.passphrase_encrypted = None
        cred.auth_method = "password"
    if payload.host_key_b64:
        if not payload.host_key_type:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "missing_host_key_type",
                    "message": "host_key_type is required when pinning a host key",
                },
            )
        cred.host_key_b64 = payload.host_key_b64
        cred.host_key_type = payload.host_key_type
        cred.host_key_verified_at = utcnow()
        from serverpilot.transports.ssh import fingerprint_of

        try:
            key = __import__("asyncssh").import_public_key(
                f"{payload.host_key_type} {payload.host_key_b64}"
            )
            cred.host_fingerprint = fingerprint_of(key)
        except Exception:
            cred.host_fingerprint = None
    await record_audit(
        db,
        action="server.ssh_config.update",
        user=user,
        resource_type="server_credential",
        resource_id=cred.server_id if cred.server_id else server.id,
        detail={
            "username": cred.username,
            "port": cred.port,
            "auth_method": cred.auth_method,
            "host_key_pinned": bool(cred.host_key_b64),
            "private_key_fingerprint": (
                mask(payload.private_key, 0)[:0] if payload.private_key else None
            ),
        },
        request=request,
    )
    await db.commit()
    return SshConfigOut(
        username=cred.username,
        port=cred.port,
        auth_method=cred.auth_method,
        use_sudo=cred.use_sudo,
        has_private_key=bool(cred.private_key_encrypted),
        has_password=bool(cred.password_encrypted),
        host_fingerprint=cred.host_fingerprint,
        host_key_verified_at=cred.host_key_verified_at,
        last_tested_at=cred.last_tested_at,
        last_test_ok=cred.last_test_ok,
        last_test_error=cred.last_test_error,
    )


@router.get("/{server_id}/ssh", response_model=SshConfigOut)
async def get_ssh_config(
    server_id: uuid.UUID,
    db: DbSession,
    _: User = Depends(require_permission(Permission.SERVER_READ)),
) -> SshConfigOut:
    server = await load_server(db, server_id)
    cred = server.credential
    if cred is None:
        raise HTTPException(
            status_code=404, detail={"code": "not_found", "message": "no SSH configuration stored"}
        )
    return SshConfigOut(
        username=cred.username,
        port=cred.port,
        auth_method=cred.auth_method,
        use_sudo=cred.use_sudo,
        has_private_key=bool(cred.private_key_encrypted),
        has_password=bool(cred.password_encrypted),
        host_fingerprint=cred.host_fingerprint,
        host_key_verified_at=cred.host_key_verified_at,
        last_tested_at=cred.last_tested_at,
        last_test_ok=cred.last_test_ok,
        last_test_error=cred.last_test_error,
    )


@router.post("/{server_id}/host-key", response_model=dict)
async def capture_host_key(
    server_id: uuid.UUID,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.SERVER_WRITE)),
) -> dict:
    """Fetch the SSH host key so an operator can verify and pin the fingerprint."""
    server = await load_server(db, server_id)
    if server.credential is None:
        raise HTTPException(
            status_code=400,
            detail={"code": "ssh_not_configured", "message": "configure SSH credentials first"},
        )
    transport = SSHTransport(server, server.credential)
    try:
        captured = await transport.capture_host_key()
    except TransportError as exc:
        raise HTTPException(
            status_code=502, detail={"code": "ssh_failed", "message": str(exc)}
        ) from exc
    await record_audit(
        db,
        action="server.host_key.capture",
        user=user,
        resource_type="server",
        resource_id=server.id,
        detail={"fingerprint": captured.get("host_fingerprint")},
        request=request,
    )
    await db.commit()
    return {
        **captured,
        "instruction": "compare this fingerprint with the host console output, then pin it via "
        "PUT /servers/{id}/ssh with host_key_b64 and host_key_type",
    }


@router.post("/{server_id}/test-connection", response_model=ConnectionTestResult)
async def test_connection(
    server_id: uuid.UUID,
    db: DbSession,
    request: Request,
    transport_kind: str = Query(default="auto", pattern="^(auto|agent|ssh)$"),
    user: User = Depends(require_permission(Permission.SERVER_READ)),
) -> ConnectionTestResult:
    server = await load_server(db, server_id)
    if transport_kind == "agent":
        if server.agent is None:
            return ConnectionTestResult(ok=False, transport="agent", message="no agent enrolled")
        result = await AgentTransport(server, server.agent).test_connection()
    elif transport_kind == "ssh":
        if server.credential is None:
            return ConnectionTestResult(ok=False, transport="ssh", message="no SSH configuration")
        result = await SSHTransport(server, server.credential).test_connection()
    else:
        if agent_is_online(server.agent):
            assert server.agent is not None
            result = await AgentTransport(server, server.agent).test_connection()
        elif server.credential is not None:
            result = await SSHTransport(server, server.credential).test_connection()
        elif server.agent is not None:
            assert server.agent is not None
            result = await AgentTransport(server, server.agent).test_connection()
        else:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "no_transport",
                    "message": "this server has neither an agent nor SSH credentials",
                },
            )
    if server.credential is not None and result.transport == "ssh":
        server.credential.last_tested_at = utcnow()
        server.credential.last_test_ok = result.ok
        server.credential.last_test_error = None if result.ok else result.message[:1000]
    if result.ok:
        server.last_error = None
    else:
        server.last_error = f"{result.transport}: {result.message}"[:1000]
    await db.commit()
    return result


@router.get("/{server_id}/health", response_model=ServerHealth)
async def server_health(
    server_id: uuid.UUID,
    db: DbSession,
    _: User = Depends(require_permission(Permission.SERVER_READ)),
) -> ServerHealth:
    server = await load_server(db, server_id)
    latest = await metrics_service.latest_metrics(db, server.id)
    issues: list[str] = []
    if server.agent is not None and not agent_is_online(server.agent):
        issues.append("agent offline")
    if server.credential is None:
        issues.append("no SSH fallback configured")
    elif not server.credential.host_key_b64:
        issues.append("SSH host key not pinned")
    if server.credential is not None and server.credential.last_test_ok is False:
        issues.append("last SSH test failed")
    if latest is None:
        issues.append("no metrics received yet")
    try:
        choice = await select_transport(server.id, "get_system_metrics")
        transport_kind: str | None = choice.kind.value
    except NoTransportAvailable:
        transport_kind = None
        issues.append("no transport can currently reach this server")
    return ServerHealth(
        server_id=server.id,
        status=server.status,
        agent_status=server.agent.status if server.agent else None,
        agent_last_heartbeat_at=server.agent.last_heartbeat_at if server.agent else None,
        ssh_configured=ssh_configured(server),
        ssh_last_test_ok=server.credential.last_test_ok if server.credential else None,
        active_transport=transport_kind,
        last_metric_at=latest.ts if latest else None,
        issues=issues,
    )


@router.get("/{server_id}/metrics", response_model=dict)
async def server_metrics(
    server_id: uuid.UUID,
    db: DbSession,
    _: User = Depends(require_permission(Permission.METRICS_READ)),
) -> dict:
    server = await load_server(db, server_id)
    latest = await metrics_service.latest_metrics(db, server.id)
    return {
        "server_id": str(server.id),
        "latest": MetricSample.model_validate(latest).model_dump(mode="json") if latest else None,
    }


@router.post("/{server_id}/enrollments", response_model=EnrollmentOut)
async def create_enrollment(
    server_id: uuid.UUID,
    payload: EnrollmentCreate,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.SERVER_WRITE)),
) -> EnrollmentOut:
    server = await load_server(db, server_id)
    if server.agent is not None and server.agent.revoked_at is None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "agent_exists",
                "message": "this server already has an active agent; revoke it before re-enrolling",
            },
        )
    token = random_token(24)
    expires_at = utcnow() + timedelta(minutes=payload.ttl_minutes)
    db.add(
        AgentEnrollment(
            server_id=server.id,
            token_hash=hash_agent_secret(token),
            token_hint=token[-6:],
            created_by=user.id,
            expires_at=expires_at,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
    )
    await record_audit(
        db,
        action="agent.enrollment.create",
        user=user,
        resource_type="server",
        resource_id=server.id,
        detail={"expires_at": expires_at.isoformat()},
        request=request,
    )
    await db.commit()
    return EnrollmentOut(
        enrollment_token=token,
        expires_at=expires_at,
        server_id=server.id,
        api_url_hint="store this token in the agent config as enrollment_token; it is shown once",
    )
