from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from serverpilot.schemas.common import ORMModel


class MetricPoint(ORMModel):
    ts: datetime
    cpu_percent: float | None = None
    memory_percent: float | None = None
    swap_percent: float | None = None
    disk_percent: float | None = None
    load1: float | None = None
    net_rx_rate: float | None = None
    net_tx_rate: float | None = None


class MetricSample(ORMModel):
    id: uuid.UUID
    server_id: uuid.UUID
    ts: datetime
    source: str
    cpu_percent: float | None = None
    cpu_per_core: list[float] | None = None
    cpu_count: int | None = None
    cpu_freq_mhz: float | None = None
    load1: float | None = None
    load5: float | None = None
    load15: float | None = None
    memory_total: int | None = None
    memory_used: int | None = None
    memory_available: int | None = None
    memory_percent: float | None = None
    swap_total: int | None = None
    swap_used: int | None = None
    swap_percent: float | None = None
    disk_total: int | None = None
    disk_used: int | None = None
    disk_percent: float | None = None
    filesystems: list[dict[str, Any]] | None = None
    disk_read_bytes: int | None = None
    disk_write_bytes: int | None = None
    net_rx_bytes: int | None = None
    net_tx_bytes: int | None = None
    net_rx_rate: float | None = None
    net_tx_rate: float | None = None
    interfaces: list[dict[str, Any]] | None = None
    uptime_seconds: int | None = None
    boot_time: datetime | None = None
    hostname: str | None = None
    os_name: str | None = None
    kernel_version: str | None = None
    architecture: str | None = None
    temperatures: dict[str, Any] | None = None


class HistoryRange(ORMModel):
    server_id: uuid.UUID | None = None
    range: Literal["1h", "6h", "24h", "7d", "30d", "custom"] = "1h"
    start: datetime | None = None
    end: datetime | None = None
    interval: Literal["raw", "1m", "5m", "15m", "1h", "1d"] = "raw"
    limit: int = Field(default=600, ge=1, le=5000)


class HistorySeries(ORMModel):
    server_id: uuid.UUID
    start: datetime
    end: datetime
    interval: str
    points: list[MetricPoint]
    summary: dict[str, float | None]


class ProcessOut(ORMModel):
    pid: int
    name: str
    username: str | None = None
    cpu_percent: float | None = None
    memory_percent: float | None = None
    memory_rss_bytes: int | None = None
    status: str | None = None


class ServiceOut(ORMModel):
    name: str
    description: str | None = None
    load_state: str | None = None
    active_state: str | None = None
    sub_state: str | None = None
    is_active: bool = False
    unit_file_state: str | None = None


class ContainerOut(ORMModel):
    id: str
    container_id: str
    name: str
    image: str | None = None
    state: str | None = None
    status_text: str | None = None
    restart_count: int | None = None
    cpu_percent: float | None = None
    memory_usage_bytes: int | None = None
    memory_limit_bytes: int | None = None
    updated_at: datetime | None = None


class OverviewServer(ORMModel):
    id: uuid.UUID
    name: str
    hostname: str
    status: str
    group_name: str | None = None
    agent_status: str | None = None
    cpu_percent: float | None = None
    memory_percent: float | None = None
    disk_percent: float | None = None
    load1: float | None = None
    last_seen_at: datetime | None = None


class OverviewResponse(ORMModel):
    total_servers: int
    online_servers: int
    offline_servers: int
    degraded_servers: int
    cpu_average: float | None
    memory_average: float | None
    disk_average: float | None
    active_alerts: int
    critical_alerts: int
    servers: list[OverviewServer]
    recent_alerts: list[dict[str, Any]] = []
    recent_executions: list[dict[str, Any]] = []
    generated_at: datetime
