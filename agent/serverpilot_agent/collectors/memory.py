"""Memory and swap collector."""

from __future__ import annotations

from typing import Any

import psutil


def collect() -> dict[str, Any]:
    vm = psutil.virtual_memory()
    swap = psutil.swap_memory()
    return {
        "memory_total": vm.total,
        "memory_used": vm.used,
        "memory_available": vm.available,
        "memory_percent": vm.percent,
        "swap_total": swap.total,
        "swap_used": swap.used,
        "swap_percent": swap.percent,
    }
