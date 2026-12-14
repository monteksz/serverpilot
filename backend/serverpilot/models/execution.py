"""Unified execution layer persistence: jobs, approvals, logs."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from serverpilot.db.base import Base, TimestampMixin, UUIDPrimaryKey
from serverpilot.db.types import GUID, JSONType
from serverpilot.models.enums import ApprovalDecision, JobStatus, TransportKind


class ExecutionJob(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "execution_jobs"
    __table_args__ = (
        Index("ix_execution_jobs_server_status", "server_id", "status"),
        Index("ix_execution_jobs_status_created", "status", "created_at"),
        Index("ix_execution_jobs_dedup", "idempotency_key"),
    )

    server_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("servers.id", ondelete="CASCADE"), nullable=False
    )
    operation: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    params: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    transport: Mapped[TransportKind | None] = mapped_column(
        SAEnum(TransportKind, name="transport_kind", native_enum=False, length=16)
    )
    status: Mapped[JobStatus] = mapped_column(
        SAEnum(JobStatus, name="job_status", native_enum=False, length=24),
        default=JobStatus.QUEUED,
        nullable=False,
    )
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    requested_by_email: Mapped[str | None] = mapped_column(String(255))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(GUID, ForeignKey("users.id", ondelete="SET NULL"))
    approved_by_email: Mapped[str | None] = mapped_column(String(255))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    error: Mapped[str | None] = mapped_column(Text)
    attempt: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified: Mapped[bool | None] = mapped_column(Boolean)
    verification_note: Mapped[str | None] = mapped_column(Text)
    ai_initiated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    approvals: Mapped[list[ExecutionApproval]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )
    logs: Mapped[list[ExecutionLog]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )


class ExecutionApproval(UUIDPrimaryKey, Base):
    __tablename__ = "execution_approvals"

    job_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("execution_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(GUID, ForeignKey("users.id", ondelete="SET NULL"))
    user_email: Mapped[str | None] = mapped_column(String(255))
    decision: Mapped[ApprovalDecision] = mapped_column(
        SAEnum(ApprovalDecision, name="approval_decision", native_enum=False, length=16),
        nullable=False,
    )
    comment: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    job: Mapped[ExecutionJob] = relationship(back_populates="approvals")


class ExecutionLog(UUIDPrimaryKey, Base):
    __tablename__ = "execution_logs"
    __table_args__ = (Index("ix_execution_logs_job_time", "job_id", "created_at"),)

    job_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("execution_jobs.id", ondelete="CASCADE"), nullable=False
    )
    level: Mapped[str] = mapped_column(String(16), default="info", nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    job: Mapped[ExecutionJob] = relationship(back_populates="logs")
