"""CPU collector."""

from __future__ import annotations

import os
from typing import Any

import psutil


def collect() -> dict[str, Any]:
    try:
        percent = psutil.cpu_percent(interval=0.3)
    except Exception:
        percent = None
    data: dict[str, Any] = {
        "cpu_percent": percent,
        "cpu_count": psutil.cpu_count(logical=True),
    }
    try:
        data["cpu_per_core"] = psutil.cpu_percent(interval=0, percpu=True)
    except Exception:
        data["cpu_per_core"] = None
    try:
        freq = psutil.cpu_freq()
        data["cpu_freq_mhz"] = round(freq.current, 1) if freq else None
    except Exception:
        data["cpu_freq_mhz"] = None
    try:
        load1, load5, load15 = os.getloadavg()
        data.update(load1=round(load1, 2), load5=round(load5, 2), load15=round(load15, 2))
    except (OSError, AttributeError):
        pass
    return data
