"""Docker collector. Uses the Docker SDK when installed, else the CLI, else reports
that Docker is unavailable - never raises."""

from __future__ import annotations

import json
import subprocess
from typing import Any


def _cli(*args: str, timeout: int = 15) -> tuple[int, str]:
    try:
        result = subprocess.run(
            ["docker", *args], capture_output=True, text=True, timeout=timeout
        )
        return result.returncode, result.stdout
    except (FileNotFoundError, subprocess.SubprocessError):
        return 127, ""


def available() -> bool:
    code, out = _cli("version", "--format", "{{.Server.Version}}")
    return code == 0 and bool(out.strip())


def collect() -> dict[str, Any]:
    if not available():
        return {"available": False, "containers": [], "reason": "docker not available"}
    fmt = "{{.ID}}\t{{.Names}}\t{{.Image}}\t{{.State}}\t{{.Status}}\t{{.CreatedAt}}"
    code, out = _cli("ps", "-a", "--no-trunc", "--format", fmt)
    if code != 0:
        return {"available": False, "containers": [], "reason": "docker ps failed"}
    containers: list[dict[str, Any]] = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 5:
            continue
        containers.append(
            {
                "container_id": parts[0][:64],
                "name": parts[1][:128],
                "image": parts[2][:255],
                "state": parts[3][:32],
                "status_text": parts[4][:128],
            }
        )
    return {"available": True, "containers": containers}


def logs(container: str, tail: int = 200) -> dict[str, Any]:
    code, out = _cli("logs", "--tail", str(tail), container)
    return {"id": container, "tail": tail, "logs": out[-200_000:]}


def restart(container: str) -> dict[str, Any]:
    code, out = _cli("restart", container, timeout=90)
    return {"id": container, "action": "restart", "ok": code == 0, "output": out[:2000]}
