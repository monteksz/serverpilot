"""Registered operation catalog for the agent side.

The agent executes nothing that is not listed here, and every handler validates its
own inputs. There is deliberately no generic shell execution operation.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from serverpilot_agent.collectors import collect_metrics, collect_snapshots, get

SAFE_UNIT = re.compile(r"^[A-Za-z0-9_.@-]{1,128}$")
SAFE_CONTAINER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


class OperationError(Exception):
    pass


def _unit(params: dict[str, Any]) -> str:
    name = str(params.get("name") or "")
    if not SAFE_UNIT.match(name):
        raise OperationError("invalid systemd unit name")
    return name


def _container(params: dict[str, Any]) -> str:
    cid = str(params.get("id") or "")
    if not SAFE_CONTAINER.match(cid):
        raise OperationError("invalid container id")
    return cid


def op_get_system_metrics(params: dict[str, Any], enabled: tuple[str, ...]) -> dict[str, Any]:
    return collect_metrics(enabled)


def op_get_system_info(params: dict[str, Any], enabled: tuple[str, ...]) -> dict[str, Any]:
    return get("system").collect()


def op_get_processes(params: dict[str, Any], enabled: tuple[str, ...]) -> dict[str, Any]:
    limit = int(params.get("limit", 25))
    limit = max(1, min(limit, 200))
    return get("processes").collect(limit)


def op_get_services(params: dict[str, Any], enabled: tuple[str, ...]) -> dict[str, Any]:
    return get("services").collect()


def op_get_service_status(params: dict[str, Any], enabled: tuple[str, ...]) -> dict[str, Any]:
    return get("services").status(_unit(params))


def op_get_docker_containers(params: dict[str, Any], enabled: tuple[str, ...]) -> dict[str, Any]:
    return get("docker").collect()


def op_get_container_logs(params: dict[str, Any], enabled: tuple[str, ...]) -> dict[str, Any]:
    tail = max(1, min(int(params.get("tail", 200)), 2000))
    return get("docker").logs(_container(params), tail)


def _service_action(action: str) -> Callable[[dict[str, Any], tuple[str, ...]], dict[str, Any]]:
    def handler(params: dict[str, Any], enabled: tuple[str, ...]) -> dict[str, Any]:
        import subprocess

        unit = _unit(params)
        result = subprocess.run(
            ["systemctl", action, unit], capture_output=True, text=True, timeout=60
        )
        if result.returncode != 0:
            raise OperationError(
                f"systemctl {action} {unit} failed: {result.stderr.strip()[:300]}"
            )
        return {"name": unit, "action": action, "stdout": result.stdout.strip()[:2000]}

    return handler


def _container_action(action: str) -> Callable[[dict[str, Any], tuple[str, ...]], dict[str, Any]]:
    def handler(params: dict[str, Any], enabled: tuple[str, ...]) -> dict[str, Any]:
        cid = _container(params)
        result = get("docker").restart(cid) if action == "restart" else _docker_simple(action, cid)
        if not result.get("ok", True):
            raise OperationError(f"docker {action} {cid} failed")
        return {"id": cid, "action": action}

    return handler


def _docker_simple(action: str, cid: str) -> dict[str, Any]:
    import subprocess

    result = subprocess.run(
        ["docker", action, cid], capture_output=True, text=True, timeout=90
    )
    return {"ok": result.returncode == 0, "output": result.stdout[:2000]}


OPERATIONS: dict[str, Callable[[dict[str, Any], tuple[str, ...]], dict[str, Any]]] = {
    "get_system_metrics": op_get_system_metrics,
    "get_system_info": op_get_system_info,
    "get_processes": op_get_processes,
    "get_services": op_get_services,
    "get_service_status": op_get_service_status,
    "get_docker_containers": op_get_docker_containers,
    "get_container_logs": op_get_container_logs,
    "start_service": _service_action("start"),
    "stop_service": _service_action("stop"),
    "restart_service": _service_action("restart"),
    "start_container": _container_action("start"),
    "stop_container": _container_action("stop"),
    "restart_container": _container_action("restart"),
}

CAPABILITIES = tuple(sorted(OPERATIONS))


def execute(operation: str, params: dict[str, Any], enabled: tuple[str, ...]) -> dict[str, Any]:
    handler = OPERATIONS.get(operation)
    if handler is None:
        raise OperationError(f"operation '{operation}' is not registered on this agent")
    return handler(params or {}, enabled)
