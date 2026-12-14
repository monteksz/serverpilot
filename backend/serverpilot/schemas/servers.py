from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import Field, field_validator

from serverpilot.models.enums import AgentStatus, ServerStatus, TransportPreference
from serverpilot.schemas.common import ORMModel

HOSTNAME_RE = r"^[a-zA-Z0-9]([a-zA-Z0-9.-]{0,253})(:[0-9]{1,5})?$"
SAFE_NAME_RE = r"^[a-zA-Z0-9_.@-]{1,128}$"


class ServerCreate(ORMModel):
    name: str = Field(min_length=1, max_length=128)
    hostname: str = Field(min_length=1, max_length=255, pattern=HOSTNAME_RE)
    description: str | None = Field(default=None, max_length=2000)
    group_name: str | None = Field(default=None, max_length=64)
    tags: list[str] = Field(default_factory=list, max_length=32)
    transport_preference: TransportPreference = TransportPreference.AUTO


class ServerUpdate(ORMModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    hostname: str | None = Field(default=None, min_length=1, max_length=255, pattern=HOSTNAME_RE)
    description: str | None = Field(default=None, max_length=2000)
    group_name: str | None = Field(default=None, max_length=64)
    tags: list[str] | None = None
    transport_preference: TransportPreference | None = None
    is_active: bool | None = None


class SshConfigIn(ORMModel):
    username: str = Field(min_length=1, max_length=64, pattern=SAFE_NAME_RE)
    port: int = Field(default=22, ge=1, le=65535)
    private_key: str | None = Field(default=None, max_length=20000)
    private_key_passphrase: str | None = Field(default=None, max_length=512)
    password: str | None = Field(default=None, max_length=512)
    use_sudo: bool = False
    # Pin the host key explicitly captured by the operator.
    host_key_b64: str | None = Field(default=None, max_length=8192)
    host_key_type: str | None = Field(default=None, max_length=32)


class SshConfigOut(ORMModel):
    username: str
    port: int
    auth_method: str
    use_sudo: bool
    has_private_key: bool
    has_password: bool
    host_fingerprint: str | None
    host_key_verified_at: datetime | None
    last_tested_at: datetime | None
    last_test_ok: bool | None
    last_test_error: str | None


class AgentOut(ORMModel):
    id: uuid.UUID
    name: str
    status: AgentStatus
    version: str | None
    platform: str | None
    collectors: list[str]
    capabilities: list[str]
    enabled: bool
    last_heartbeat_at: datetime | None
    last_telemetry_at: datetime | None
    enrolled_at: datetime | None


class ServerOut(ORMModel):
    id: uuid.UUID
    name: str
    hostname: str
    description: str | None
    group_name: str | None
    tags: list[str]
    status: ServerStatus
    transport_preference: TransportPreference
    os_name: str | None
    kernel_version: str | None
    architecture: str | None
    last_seen_at: datetime | None
    last_error: str | None
    is_active: bool
    created_at: datetime
    agent: AgentOut | None = None
    has_ssh: bool = False
    active_transport: str | None = None


class ServerHealth(ORMModel):
    server_id: uuid.UUID
    status: ServerStatus
    agent_status: AgentStatus | None
    agent_last_heartbeat_at: datetime | None
    ssh_configured: bool
    ssh_last_test_ok: bool | None
    active_transport: str | None
    last_metric_at: datetime | None
    issues: list[str] = []


class ConnectionTestResult(ORMModel):
    ok: bool
    transport: str
    latency_ms: int | None = None
    message: str
    details: dict[str, Any] = {}


class EnrollmentCreate(ORMModel):
    name: str | None = Field(default=None, max_length=128)
    ttl_minutes: int = Field(default=60, ge=5, le=1440)


class EnrollmentOut(ORMModel):
    enrollment_token: str
    expires_at: datetime
    server_id: uuid.UUID
    api_url_hint: str


class AgentEnrollRequest(ORMModel):
    enrollment_token: str = Field(min_length=16, max_length=256)
    agent_name: str = Field(min_length=1, max_length=128)
    version: str = Field(default="0.0.0", max_length=32)
    platform: str = Field(default="linux", max_length=64)
    hostname: str = Field(default="", max_length=255)
    collectors: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)


class AgentEnrollResponse(ORMModel):
    agent_id: uuid.UUID
    server_id: uuid.UUID
    agent_secret: str
    heartbeat_interval: int
    collection_interval: int
    enabled_collectors: list[str]


class HeartbeatRequest(ORMModel):
    agent_version: str | None = Field(default=None, max_length=32)
    uptime_seconds: int | None = None
    load1: float | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)


class TelemetryRequest(ORMModel):
    collected_at: datetime | None = None
    metrics: dict[str, Any]
    processes: list[dict[str, Any]] | None = Field(default=None, max_length=2000)
    services: list[dict[str, Any]] | None = Field(default=None, max_length=2000)
    docker: list[dict[str, Any]] | None = Field(default=None, max_length=1000)

    @field_validator("collected_at")
    @classmethod
    def _tz_required(cls, v: datetime | None) -> datetime | None:
        if v is not None and v.tzinfo is None:
            raise ValueError("collected_at must be timezone-aware (UTC)")
        return v


class AgentTaskResult(ORMModel):
    status: str = Field(pattern="^(succeeded|failed)$")
    result: dict[str, Any] | None = None
    error: str | None = None
    duration_ms: int | None = None


class AgentTaskOut(ORMModel):
    job_id: uuid.UUID
    operation: str
    params: dict[str, Any]
    timeout_seconds: int
    lease_expires_at: datetime
