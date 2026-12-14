"""Host information collector."""

from __future__ import annotations

import os
import platform
import time
from typing import Any

import psutil


def _os_name() -> str | None:
    try:
        with open("/etc/os-release", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("PRETTY_NAME="):
                    return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return platform.platform()


def collect() -> dict[str, Any]:
    try:
        boot = psutil.boot_time()
    except Exception:
        boot = None
    return {
        "hostname": platform.node(),
        "os_name": _os_name(),
        "kernel_version": platform.release(),
        "architecture": platform.machine(),
        "boot_time": int(boot) if boot else None,
        "uptime_seconds": int(time.time() - boot) if boot else None,
    }


def temperatures() -> dict[str, float]:
    """Optional: hardware sensors are frequently unavailable in VMs."""
    try:
        raw = psutil.sensors_temperatures() or {}
    except Exception:
        return {}
    out: dict[str, float] = {}
    for name, entries in raw.items():
        for entry in entries:
            if entry.current is not None:
                out[name] = round(entry.current, 1)
                break
    return out
