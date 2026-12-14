"""Process collector.

Processes that exit mid-iteration are skipped rather than aborting the collection.
"""

from __future__ import annotations

from typing import Any

import psutil

ATTRIBUTES = ["pid", "name", "username", "cpu_percent", "memory_percent", "memory_info", "status"]


def collect(limit: int = 25) -> dict[str, Any]:
    processes: list[dict[str, Any]] = []
    total = 0
    for proc in psutil.process_iter(ATTRIBUTES):
        try:
            info = proc.info
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        total += 1
        memory_info = info.get("memory_info")
        processes.append(
            {
                "pid": info["pid"],
                "name": (info.get("name") or "?")[:128],
                "username": info.get("username"),
                "cpu_percent": round(info.get("cpu_percent") or 0.0, 2),
                "memory_percent": round(info.get("memory_percent") or 0.0, 2),
                "memory_rss_bytes": getattr(memory_info, "rss", None),
                "status": info.get("status"),
            }
        )
    processes.sort(
        key=lambda item: (item["cpu_percent"] or 0, item["memory_percent"] or 0), reverse=True
    )
    return {"processes": processes[:limit], "count": total}
