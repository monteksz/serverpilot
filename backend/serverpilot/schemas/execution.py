from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import Field, field_validator

from serverpilot.models.enums import ApprovalDecision, JobStatus, TransportKind
from serverpilot.schemas.common import ORMModel


class JobCreate(ORMModel):
    server_id: uuid.UUID
    operation: str = Field(min_length=3, max_length=64)
    params: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = Field(default=None, max_length=128)
    approve_immediately: bool = False

    @field_validator("operation")
    @classmethod
    def _known_operation(cls, v: str) -> str:
        from serverpilot.operations import CATALOG

        if v not in CATALOG:
            raise ValueError(f"unknown operation; allowed: {', '.join(sorted(CATALOG))}")
        return v


class JobApprove(ORMModel):
    decision: ApprovalDecision
    comment: str | None = Field(default=None, max_length=500)


class ApprovalOut(ORMModel):
    id: uuid.UUID
    user_email: str | None
    decision: ApprovalDecision
    comment: str | None
    created_at: datetime


class ExecutionLogOut(ORMModel):
    id: uuid.UUID
    level: str
    message: str
    created_at: datetime


class JobOut(ORMModel):
    id: uuid.UUID
    server_id: uuid.UUID
    server_name: str | None = None
    operation: str
    params: dict[str, Any]
    transport: TransportKind | None
    status: JobStatus
    requires_approval: bool
    requested_by_email: str | None
    approved_by_email: str | None
    approved_at: datetime | None
    idempotency_key: str | None
    result: dict[str, Any] | None
    error: str | None
    attempt: int
    timeout_seconds: int
    queued_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    duration_ms: int | None
    verified: bool | None
    verification_note: str | None
    ai_initiated: bool
    created_at: datetime
    approvals: list[ApprovalOut] = []


class JobDetail(JobOut):
    logs: list[ExecutionLogOut] = []
