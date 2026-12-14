"""Time-series style monitoring tables."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Enum as SAEnum, BigInteger, Float, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from serverpilot.db.base import Base, UUIDPrimaryKey
from serverpilot.db.types import GUID, JSONType
from serverpilot.models.enums import MetricSource


class ServerMetrics(UUIDPrimaryKey, Base):
    __tablename__ = "server_metrics"
    __table_args__ = (
        Index("ix_server_metrics_server_ts", "server_id", "ts"),
        Index("ix_server_metrics_ts", "ts"),
    )

    server_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("servers.id", ondelete="CASCADE"), nullable=False
    )
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source: Mapped[MetricSource] = mapped_column(
        SAEnum(MetricSource, name="metric_source", native_enum=False, length=16),
        default=MetricSource.AGENT,
        nullable=False,
    )

    cpu_percent: Mapped[float | None] = mapped_column(Float)
    cpu_per_core: Mapped[list[float] | None] = mapped_column(JSONType)
    cpu_count: Mapped[int | None] = mapped_column(Integer)
    cpu_freq_mhz: Mapped[float | None] = mapped_column(Float)
    load1: Mapped[float | None] = mapped_column(Float)
    load5: Mapped[float | None] = mapped_column(Float)
    load15: Mapped[float | None] = mapped_column(Float)

    memory_total: Mapped[int | None] = mapped_column(BigInteger)
    memory_used: Mapped[int | None] = mapped_column(BigInteger)
    memory_available: Mapped[int | None] = mapped_column(BigInteger)
    memory_percent: Mapped[float | None] = mapped_column(Float)
    swap_total: Mapped[int | None] = mapped_column(BigInteger)
    swap_used: Mapped[int | None] = mapped_column(BigInteger)
    swap_percent: Mapped[float | None] = mapped_column(Float)

    disk_total: Mapped[int | None] = mapped_column(BigInteger)
    disk_used: Mapped[int | None] = mapped_column(BigInteger)
    disk_percent: Mapped[float | None] = mapped_column(Float)
    filesystems: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONType)
    disk_read_bytes: Mapped[int | None] = mapped_column(BigInteger)
    disk_write_bytes: Mapped[int | None] = mapped_column(BigInteger)

    net_rx_bytes: Mapped[int | None] = mapped_column(BigInteger)
    net_tx_bytes: Mapped[int | None] = mapped_column(BigInteger)
    net_rx_rate: Mapped[float | None] = mapped_column(Float)
    net_tx_rate: Mapped[float | None] = mapped_column(Float)
    interfaces: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONType)

    uptime_seconds: Mapped[int | None] = mapped_column(Integer)
    boot_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    hostname: Mapped[str | None] = mapped_column(String(255))
    os_name: Mapped[str | None] = mapped_column(String(128))
    kernel_version: Mapped[str | None] = mapped_column(String(128))
    architecture: Mapped[str | None] = mapped_column(String(32))
    temperatures: Mapped[dict[str, Any] | None] = mapped_column(JSONType)


class ProcessSnapshot(UUIDPrimaryKey, Base):
    __tablename__ = "process_snapshots"
    __table_args__ = (Index("ix_process_snapshots_server_ts", "server_id", "ts"),)

    server_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("servers.id", ondelete="CASCADE"), nullable=False
    )
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    pid: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    username: Mapped[str | None] = mapped_column(String(64))
    cpu_percent: Mapped[float | None] = mapped_column(Float)
    memory_percent: Mapped[float | None] = mapped_column(Float)
    memory_rss_bytes: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str | None] = mapped_column(String(16))


class ServiceSnapshot(UUIDPrimaryKey, Base):
    __tablename__ = "service_snapshots"
    __table_args__ = (Index("ix_service_snapshots_server_ts", "server_id", "ts"),)

    server_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("servers.id", ondelete="CASCADE"), nullable=False
    )
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(String(255))
    load_state: Mapped[str | None] = mapped_column(String(32))
    active_state: Mapped[str | None] = mapped_column(String(32))
    sub_state: Mapped[str | None] = mapped_column(String(32))
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    unit_file_state: Mapped[str | None] = mapped_column(String(32))


class DockerContainer(UUIDPrimaryKey, Base):
    __tablename__ = "docker_containers"
    __table_args__ = (
        Index("ix_docker_containers_server", "server_id"),
        Index("ix_docker_containers_unique", "server_id", "container_id", unique=True),
    )

    server_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("servers.id", ondelete="CASCADE"), nullable=False
    )
    container_id: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    image: Mapped[str | None] = mapped_column(String(255))
    state: Mapped[str | None] = mapped_column(String(32))
    status_text: Mapped[str | None] = mapped_column(String(128))
    restart_count: Mapped[int | None] = mapped_column(Integer)
    cpu_percent: Mapped[float | None] = mapped_column(Float)
    memory_usage_bytes: Mapped[int | None] = mapped_column(BigInteger)
    memory_limit_bytes: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    labels: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
