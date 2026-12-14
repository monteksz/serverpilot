"""Application settings: agent cadence, retention, user preferences."""

from __future__ import annotations

from fastapi import Depends, APIRouter, Request
from sqlalchemy import select

from serverpilot.api.deps import CurrentUser, DbSession, require_permission
from serverpilot.core.config import settings as app_settings
from serverpilot.core.rbac import Permission
from serverpilot.models import User
from serverpilot.schemas.settings import (
    AgentSettingsIn,
    PreferencesIn,
    RetentionSettingsIn,
)
from serverpilot.services.audit import record_audit
from serverpilot.services.notifications import get_setting, upsert_setting

router = APIRouter(prefix="/settings", tags=["settings"])

DEFAULTS = {
    "agent": {
        "collection_interval_seconds": 30,
        "heartbeat_interval_seconds": 20,
        "enabled_collectors": [
            "cpu", "memory", "disk", "network", "processes", "services", "docker",
        ],
    },
    "retention": {"metrics_retention_days": 30, "process_snapshot_retention_hours": 24},
    "preferences": {"timezone": "UTC", "theme": "dark"},
}


async def _read(db, key: str) -> dict:
    row = await get_setting(db, key)
    merged = dict(DEFAULTS[key])
    if row is not None and isinstance(row.value, dict):
        merged.update(row.value)
    return merged


@router.get("", response_model=dict)
async def get_settings(
    db: DbSession, _: User = Depends(require_permission(Permission.SERVER_READ))
) -> dict:
    return {
        "agent": await _read(db, "agent"),
        "retention": await _read(db, "retention"),
        "preferences": await _read(db, "preferences"),
        "runtime": {
            "environment": app_settings.environment,
            "agent_offline_after_seconds": app_settings.agent_offline_after_seconds,
            "allow_registration": app_settings.allow_registration,
            "ssh_strict_host_key": app_settings.ssh_strict_host_key,
            "metrics_retention_days": app_settings.metrics_retention_days,
        },
    }


@router.put("/agent", response_model=dict)
async def put_agent_settings(
    payload: AgentSettingsIn,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.SETTINGS_WRITE)),
) -> dict:
    await upsert_setting(db, "agent", payload.model_dump(), "Agent collection cadence")
    await record_audit(
        db, action="settings.agent.update", user=user, resource_type="settings",
        resource_id="agent", detail=payload.model_dump(), request=request,
    )
    await db.commit()
    return await _read(db, "agent")


@router.put("/retention", response_model=dict)
async def put_retention_settings(
    payload: RetentionSettingsIn,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.SETTINGS_WRITE)),
) -> dict:
    await upsert_setting(db, "retention", payload.model_dump(), "Metric retention policy")
    await record_audit(
        db, action="settings.retention.update", user=user, resource_type="settings",
        resource_id="retention", detail=payload.model_dump(), request=request,
    )
    await db.commit()
    return await _read(db, "retention")


@router.put("/preferences", response_model=dict)
async def put_preferences(
    payload: PreferencesIn,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.SERVER_READ)),
) -> dict:
    current = await _read(db, "preferences")
    if payload.timezone is not None:
        current["timezone"] = payload.timezone
        user.timezone = payload.timezone
    if payload.theme is not None:
        current["theme"] = payload.theme
    await upsert_setting(db, "preferences", current, "UI preferences")
    await record_audit(
        db, action="settings.preferences.update", user=user, resource_type="settings",
        resource_id="preferences", detail=current, request=request,
    )
    await db.commit()
    return current


@router.get("/users", response_model=list[dict])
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
            "timezone": row.timezone,
            "last_login_at": row.last_login_at.isoformat() if row.last_login_at else None,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]
