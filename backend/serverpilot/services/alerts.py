"""Alert engine: threshold evaluation, deduplication, cooldown, recovery.

Counters for `for_evaluations` live in process memory: they only gate noisy rules
between restarts and never gate correctness of an alert that is already open.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from serverpilot.core.config import settings
from serverpilot.core.security import utcnow
from serverpilot.models import (
    Alert,
    AlertRule,
    DockerContainer,
    Notification,
    Server,
    ServerMetrics,
    ServiceSnapshot,
)
from serverpilot.models.enums import (
    AgentStatus,
    AlertMetric,
    AlertSeverity,
    AlertStatus,
    Comparison,
    NotificationChannel,
    NotificationStatus,
    ServerStatus,
)
from serverpilot.services.notifications import get_telegram_config, send_telegram

logger = logging.getLogger(__name__)

_breach_counters: dict[str, int] = {}

METRIC_COLUMN: dict[AlertMetric, str] = {
    AlertMetric.CPU_PERCENT: "cpu_percent",
    AlertMetric.MEMORY_PERCENT: "memory_percent",
    AlertMetric.SWAP_PERCENT: "swap_percent",
    AlertMetric.DISK_PERCENT: "disk_percent",
    AlertMetric.LOAD1: "load1",
}


def compare(value: float, comparison: Comparison, threshold: float) -> bool:
    if comparison is Comparison.GT:
        return value > threshold
    if comparison is Comparison.GTE:
        return value >= threshold
    if comparison is Comparison.LT:
        return value < threshold
    if comparison is Comparison.LTE:
        return value <= threshold
    return value == threshold


def _severity_rank(severity: AlertSeverity) -> int:
    return {AlertSeverity.INFO: 0, AlertSeverity.WARNING: 1, AlertSeverity.CRITICAL: 2}[severity]


async def _open_alert(db: AsyncSession, dedup_key: str) -> Alert | None:
    return (
        await db.execute(
            select(Alert)
            .where(Alert.dedup_key == dedup_key, Alert.status != AlertStatus.RESOLVED)
            .order_by(Alert.started_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def rules_for_server(db: AsyncSession, server_id: uuid.UUID) -> list[AlertRule]:
    rows = (
        await db.execute(
            select(AlertRule).where(
                AlertRule.enabled.is_(True),
                (AlertRule.server_id.is_(None)) | (AlertRule.server_id == server_id),
            )
        )
    ).scalars().all()
    now = utcnow()
    return [r for r in rows if r.muted_until is None or r.muted_until <= now]


async def _notify(
    db: AsyncSession, alert: Alert, server: Server | None, *, event: str
) -> None:
    cfg = await get_telegram_config(db)
    if event == "recovery" and not cfg.get("notify_recovery", True):
        return
    if not cfg.get("enabled"):
        return
    severity = alert.severity.value.upper()
    head = f"<b>[{severity}] {alert.title}</b>"
    lines = [head]
    if server is not None:
        lines.append(f"Server: {server.name} ({server.hostname})")
    if alert.message:
        lines.append(alert.message)
    if alert.value is not None and alert.threshold is not None:
        lines.append(f"Value: {alert.value:.2f} / threshold {alert.threshold:.2f}")
    lines.append(f"Event: {event}")
    ok, error = await send_telegram(db, "\n".join(lines))
    db.add(
        Notification(
            alert_id=alert.id,
            channel=NotificationChannel.TELEGRAM,
            status=NotificationStatus.SENT if ok else NotificationStatus.FAILED,
            event=event,
            subject=alert.title,
            body="\n".join(lines),
            error=error,
            sent_at=utcnow() if ok else None,
            created_at=utcnow(),
        )
    )
    if ok:
        alert.notifications_sent = (alert.notifications_sent or 0) + 1


async def fire(
    db: AsyncSession,
    *,
    dedup_key: str,
    server: Server | None,
    metric: str,
    title: str,
    severity: AlertSeverity,
    message: str | None = None,
    value: float | None = None,
    threshold: float | None = None,
    rule: AlertRule | None = None,
    context: dict[str, Any] | None = None,
    for_evaluations: int = 1,
    cooldown_seconds: int | None = None,
) -> Alert | None:
    """Create or refresh an alert. Returns the alert when a notification was emitted."""
    now = utcnow()
    existing = await _open_alert(db, dedup_key)
    if existing is not None:
        cooldown = (
            cooldown_seconds
            if cooldown_seconds is not None
            else settings.alert_default_cooldown_seconds
        )
        context = dict(existing.context or {})
        existing.last_seen_at = now
        if value is not None:
            existing.value = value
        if threshold is not None:
            existing.threshold = threshold
        if _severity_rank(severity) > _severity_rank(existing.severity):
            existing.severity = severity
        last_notified_raw = context.get("last_notified_at")
        last_notified = None
        if last_notified_raw:
            try:
                last_notified = datetime.fromisoformat(last_notified_raw)
            except ValueError:
                last_notified = None
        if last_notified is None or (now - last_notified).total_seconds() >= cooldown:
            context["last_notified_at"] = now.isoformat()
            existing.context = context
            await _notify(db, existing, server, event="firing")
        else:
            existing.context = context
        await db.flush()
        return None

    counter_key = dedup_key
    _breach_counters[counter_key] = _breach_counters.get(counter_key, 0) + 1
    if _breach_counters[counter_key] < max(for_evaluations, 1):
        return None

    alert = Alert(
        rule_id=rule.id if rule else None,
        server_id=server.id if server else None,
        dedup_key=dedup_key,
        metric=metric,
        severity=severity,
        status=AlertStatus.FIRING,
        title=title[:255],
        message=message,
        value=value,
        threshold=threshold,
        context=context,
        started_at=now,
        last_seen_at=now,
        notifications_sent=0,
    )
    ctx = dict(alert.context or {})
    ctx["last_notified_at"] = now.isoformat()
    alert.context = ctx
    db.add(alert)
    await db.flush()
    await _notify(db, alert, server, event="firing")
    return alert


async def resolve(db: AsyncSession, *, dedup_key: str, server: Server | None = None) -> Alert | None:
    existing = await _open_alert(db, dedup_key)
    _breach_counters.pop(dedup_key, None)
    if existing is None:
        return None
    existing.status = AlertStatus.RESOLVED
    existing.resolved_at = utcnow()
    await db.flush()
    await _notify(db, existing, server, event="recovery")
    return existing


async def evaluate_metrics(db: AsyncSession, server: Server, sample: ServerMetrics) -> list[Alert]:
    fired: list[Alert] = []
    rules = await rules_for_server(db, server.id)
    for rule in rules:
        column = METRIC_COLUMN.get(rule.metric)
        if column is None:
            continue
        value = getattr(sample, column, None)
        if value is None:
            continue
        dedup_key = f"rule:{rule.id}:{server.id}"
        if compare(float(value), rule.comparison, rule.threshold):
            alert = await fire(
                db,
                dedup_key=dedup_key,
                server=server,
                metric=rule.metric.value,
                title=f"{rule.name} on {server.name}",
                severity=rule.severity,
                message=(
                    f"{column} {float(value):.2f} breached {rule.comparison.value} "
                    f"{rule.threshold:.2f}"
                ),
                value=float(value),
                threshold=rule.threshold,
                rule=rule,
                for_evaluations=rule.for_evaluations,
                cooldown_seconds=rule.cooldown_seconds,
            )
            if alert is not None:
                fired.append(alert)
        else:
            resolved = await resolve(db, dedup_key=dedup_key, server=server)
            if resolved is not None:
                fired.append(resolved)
    fired.extend(await _evaluate_snapshots(db, server, rules))
    return fired


async def _evaluate_snapshots(
    db: AsyncSession, server: Server, rules: list[AlertRule]
) -> list[Alert]:
    fired: list[Alert] = []
    for rule in rules:
        if rule.metric is AlertMetric.SERVICE_DOWN:
            if not rule.target:
                continue
            unit = (
                await db.execute(
                    select(ServiceSnapshot)
                    .where(
                        ServiceSnapshot.server_id == server.id,
                        ServiceSnapshot.name == rule.target,
                    )
                    .order_by(ServiceSnapshot.ts.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            dedup_key = f"rule:{rule.id}:{server.id}:{rule.target}"
            if unit is None:
                continue
            if not unit.is_active:
                alert = await fire(
                    db,
                    dedup_key=dedup_key,
                    server=server,
                    metric=rule.metric.value,
                    title=f"Service {rule.target} is not active on {server.name}",
                    severity=rule.severity,
                    message=f"systemd state: {unit.active_state}/{unit.sub_state}",
                    rule=rule,
                    for_evaluations=rule.for_evaluations,
                )
                if alert is not None:
                    fired.append(alert)
            else:
                resolved = await resolve(db, dedup_key=dedup_key, server=server)
                if resolved is not None:
                    fired.append(resolved)
        if rule.metric is AlertMetric.CONTAINER_STOPPED:
            if not rule.target:
                continue
            container = (
                await db.execute(
                    select(DockerContainer).where(
                        DockerContainer.server_id == server.id,
                        (DockerContainer.name == rule.target)
                        | (DockerContainer.container_id == rule.target),
                    )
                )
            ).scalar_one_or_none()
            if container is None:
                continue
            dedup_key = f"rule:{rule.id}:{server.id}:{rule.target}"
            if (container.state or "").lower() not in {"running", "restarting"}:
                alert = await fire(
                    db,
                    dedup_key=dedup_key,
                    server=server,
                    metric=rule.metric.value,
                    title=f"Container {rule.target} is not running on {server.name}",
                    severity=rule.severity,
                    message=f"state: {container.state} ({container.status_text})",
                    rule=rule,
                    for_evaluations=rule.for_evaluations,
                )
                if alert is not None:
                    fired.append(alert)
            else:
                resolved = await resolve(db, dedup_key=dedup_key, server=server)
                if resolved is not None:
                    fired.append(resolved)
    return fired


async def check_offline_servers(db: AsyncSession) -> list[Alert]:
    """Scheduler entry point: server/agent offline detection."""
    now = utcnow()
    fired: list[Alert] = []
    threshold = timedelta(seconds=settings.agent_offline_after_seconds)
    servers = (
        await db.execute(
            select(Server)
            .options(selectinload(Server.agent))
            .where(Server.is_active.is_(True))
        )
    ).scalars().all()
    rules = (
        await db.execute(
            select(AlertRule).where(
                AlertRule.enabled.is_(True),
                AlertRule.metric.in_([AlertMetric.SERVER_OFFLINE, AlertMetric.AGENT_OFFLINE]),
            )
        )
    ).scalars().all()
    by_metric: dict[AlertMetric, list[AlertRule]] = {}
    for rule in rules:
        by_metric.setdefault(rule.metric, []).append(rule)

    for server in servers:
        offline = server.last_seen_at is None or (now - server.last_seen_at) > threshold
        if server.last_seen_at is None:
            offline = False  # never reported in yet: not an outage, just unconfigured

        # Status must reflect freshness regardless of alert configuration: with no
        # SERVER_OFFLINE rule configured (the default), a dead host used to keep
        # status="online" forever and the overview counted it as up. Rules only decide
        # who gets notified.
        if offline:
            server.status = ServerStatus.OFFLINE
        elif server.status is ServerStatus.OFFLINE:
            server.status = ServerStatus.ONLINE

        for rule in by_metric.get(AlertMetric.SERVER_OFFLINE, []):
            if rule.server_id is not None and rule.server_id != server.id:
                continue
            dedup_key = f"rule:{rule.id}:{server.id}"
            if offline:
                alert = await fire(
                    db,
                    dedup_key=dedup_key,
                    server=server,
                    metric=AlertMetric.SERVER_OFFLINE.value,
                    title=f"{server.name} is offline",
                    severity=rule.severity,
                    message=f"no telemetry for more than {settings.agent_offline_after_seconds}s",
                    rule=rule,
                    for_evaluations=rule.for_evaluations,
                )
                if alert is not None:
                    fired.append(alert)
            else:
                resolved = await resolve(db, dedup_key=dedup_key, server=server)
                if resolved is not None:
                    fired.append(resolved)
        if server.agent is None:
            continue
        agent_offline = (
            server.agent.last_heartbeat_at is None
            or (now - server.agent.last_heartbeat_at) > threshold
        )
        if server.agent.last_heartbeat_at is not None:
            # Same reasoning as the server status: the stored agent status has to decay on
            # its own, otherwise the dashboard shows a silent agent as online.
            if agent_offline:
                server.agent.status = AgentStatus.OFFLINE
            elif server.agent.status is AgentStatus.OFFLINE:
                server.agent.status = AgentStatus.ONLINE
        for rule in by_metric.get(AlertMetric.AGENT_OFFLINE, []):
            if rule.server_id is not None and rule.server_id != server.id:
                continue
            dedup_key = f"rule:{rule.id}:{server.id}"
            if agent_offline:
                alert = await fire(
                    db,
                    dedup_key=dedup_key,
                    server=server,
                    metric=AlertMetric.AGENT_OFFLINE.value,
                    title=f"Agent on {server.name} stopped reporting",
                    severity=rule.severity,
                    message="heartbeat older than the offline threshold",
                    rule=rule,
                    for_evaluations=rule.for_evaluations,
                )
                if alert is not None:
                    fired.append(alert)
            else:
                resolved = await resolve(db, dedup_key=dedup_key, server=server)
                if resolved is not None:
                    fired.append(resolved)
    return fired


async def acknowledge(db: AsyncSession, alert: Alert, user_id: uuid.UUID) -> Alert:
    alert.status = AlertStatus.ACKNOWLEDGED
    alert.acknowledged_at = utcnow()
    alert.acknowledged_by = user_id
    await db.flush()
    return alert


async def active_counts(db: AsyncSession) -> tuple[int, int]:
    rows = (
        await db.execute(
            select(Alert.severity, Alert.status).where(Alert.status != AlertStatus.RESOLVED)
        )
    ).all()
    total = len(rows)
    critical = sum(1 for sev, _ in rows if sev == AlertSeverity.CRITICAL)
    return total, critical
