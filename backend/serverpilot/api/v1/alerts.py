"""Alert rules, alert instances, acknowledgements and notification history."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import Depends, APIRouter, HTTPException, Query, Request, status
from sqlalchemy import desc, func, select

from serverpilot.api.deps import CurrentUser, DbSession, PageQuery, require_permission
from serverpilot.models import User
from serverpilot.core.rbac import Permission
from serverpilot.core.security import utcnow
from serverpilot.models import Alert, AlertRule, Notification, Server
from serverpilot.models.enums import AlertMetric, AlertSeverity, AlertStatus
from serverpilot.schemas.alerts import (
    AlertOut,
    AlertRuleCreate,
    AlertRuleOut,
    AlertRuleUpdate,
    NotificationOut,
    TelegramConfigIn,
    TelegramTestIn,
)
from serverpilot.schemas.common import Page
from serverpilot.services import alerts as alerts_service
from serverpilot.services import notifications as notification_service
from serverpilot.services.audit import record_audit

router = APIRouter(prefix="/alerts", tags=["alerts"])


def rule_out(rule: AlertRule) -> AlertRuleOut:
    return AlertRuleOut(
        id=rule.id,
        name=rule.name,
        metric=rule.metric,
        comparison=rule.comparison,
        threshold=rule.threshold,
        severity=rule.severity,
        server_id=rule.server_id,
        target=rule.target,
        cooldown_seconds=rule.cooldown_seconds,
        for_evaluations=rule.for_evaluations,
        enabled=rule.enabled,
        muted_until=rule.muted_until,
        created_at=rule.created_at,
    )


@router.get("/rules", response_model=list[AlertRuleOut])
async def list_rules(
    db: DbSession, _: User = Depends(require_permission(Permission.ALERT_READ))
) -> list[AlertRuleOut]:
    rows = (await db.execute(select(AlertRule).order_by(AlertRule.created_at.desc()))).scalars().all()
    return [rule_out(r) for r in rows]


@router.post("/rules", response_model=AlertRuleOut, status_code=status.HTTP_201_CREATED)
async def create_rule(
    payload: AlertRuleCreate,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.ALERT_WRITE)),
) -> AlertRuleOut:
    if payload.server_id is not None:
        server = await db.get(Server, payload.server_id)
        if server is None:
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "server not found"})
    if payload.metric in {AlertMetric.SERVICE_DOWN, AlertMetric.CONTAINER_STOPPED} and not payload.target:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "missing_target",
                "message": f"'{payload.metric.value}' rules require a target name",
            },
        )
    rule = AlertRule(
        name=payload.name,
        metric=payload.metric,
        comparison=payload.comparison,
        threshold=payload.threshold,
        severity=payload.severity,
        server_id=payload.server_id,
        target=payload.target,
        cooldown_seconds=payload.cooldown_seconds,
        for_evaluations=payload.for_evaluations,
        enabled=payload.enabled,
        created_by=user.id,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    db.add(rule)
    await db.flush()
    await record_audit(
        db,
        action="alert_rule.create",
        user=user,
        resource_type="alert_rule",
        resource_id=rule.id,
        detail={"name": rule.name, "metric": rule.metric.value, "threshold": rule.threshold},
        request=request,
    )
    await db.commit()
    return rule_out(rule)


@router.patch("/rules/{rule_id}", response_model=AlertRuleOut)
async def update_rule(
    rule_id: uuid.UUID,
    payload: AlertRuleUpdate,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.ALERT_WRITE)),
) -> AlertRuleOut:
    rule = await db.get(AlertRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "rule not found"})
    changes: dict[str, object] = {}
    for field in (
        "name", "comparison", "threshold", "severity", "server_id", "target",
        "cooldown_seconds", "for_evaluations", "enabled", "muted_until",
    ):
        value = getattr(payload, field)
        if value is not None:
            setattr(rule, field, value)
            changes[field] = value.value if hasattr(value, "value") else value
    await record_audit(
        db,
        action="alert_rule.update",
        user=user,
        resource_type="alert_rule",
        resource_id=rule.id,
        detail=changes,
        request=request,
    )
    await db.commit()
    return rule_out(rule)


@router.delete("/rules/{rule_id}", status_code=204, response_model=None)
async def delete_rule(
    rule_id: uuid.UUID,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.ALERT_WRITE)),
) -> None:
    rule = await db.get(AlertRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "rule not found"})
    await record_audit(
        db,
        action="alert_rule.delete",
        user=user,
        resource_type="alert_rule",
        resource_id=rule.id,
        detail={"name": rule.name},
        request=request,
    )
    await db.delete(rule)
    await db.commit()
    return None


def alert_out(alert: Alert, server_name: str | None) -> AlertOut:
    return AlertOut(
        id=alert.id,
        rule_id=alert.rule_id,
        server_id=alert.server_id,
        server_name=server_name,
        metric=alert.metric,
        severity=alert.severity,
        status=alert.status,
        title=alert.title,
        message=alert.message,
        value=alert.value,
        threshold=alert.threshold,
        context=alert.context,
        started_at=alert.started_at,
        last_seen_at=alert.last_seen_at,
        acknowledged_at=alert.acknowledged_at,
        resolved_at=alert.resolved_at,
        notifications_sent=alert.notifications_sent,
    )


@router.get("", response_model=Page[AlertOut])
async def list_alerts(
    db: DbSession,
    page: PageQuery,
    _: User = Depends(require_permission(Permission.ALERT_READ)),
    status_filter: str | None = Query(default=None, alias="status"),
    severity: AlertSeverity | None = Query(default=None),
    server_id: uuid.UUID | None = Query(default=None),
) -> Page[AlertOut]:
    stmt = select(Alert)
    if status_filter:
        stmt = stmt.where(Alert.status == AlertStatus(status_filter))
    if severity:
        stmt = stmt.where(Alert.severity == severity)
    if server_id:
        stmt = stmt.where(Alert.server_id == server_id)
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (
        await db.execute(stmt.order_by(desc(Alert.started_at)).limit(page.limit).offset(page.offset))
    ).scalars().all()
    names = {s.id: s.name for s in (await db.execute(select(Server))).scalars().all()}
    return Page[AlertOut](
        items=[alert_out(a, names.get(a.server_id) if a.server_id else None) for a in rows],
        total=total,
        limit=page.limit,
        offset=page.offset,
    )


@router.post("/{alert_id}/acknowledge", response_model=AlertOut)
async def acknowledge(
    alert_id: uuid.UUID,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.ALERT_WRITE)),
) -> AlertOut:
    alert = await db.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "alert not found"})
    if alert.status is AlertStatus.RESOLVED:
        raise HTTPException(
            status_code=409,
            detail={"code": "already_resolved", "message": "this alert is already resolved"},
        )
    await alerts_service.acknowledge(db, alert, user.id)
    await record_audit(
        db,
        action="alert.acknowledge",
        user=user,
        resource_type="alert",
        resource_id=alert.id,
        request=request,
    )
    await db.commit()
    server = await db.get(Server, alert.server_id) if alert.server_id else None
    return alert_out(alert, server.name if server else None)


@router.get("/notifications", response_model=list[NotificationOut])
async def list_notifications(
    db: DbSession,
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(require_permission(Permission.ALERT_READ)),
) -> list[NotificationOut]:
    rows = (
        await db.execute(select(Notification).order_by(desc(Notification.created_at)).limit(limit))
    ).scalars().all()
    return [NotificationOut.model_validate(row) for row in rows]


@router.get("/telegram", response_model=dict)
async def get_telegram(
    db: DbSession, _: User = Depends(require_permission(Permission.SETTINGS_WRITE))
) -> dict:
    return await notification_service.telegram_public_config(db)


@router.put("/telegram", response_model=dict)
async def put_telegram(
    payload: TelegramConfigIn,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.SETTINGS_WRITE)),
) -> dict:
    await notification_service.save_telegram_config(
        db,
        enabled=payload.enabled,
        chat_id=payload.chat_id,
        bot_token=payload.bot_token,
        notify_recovery=payload.notify_recovery,
    )
    await record_audit(
        db,
        action="notifications.telegram.update",
        user=user,
        resource_type="settings",
        resource_id="telegram",
        detail={"enabled": payload.enabled, "chat_id_set": bool(payload.chat_id),
                "token_rotated": bool(payload.bot_token)},
        request=request,
    )
    await db.commit()
    return await notification_service.telegram_public_config(db)


@router.post("/telegram/test", response_model=dict)
async def test_telegram(
    payload: TelegramTestIn,
    db: DbSession,
    request: Request,
    user: User = Depends(require_permission(Permission.SETTINGS_WRITE)),
) -> dict:
    ok, message = await notification_service.test_telegram(
        db, override_token=payload.bot_token, override_chat_id=payload.chat_id
    )
    await record_audit(
        db,
        action="notifications.telegram.test",
        user=user,
        resource_type="settings",
        resource_id="telegram",
        detail={"ok": ok},
        request=request,
    )
    await db.commit()
    return {"ok": ok, "message": message}
