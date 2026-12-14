"""Audit logging helper. Every mutating API path writes one of these."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from serverpilot.core.security import utcnow
from serverpilot.models import AuditLog, User


async def record_audit(
    db: AsyncSession,
    *,
    action: str,
    user: User | None = None,
    resource_type: str | None = None,
    resource_id: str | uuid.UUID | None = None,
    detail: dict[str, Any] | None = None,
    request: Request | None = None,
) -> AuditLog:
    row = AuditLog(
        user_id=user.id if user else None,
        actor_email=user.email if user else None,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        ip_address=(request.client.host if request and request.client else None),
        user_agent=(request.headers.get("user-agent", "")[:255] if request else None),
        detail=detail,
        created_at=utcnow(),
    )
    db.add(row)
    await db.flush()
    return row
