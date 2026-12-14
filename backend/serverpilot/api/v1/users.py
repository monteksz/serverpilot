"""Administrative user management."""

from __future__ import annotations

import uuid

from fastapi import Depends, APIRouter, HTTPException, Request
from sqlalchemy import select

from serverpilot.api.deps import CurrentUser, DbSession, require_permission
from serverpilot.core.rbac import Permission
from serverpilot.core.security import hash_password, utcnow
from serverpilot.models import RefreshToken, User
from serverpilot.models.enums import RoleEnum
from serverpilot.schemas.auth import UserUpdate
from serverpilot.services.audit import record_audit

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=list[dict])
async def list_users(
    db: DbSession, _: User = Depends(require_permission(Permission.USER_MANAGE))
) -> list[dict]:
    rows = (await db.execute(select(User).order_by(User.created_at))).scalars().all()
    return [
        {
            "id": str(row.id),
            "email": row.email,
            "full_name": row.full_name,
            "role": row.role.value,
            "is_active": row.is_active,
            "last_login_at": row.last_login_at.isoformat() if row.last_login_at else None,
        }
        for row in rows
    ]


@router.patch("/{user_id}", response_model=dict)
async def update_user(
    user_id: uuid.UUID,
    payload: UserUpdate,
    db: DbSession,
    request: Request,
    actor: User = Depends(require_permission(Permission.USER_MANAGE)),
) -> dict:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "user not found"})
    if user.id == actor.id and payload.is_active is False:
        raise HTTPException(
            status_code=400,
            detail={"code": "self_disable", "message": "you cannot deactivate your own account"},
        )
    changes: dict[str, object] = {}
    if payload.full_name is not None:
        user.full_name = payload.full_name
        changes["full_name"] = "updated"
    if payload.role is not None:
        user.role = payload.role
        changes["role"] = payload.role.value
    if payload.is_active is not None:
        user.is_active = payload.is_active
        changes["is_active"] = payload.is_active
    if payload.password:
        user.hashed_password = hash_password(payload.password)
        changes["password"] = "rotated"
        tokens = (
            await db.execute(
                select(RefreshToken).where(
                    RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None)
                )
            )
        ).scalars().all()
        for token in tokens:
            token.revoked_at = utcnow()
    await record_audit(
        db,
        action="user.update",
        user=actor,
        resource_type="user",
        resource_id=user.id,
        detail=changes,
        request=request,
    )
    await db.commit()
    return {
        "id": str(user.id),
        "email": user.email,
        "role": user.role.value,
        "is_active": user.is_active,
    }
