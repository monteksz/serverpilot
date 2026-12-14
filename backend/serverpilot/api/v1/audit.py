"""Audit trail endpoint."""

from __future__ import annotations

import uuid

from fastapi import Depends, APIRouter, Query
from sqlalchemy import desc, func, select

from serverpilot.api.deps import CurrentUser, DbSession, PageQuery, require_permission
from serverpilot.models import User
from serverpilot.core.rbac import Permission
from serverpilot.models import AuditLog
from serverpilot.schemas.common import Page, ORMModel
from datetime import datetime

router = APIRouter(prefix="/audit-logs", tags=["audit"])


class AuditLogOut(ORMModel):
    id: uuid.UUID
    actor_email: str | None
    action: str
    resource_type: str | None
    resource_id: str | None
    ip_address: str | None
    detail: dict | None
    created_at: datetime


@router.get("", response_model=Page[AuditLogOut])
async def list_audit_logs(
    db: DbSession,
    page: PageQuery,
    _: User = Depends(require_permission(Permission.AUDIT_READ)),
    action: str | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    actor: str | None = Query(default=None),
) -> Page[AuditLogOut]:
    stmt = select(AuditLog)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if resource_type:
        stmt = stmt.where(AuditLog.resource_type == resource_type)
    if actor:
        stmt = stmt.where(AuditLog.actor_email.ilike(f"%{actor}%"))
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (
        await db.execute(stmt.order_by(desc(AuditLog.created_at)).limit(page.limit).offset(page.offset))
    ).scalars().all()
    return Page[AuditLogOut](
        items=[AuditLogOut.model_validate(row) for row in rows],
        total=total,
        limit=page.limit,
        offset=page.offset,
    )
