"""Persist agent identity with restrictive permissions."""

from __future__ import annotations

import json
import os
from pathlib import Path

from serverpilot_agent.config import AgentState


def load_state(path: Path) -> AgentState:
    if not path.is_file():
        return AgentState()
    try:
        raw = json.loads(path.read_text())
    except (json.JSONDecodeError, OSError):
        return AgentState()
    return AgentState(
        agent_id=raw.get("agent_id"),
        agent_secret=raw.get("agent_secret"),
        server_id=raw.get("server_id"),
        enrolled_at=raw.get("enrolled_at"),
        collectors=tuple(raw.get("collectors") or ()),
    )


def save_state(path: Path, state: AgentState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "agent_id": state.agent_id,
        "agent_secret": state.agent_secret,
        "server_id": state.server_id,
        "enrolled_at": state.enrolled_at,
        "collectors": list(state.collectors),
    }
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        json.dump(payload, handle)
    os.replace(tmp, path)
    os.chmod(path, 0o600)
