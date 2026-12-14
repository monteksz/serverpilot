"""Explicit status/type enumerations shared by models and schemas."""

from __future__ import annotations

from enum import StrEnum


class RoleEnum(StrEnum):
    ADMIN = "admin"
    OPERATOR = "operator"
    VIEWER = "viewer"


class TransportKind(StrEnum):
    AGENT = "agent"
    SSH = "ssh"


class TransportPreference(StrEnum):
    AUTO = "auto"      # agent first, SSH fallback
    AGENT_ONLY = "agent_only"
    SSH_ONLY = "ssh_only"


class AgentStatus(StrEnum):
    PENDING = "pending"
    ONLINE = "online"
    OFFLINE = "offline"
    DISABLED = "disabled"


class ServerStatus(StrEnum):
    UNKNOWN = "unknown"
    ONLINE = "online"
    DEGRADED = "degraded"
    OFFLINE = "offline"


class JobStatus(StrEnum):
    QUEUED = "queued"
    AWAITING_APPROVAL = "awaiting_approval"
    DISPATCHED = "dispatched"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    UNCERTAIN = "uncertain"


TERMINAL_JOB_STATUSES = {
    JobStatus.SUCCEEDED,
    JobStatus.FAILED,
    JobStatus.CANCELLED,
    JobStatus.EXPIRED,
}


class ApprovalDecision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"


class AlertSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class AlertStatus(StrEnum):
    FIRING = "firing"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


class AlertMetric(StrEnum):
    CPU_PERCENT = "cpu_percent"
    MEMORY_PERCENT = "memory_percent"
    SWAP_PERCENT = "swap_percent"
    DISK_PERCENT = "disk_percent"
    LOAD1 = "load1"
    SERVER_OFFLINE = "server_offline"
    AGENT_OFFLINE = "agent_offline"
    SSH_FAILURE = "ssh_failure"
    SERVICE_DOWN = "service_down"
    CONTAINER_STOPPED = "container_stopped"


class Comparison(StrEnum):
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    EQ = "eq"


class MetricSource(StrEnum):
    AGENT = "agent"
    SSH = "ssh"
    MANUAL = "manual"


class NotificationChannel(StrEnum):
    TELEGRAM = "telegram"
    WEBHOOK = "webhook"


class NotificationStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


class AIProviderKind(StrEnum):
    OLLAMA = "ollama"
    OPENAI_COMPATIBLE = "openai_compatible"


class MessageRole(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
