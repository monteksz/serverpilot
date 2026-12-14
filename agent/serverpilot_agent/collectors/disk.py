"""Filesystem and disk I/O collector."""

from __future__ import annotations

import os
import shutil
from typing import Any

import psutil


def collect() -> dict[str, Any]:
    """One entry per distinct filesystem.

    Containers and bind-mounted setups report the same device at many mount points
    (and even single files such as /etc/hosts), which would both duplicate rows and
    inflate the totals. We keep the first mount seen per device and skip anything
    that is not a real, non-empty filesystem.
    """
    filesystems: list[dict[str, Any]] = []
    total = used = 0
    seen_devices: set[str] = set()
    try:
        partitions = psutil.disk_partitions(all=False)
    except Exception:
        partitions = []
    for part in partitions:
        if not part.device or part.device in seen_devices:
            continue
        if not os.path.isdir(part.mountpoint):
            continue
        try:
            usage = shutil.disk_usage(part.mountpoint)
        except (PermissionError, OSError):
            continue
        if usage.total <= 0:
            continue
        seen_devices.add(part.device)
        filesystems.append(
            {
                "mount": part.mountpoint,
                "device": part.device,
                "fstype": part.fstype,
                "total": usage.total,
                "used": usage.used,
                "free": usage.free,
                "percent": round(usage.used / usage.total * 100, 2) if usage.total else None,
            }
        )
        total += usage.total
        used += usage.used

    # Containers and several VPS images boot on an overlay/bind root that
    # `psutil.disk_partitions(all=False)` omits entirely, which reported 0 bytes of disk.
    # Fall back to the root filesystem so a host is never "disksless" by accident.
    if total == 0 or not any(fs["mount"] == "/" for fs in filesystems):
        try:
            root_usage = shutil.disk_usage("/")
        except OSError:
            root_usage = None
        if root_usage is not None and root_usage.total > 0:
            fstype = None
            try:
                with open("/proc/mounts") as fh:
                    for line in fh:
                        fields = line.split()
                        if len(fields) >= 3 and fields[1] == "/":
                            fstype = fields[2]
                            break
            except OSError:
                fstype = None
            if not any(fs["mount"] == "/" for fs in filesystems):
                filesystems.append(
                    {
                        "mount": "/",
                        "device": "rootfs",
                        "fstype": fstype or "unknown",
                        "total": root_usage.total,
                        "used": root_usage.used,
                        "free": root_usage.free,
                        "percent": round(root_usage.used / root_usage.total * 100, 2),
                    }
                )
            if total == 0:
                total = root_usage.total
                used = root_usage.used

    filesystems.sort(key=lambda item: item["total"], reverse=True)
    data: dict[str, Any] = {
        "filesystems": filesystems,
        "disk_total": total,
        "disk_used": used,
        "disk_percent": round(used / total * 100, 2) if total else None,
    }
    try:
        counters = psutil.disk_io_counters()
        if counters:
            data["disk_read_bytes"] = counters.read_bytes
            data["disk_write_bytes"] = counters.write_bytes
    except Exception:
        pass
    return data
