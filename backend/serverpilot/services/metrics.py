"""Metric ingestion, normalization, retention and historical queries."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from serverpilot.core.security import utcnow
from serverpilot.models import DockerContainer, ProcessSnapshot, Server, ServerMetrics, ServiceSnapshot
from serverpilot.models.enums import MetricSource, ServerStatus

RANGE_TO_DELTA: dict[str, timedelta] = {
    "1h": timedelta(hours=1),
    "6h": timedelta(hours=6),
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
}

# Bucket widths in seconds for aggregated history.
INTERVAL_SECONDS: dict[str, int] = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "1h": 3600,
    "1d": 86400,
}

AUTO_INTERVAL_BY_RANGE: dict[str, str] = {
    "1h": "raw",
    "6h": "1m",
    "24h": "5m",
    "7d": "15m",
    "30d": "1h",
}


def _as_utc(value: datetime | None) -> datetime:
    if value is None:
        return utcnow()
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def normalize_metrics(raw: dict[str, Any], previous: ServerMetrics | None) -> dict[str, Any]:
    """Map agent/SSH payload keys onto column values, deriving rates from deltas."""
    out: dict[str, Any] = {}
    numeric_int = {
        "cpu_count", "memory_total", "memory_used", "memory_available", "swap_total",
        "swap_used", "disk_total", "disk_used", "disk_read_bytes", "disk_write_bytes",
        "net_rx_bytes", "net_tx_bytes", "uptime_seconds",
    }
    numeric_float = {
        "cpu_percent", "cpu_freq_mhz", "load1", "load5", "load15", "memory_percent",
        "swap_percent", "disk_percent",
    }
    text_fields = {"hostname", "os_name", "kernel_version", "architecture"}
    json_fields = {"cpu_per_core", "filesystems", "interfaces", "temperatures"}

    for key in numeric_int:
        if raw.get(key) is not None:
            try:
                out[key] = int(raw[key])
            except (TypeError, ValueError):
                pass
    for key in numeric_float:
        if raw.get(key) is not None:
            try:
                out[key] = float(raw[key])
            except (TypeError, ValueError):
                pass
    for key in text_fields:
        if raw.get(key) is not None:
            out[key] = str(raw[key])[:255]
    for key in json_fields:
        if raw.get(key) is not None:
            out[key] = raw[key]

    if raw.get("boot_time") is not None:
        try:
            out["boot_time"] = datetime.fromtimestamp(int(raw["boot_time"]), tz=UTC)
        except (TypeError, ValueError, OSError):
            pass

    # Derive throughput from counter deltas against the previous sample.
    if previous is not None:
        sample_ts = _as_utc(raw.get("ts"))
        elapsed = max((sample_ts - _as_utc(previous.ts)).total_seconds(), 0.001)
        if out.get("net_rx_bytes") is not None and previous.net_rx_bytes is not None:
            delta = out["net_rx_bytes"] - previous.net_rx_bytes
            out["net_rx_rate"] = round(max(delta, 0) / elapsed, 2)
        if out.get("net_tx_bytes") is not None and previous.net_tx_bytes is not None:
            delta = out["net_tx_bytes"] - previous.net_tx_bytes
            out["net_tx_rate"] = round(max(delta, 0) / elapsed, 2)
    return out


async def latest_metrics(db: AsyncSession, server_id: uuid.UUID) -> ServerMetrics | None:
    return (
        await db.execute(
            select(ServerMetrics)
            .where(ServerMetrics.server_id == server_id)
            .order_by(ServerMetrics.ts.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def ingest_metrics(
    db: AsyncSession,
    server: Server,
    raw: dict[str, Any],
    *,
    source: MetricSource,
    collected_at: datetime | None = None,
) -> ServerMetrics:
    previous = await latest_metrics(db, server.id)
    sample_ts = _as_utc(collected_at or raw.get("ts"))
    payload = dict(raw)
    payload["ts"] = sample_ts
    values = normalize_metrics(payload, previous)
    row = ServerMetrics(server_id=server.id, ts=sample_ts, source=source, **values)
    db.add(row)

    server.last_seen_at = utcnow()
    server.status = ServerStatus.ONLINE
    if values.get("os_name"):
        server.os_name = values["os_name"]
    if values.get("kernel_version"):
        server.kernel_version = values["kernel_version"]
    if values.get("architecture"):
        server.architecture = values["architecture"]
    await db.flush()
    return row


async def replace_process_snapshot(
    db: AsyncSession, server_id: uuid.UUID, ts: datetime, processes: list[dict[str, Any]]
) -> int:
    """Processes are a *current view*, not a history: the new collection replaces it."""
    await db.execute(delete(ProcessSnapshot).where(ProcessSnapshot.server_id == server_id))
    rows = []
    for proc in processes[:2000]:
        try:
            rows.append(
                ProcessSnapshot(
                    server_id=server_id,
                    ts=ts,
                    pid=int(proc["pid"]),
                    name=str(proc.get("name") or "?")[:128],
                    username=(str(proc["username"])[:64] if proc.get("username") else None),
                    cpu_percent=float(proc.get("cpu_percent") or 0),
                    memory_percent=float(proc.get("memory_percent") or 0),
                    memory_rss_bytes=(
                        int(proc["memory_rss_bytes"]) if proc.get("memory_rss_bytes") else None
                    ),
                    status=(str(proc["status"])[:16] if proc.get("status") else None),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    db.add_all(rows)
    await db.flush()
    return len(rows)


async def replace_service_snapshot(
    db: AsyncSession, server_id: uuid.UUID, ts: datetime, services: list[dict[str, Any]]
) -> int:
    """Services are a current view: an empty report clears the previous snapshot."""
    await db.execute(delete(ServiceSnapshot).where(ServiceSnapshot.server_id == server_id))
    rows = []
    for svc in services[:2000]:
        name = svc.get("name")
        if not name:
            continue
        rows.append(
            ServiceSnapshot(
                server_id=server_id,
                ts=ts,
                name=str(name)[:128],
                description=(str(svc["description"])[:255] if svc.get("description") else None),
                load_state=(str(svc["load_state"])[:32] if svc.get("load_state") else None),
                active_state=(str(svc["active_state"])[:32] if svc.get("active_state") else None),
                sub_state=(str(svc["sub_state"])[:32] if svc.get("sub_state") else None),
                is_active=bool(svc.get("is_active")),
                unit_file_state=(
                    str(svc["unit_file_state"])[:32] if svc.get("unit_file_state") else None
                ),
            )
        )
    db.add_all(rows)
    await db.flush()
    return len(rows)


async def upsert_docker_containers(
    db: AsyncSession, server_id: uuid.UUID, ts: datetime, containers: list[dict[str, Any]]
) -> int:
    existing = {
        row.container_id: row
        for row in (
            await db.execute(select(DockerContainer).where(DockerContainer.server_id == server_id))
        ).scalars()
    }
    seen: set[str] = set()
    for item in containers[:1000]:
        cid = str(item.get("container_id") or item.get("id") or "")[:64]
        if not cid:
            continue
        seen.add(cid)
        row = existing.get(cid)
        if row is None:
            row = DockerContainer(server_id=server_id, container_id=cid, name=str(item.get("name") or cid)[:128])
            db.add(row)
        row.name = str(item.get("name") or cid)[:128]
        row.image = (str(item["image"])[:255] if item.get("image") else None)
        row.state = (str(item["state"])[:32] if item.get("state") else None)
        row.status_text = (str(item["status_text"])[:128] if item.get("status_text") else None)
        if item.get("restart_count") is not None:
            row.restart_count = int(item["restart_count"])
        if item.get("cpu_percent") is not None:
            row.cpu_percent = float(item["cpu_percent"])
        if item.get("memory_usage_bytes") is not None:
            row.memory_usage_bytes = int(item["memory_usage_bytes"])
        if item.get("memory_limit_bytes") is not None:
            row.memory_limit_bytes = int(item["memory_limit_bytes"])
        row.labels = item.get("labels")
        row.collected_at = ts
    # Containers that vanished locally should not linger as "running".
    for cid, row in existing.items():
        if cid not in seen:
            row.state = "removed"
            row.collected_at = ts
    await db.flush()
    return len(seen)


def resolve_range(
    range_key: str, start: datetime | None, end: datetime | None
) -> tuple[datetime, datetime, str]:
    now = utcnow()
    if range_key == "custom":
        if start is None or end is None:
            raise ValueError("custom range requires start and end")
        return _as_utc(start), _as_utc(end), "raw"
    delta = RANGE_TO_DELTA[range_key]
    return now - delta, now, AUTO_INTERVAL_BY_RANGE[range_key]


async def history(
    db: AsyncSession,
    *,
    server_id: uuid.UUID,
    start: datetime,
    end: datetime,
    interval: str,
    limit: int = 600,
) -> tuple[list[dict[str, Any]], dict[str, float | None]]:
    base = select(ServerMetrics).where(
        ServerMetrics.server_id == server_id,
        ServerMetrics.ts >= start,
        ServerMetrics.ts <= end,
    )
    if interval == "raw":
        rows = (
            await db.execute(base.order_by(ServerMetrics.ts.asc()).limit(limit))
        ).scalars().all()
        points = [_point(row) for row in rows]
    else:
        bucket = INTERVAL_SECONDS[interval]
        bucket_expr = func.to_timestamp(
            func.floor(func.extract("epoch", ServerMetrics.ts) / bucket) * bucket
        )
        stmt = (
            select(
                bucket_expr.label("bucket"),
                func.avg(ServerMetrics.cpu_percent),
                func.avg(ServerMetrics.memory_percent),
                func.avg(ServerMetrics.swap_percent),
                func.avg(ServerMetrics.disk_percent),
                func.avg(ServerMetrics.load1),
                func.avg(ServerMetrics.net_rx_rate),
                func.avg(ServerMetrics.net_tx_rate),
            )
            .where(
                ServerMetrics.server_id == server_id,
                ServerMetrics.ts >= start,
                ServerMetrics.ts <= end,
            )
            .group_by(bucket_expr)
            .order_by(bucket_expr.asc())
            .limit(limit)
        )
        rows = (await db.execute(stmt)).all()
        points = [
            {
                "ts": row[0],
                "cpu_percent": _round(row[1]),
                "memory_percent": _round(row[2]),
                "swap_percent": _round(row[3]),
                "disk_percent": _round(row[4]),
                "load1": _round(row[5]),
                "net_rx_rate": _round(row[6]),
                "net_tx_rate": _round(row[7]),
            }
            for row in rows
        ]
    summary_rows = (
        await db.execute(
            select(
                func.max(ServerMetrics.cpu_percent),
                func.max(ServerMetrics.memory_percent),
                func.max(ServerMetrics.disk_percent),
                func.avg(ServerMetrics.cpu_percent),
                func.avg(ServerMetrics.memory_percent),
                func.count(ServerMetrics.id),
            ).where(
                ServerMetrics.server_id == server_id,
                ServerMetrics.ts >= start,
                ServerMetrics.ts <= end,
            )
        )
    ).one()
    summary = {
        "cpu_peak": _round(summary_rows[0]),
        "memory_peak": _round(summary_rows[1]),
        "disk_peak": _round(summary_rows[2]),
        "cpu_average": _round(summary_rows[3]),
        "memory_average": _round(summary_rows[4]),
        "sample_count": float(summary_rows[5] or 0),
    }
    return points, summary


def _round(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def _point(row: ServerMetrics) -> dict[str, Any]:
    return {
        "ts": row.ts,
        "cpu_percent": row.cpu_percent,
        "memory_percent": row.memory_percent,
        "swap_percent": row.swap_percent,
        "disk_percent": row.disk_percent,
        "load1": row.load1,
        "net_rx_rate": row.net_rx_rate,
        "net_tx_rate": row.net_tx_rate,
    }


async def apply_retention(db: AsyncSession, *, metrics_days: int, process_hours: int) -> dict[str, int]:
    now = utcnow()
    metric_cutoff = now - timedelta(days=metrics_days)
    process_cutoff = now - timedelta(hours=process_hours)
    metrics_deleted = (
        await db.execute(delete(ServerMetrics).where(ServerMetrics.ts < metric_cutoff))
    ).rowcount or 0
    processes_deleted = (
        await db.execute(delete(ProcessSnapshot).where(ProcessSnapshot.ts < process_cutoff))
    ).rowcount or 0
    services_deleted = (
        await db.execute(delete(ServiceSnapshot).where(ServiceSnapshot.ts < process_cutoff))
    ).rowcount or 0
    return {
        "server_metrics": metrics_deleted,
        "process_snapshots": processes_deleted,
        "service_snapshots": services_deleted,
    }
