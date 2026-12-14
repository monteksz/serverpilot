"""Alert rules, alert instances and notification attempts."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum as SAEnum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from serverpilot.db.base import Base, TimestampMixin, UUIDPrimaryKey
from serverpilot.db.types import GUID, JSONType
from serverpilot.models.enums import (
    AlertMetric,
    AlertSeverity,
    AlertStatus,
    Comparison,
    NotificationChannel,
    NotificationStatus,
)


class AlertRule(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "alert_rules"

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    metric: Mapped[AlertMetric] = mapped_column(
        SAEnum(AlertMetric, name="alert_metric", native_enum=False, length=32), nullable=False
    )
    comparison: Mapped[Comparison] = mapped_column(
        SAEnum(Comparison, name="alert_comparison", native_enum=False, length=8),
        default=Comparison.GT,
        nullable=False,
    )
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    severity: Mapped[AlertSeverity] = mapped_column(
        SAEnum(AlertSeverity, name="alert_severity", native_enum=False, length=16),
        default=AlertSeverity.WARNING,
        nullable=False,
    )
    server_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("servers.id", ondelete="CASCADE"), index=True
    )
    target: Mapped[str | None] = mapped_column(String(128))  # service/container name filter
    cooldown_seconds: Mapped[int] = mapped_column(Integer, default=900, nullable=False)
    # Number of consecutive evaluations that must breach before firing.
    for_evaluations: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    muted_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(GUID, ForeignKey("users.id", ondelete="SET NULL"))

    alerts: Mapped[list[Alert]] = relationship(back_populates="rule", cascade="all, delete-orphan")


class Alert(UUIDPrimaryKey, Base):
    __tablename__ = "alerts"
    __table_args__ = (
        Index("ix_alerts_status_severity", "status", "severity"),
        Index("ix_alerts_server_started", "server_id", "started_at"),
        # One open alert per (rule, server, target) at a time: gives deduplication for free.
        Index("ix_alerts_dedup_open", "dedup_key", "status"),
    )

    rule_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("alert_rules.id", ondelete="SET NULL"), index=True
    )
    server_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("servers.id", ondelete="CASCADE"), index=True
    )
    dedup_key: Mapped[str] = mapped_column(String(255), nullable=False)
    metric: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[AlertSeverity] = mapped_column(
        SAEnum(AlertSeverity, name="alert_severity", native_enum=False, length=16), nullable=False
    )
    status: Mapped[AlertStatus] = mapped_column(
        SAEnum(AlertStatus, name="alert_status", native_enum=False, length=16),
        default=AlertStatus.FIRING,
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str | None] = mapped_column(Text)
    value: Mapped[float | None] = mapped_column(Float)
    threshold: Mapped[float | None] = mapped_column(Float)
    context: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(GUID, ForeignKey("users.id", ondelete="SET NULL"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notifications_sent: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    rule: Mapped[AlertRule | None] = relationship(back_populates="alerts")
    notifications: Mapped[list[Notification]] = relationship(
        back_populates="alert", cascade="all, delete-orphan"
    )


class Notification(UUIDPrimaryKey, Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_alert", "alert_id"),)

    alert_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("alerts.id", ondelete="CASCADE")
    )
    channel: Mapped[NotificationChannel] = mapped_column(
        SAEnum(NotificationChannel, name="notification_channel", native_enum=False, length=16),
        default=NotificationChannel.TELEGRAM,
        nullable=False,
    )
    status: Mapped[NotificationStatus] = mapped_column(
        SAEnum(NotificationStatus, name="notification_status", native_enum=False, length=16),
        default=NotificationStatus.PENDING,
        nullable=False,
    )
    event: Mapped[str] = mapped_column(String(32), default="alert", nullable=False)
    subject: Mapped[str | None] = mapped_column(String(255))
    body: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    alert: Mapped[Alert | None] = relationship(back_populates="notifications")
