"""Collector registry.

Each collector is imported lazily so a missing optional dependency (for example the
Docker SDK) never prevents the agent from starting.
"""

from __future__ import annotations

import importlib
from typing import Any, Callable

COLLECTOR_MODULES = {
    "cpu": "serverpilot_agent.collectors.cpu",
    "memory": "serverpilot_agent.collectors.memory",
    "disk": "serverpilot_agent.collectors.disk",
    "network": "serverpilot_agent.collectors.network",
    "system": "serverpilot_agent.collectors.system",
    "processes": "serverpilot_agent.collectors.processes",
    "services": "serverpilot_agent.collectors.services",
    "docker": "serverpilot_agent.collectors.docker",
}

METRIC_COLLECTORS = ("cpu", "memory", "disk", "network", "system")


def get(name: str) -> Any:
    if name not in COLLECTOR_MODULES:
        raise KeyError(f"unknown collector '{name}'")
    return importlib.import_module(COLLECTOR_MODULES[name])


def collect_metrics(enabled: tuple[str, ...] | list[str]) -> dict[str, Any]:
    """Collect metric modules.

    `system` is always collected: the API needs host identity (hostname, OS, kernel,
    uptime) to render a server, and the probe is a handful of syscalls.
    """
    payload: dict[str, Any] = {}
    effective = set(enabled) | {"system"}
    for name in METRIC_COLLECTORS:
        if name not in effective:
            continue
        try:
            payload.update(get(name).collect())
        except Exception as exc:  # a broken collector must not stop the others
            payload[f"{name}_error"] = str(exc)[:200]
    try:
        if "cpu" in enabled:
            temps = get("system").temperatures()
            if temps:
                payload["temperatures"] = temps
    except Exception:
        pass
    return payload


def collect_snapshots(enabled: tuple[str, ...] | list[str], process_limit: int = 25) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "processes" in enabled:
        try:
            out["processes"] = get("processes").collect(process_limit)["processes"]
        except Exception:
            out["processes"] = []
    if "services" in enabled:
        try:
            result = get("services").collect()
            out["services"] = result.get("services", []) if result.get("available") else None
        except Exception:
            out["services"] = None
    if "docker" in enabled:
        try:
            result = get("docker").collect()
            out["docker"] = result.get("containers", []) if result.get("available") else None
        except Exception:
            out["docker"] = None
    return out
