from __future__ import annotations

from typing import Any

from pydantic import Field

from serverpilot.schemas.common import ORMModel


class AgentSettingsIn(ORMModel):
    collection_interval_seconds: int = Field(default=30, ge=10, le=600)
    heartbeat_interval_seconds: int = Field(default=20, ge=5, le=300)
    enabled_collectors: list[str] = Field(
        default_factory=lambda: ["cpu", "memory", "disk", "network", "processes", "services", "docker"]
    )


class RetentionSettingsIn(ORMModel):
    metrics_retention_days: int = Field(default=30, ge=1, le=365)
    process_snapshot_retention_hours: int = Field(default=24, ge=1, le=720)


class PreferencesIn(ORMModel):
    timezone: str | None = Field(default=None, max_length=64)
    theme: str | None = Field(default=None, max_length=16)


class SettingsOut(ORMModel):
    agent: dict[str, Any]
    retention: dict[str, Any]
    preferences: dict[str, Any]
