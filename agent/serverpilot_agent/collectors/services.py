"""systemd service collector (degrades gracefully without systemd)."""

from __future__ import annotations

import re
import subprocess
from typing import Any

UNIT_RE = re.compile(r"^[A-Za-z0-9:_.@\\-]+\\.(service|socket|target|timer|mount|path|slice|scope)$")
LOAD_STATES = {"loaded", "not-found", "masked", "error", "bad-setting", "stub"}
NOTICE_MARKERS = ("System has not been booted", "Failed to connect to bus")


def available() -> bool:
    try:
        return subprocess.run(
            ["systemctl", "--version"], capture_output=True, timeout=5
        ).returncode == 0
    except (FileNotFoundError, subprocess.SubprocessError):
        return False


def collect() -> dict[str, Any]:
    if not available():
        return {"services": [], "available": False, "reason": "systemd not detected"}
    try:
        result = subprocess.run(
            ["systemctl", "list-units", "--type=service", "--all", "--no-pager",
             "--no-legend", "--plain"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except subprocess.SubprocessError as exc:
        return {"services": [], "available": False, "reason": str(exc)[:200]}
    if any(marker in result.stdout for marker in NOTICE_MARKERS):
        return {"services": [], "available": False, "reason": "systemd is not running (container?)"}
    services: list[dict[str, Any]] = []
    for line in result.stdout.splitlines():
        parts = line.split(None, 4)
        if len(parts) < 4:
            continue
        name, load_state, active_state, sub_state = parts[:4]
        if not UNIT_RE.match(name) or load_state not in LOAD_STATES:
            continue
        description = parts[4] if len(parts) > 4 else ""
        services.append(
            {
                "name": name[:128],
                "load_state": load_state[:32],
                "active_state": active_state[:32],
                "sub_state": sub_state[:32],
                "description": description[:255],
                "is_active": active_state == "active",
            }
        )
    return {"services": services, "available": True}


def status(unit: str) -> dict[str, Any]:
    result = subprocess.run(
        ["systemctl", "show", unit, "--no-pager",
         "--property=ActiveState,SubState,LoadState,Description,UnitFileState"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    props: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            props[key] = value
    return {
        "name": unit,
        "load_state": props.get("LoadState"),
        "active_state": props.get("ActiveState"),
        "sub_state": props.get("SubState"),
        "description": props.get("Description"),
        "unit_file_state": props.get("UnitFileState"),
        "is_active": props.get("ActiveState") == "active",
    }
