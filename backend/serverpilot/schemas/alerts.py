from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import Field

from serverpilot.models.enums import (
    AlertMetric,
    AlertSeverity,
    AlertStatus,
    Comparison,
    NotificationChannel,
    NotificationStatus,
)
from serverpilot.schemas.common import ORMModel


class AlertRuleCreate(ORMModel):
    name: str = Field(min_length=1, max_length=128)
    metric: AlertMetric
    comparison: Comparison = Comparison.GT
    threshold: float
    severity: AlertSeverity = AlertSeverity.WARNING
    server_id: uuid.UUID | None = None
    target: str | None = Field(default=None, max_length=128)
    cooldown_seconds: int = Field(default=900, ge=60, le=86400)
    for_evaluations: int = Field(default=1, ge=1, le=50)
    enabled: bool = True


class AlertRuleUpdate(ORMModel):
    name: str | None = None
    comparison: Comparison | None = None
    threshold: float | None = None
    severity: AlertSeverity | None = None
    server_id: uuid.UUID | None = None
    target: str | None = None
    cooldown_seconds: int | None = Field(default=None, ge=60, le=86400)
    for_evaluations: int | None = Field(default=None, ge=1, le=50)
    enabled: bool | None = None
    muted_until: datetime | None = None


class AlertRuleOut(ORMModel):
    id: uuid.UUID
    name: str
    metric: AlertMetric
    comparison: Comparison
    threshold: float
    severity: AlertSeverity
    server_id: uuid.UUID | None
    target: str | None
    cooldown_seconds: int
    for_evaluations: int
    enabled: bool
    muted_until: datetime | None
    created_at: datetime


class AlertOut(ORMModel):
    id: uuid.UUID
    rule_id: uuid.UUID | None
    server_id: uuid.UUID | None
    server_name: str | None = None
    metric: str
    severity: AlertSeverity
    status: AlertStatus
    title: str
    message: str | None
    value: float | None
    threshold: float | None
    context: dict[str, Any] | None
    started_at: datetime
    last_seen_at: datetime
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    notifications_sent: int


class NotificationOut(ORMModel):
    id: uuid.UUID
    alert_id: uuid.UUID | None
    channel: NotificationChannel
    status: NotificationStatus
    event: str
    subject: str | None
    error: str | None
    sent_at: datetime | None
    created_at: datetime


class TelegramConfigIn(ORMModel):
    enabled: bool | None = None
    chat_id: str | None = Field(default=None, max_length=64)
    bot_token: str | None = Field(default=None, max_length=200)
    notify_recovery: bool | None = None


class TelegramTestIn(ORMModel):
    bot_token: str | None = Field(default=None, max_length=200)
    chat_id: str | None = Field(default=None, max_length=64)
