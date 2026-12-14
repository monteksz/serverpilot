"""Agent configuration.

Resolution order (later wins): defaults -> TOML file -> environment variables.
The enrollment token is never written back to the config file; the agent secret is
stored in a private state file (0600) created at enrollment time.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path

DEFAULT_COLLECTORS = ("cpu", "memory", "disk", "network", "processes", "services", "docker")

DEFAULT_CONFIG_PATHS = (
    Path("./serverpilot-agent.toml"),
    Path("/etc/serverpilot/agent.toml"),
)

STATE_PATH = Path("/var/lib/serverpilot/agent-state.json")


@dataclass
class AgentConfig:
    api_url: str = "http://127.0.0.1:8000"
    enrollment_token: str | None = None
    agent_name: str = "serverpilot-agent"
    collection_interval: int = 30
    heartbeat_interval: int = 20
    request_timeout: int = 15
    log_level: str = "INFO"
    verify_tls: bool = True
    ca_bundle: str | None = None
    enabled_collectors: tuple[str, ...] = DEFAULT_COLLECTORS
    state_path: Path = STATE_PATH
    process_limit: int = 25
    snapshot_every: int = 4
    """Send processes/services/docker every Nth telemetry tick to keep payloads small."""
    user_agent: str = "serverpilot-agent/0.1.0"


def _coerce_bool(value: str | bool) -> bool:
    if isinstance(value, bool):
        return value
    return value.strip().lower() in {"1", "true", "yes", "on"}


def load_config(path: str | Path | None = None) -> AgentConfig:
    config = AgentConfig()
    candidates = [Path(path)] if path else list(DEFAULT_CONFIG_PATHS)
    for candidate in candidates:
        if candidate and candidate.is_file():
            with candidate.open("rb") as handle:
                raw = tomllib.load(handle)
            section = raw.get("agent", raw)
            updates = {}
            if "api_url" in section:
                updates["api_url"] = str(section["api_url"]).rstrip("/")
            if "enrollment_token" in section:
                updates["enrollment_token"] = section["enrollment_token"]
            if "agent_name" in section:
                updates["agent_name"] = section["agent_name"]
            if "collection_interval" in section:
                updates["collection_interval"] = int(section["collection_interval"])
            if "heartbeat_interval" in section:
                updates["heartbeat_interval"] = int(section["heartbeat_interval"])
            if "request_timeout" in section:
                updates["request_timeout"] = int(section["request_timeout"])
            if "log_level" in section:
                updates["log_level"] = str(section["log_level"]).upper()
            if "verify_tls" in section:
                updates["verify_tls"] = _coerce_bool(section["verify_tls"])
            if "ca_bundle" in section:
                updates["ca_bundle"] = section["ca_bundle"]
            if "enabled_collectors" in section:
                updates["enabled_collectors"] = tuple(section["enabled_collectors"])
            if "state_path" in section:
                updates["state_path"] = Path(section["state_path"])
            if "process_limit" in section:
                updates["process_limit"] = int(section["process_limit"])
            config = replace(config, **updates)
            break

    env_map = {
        "SERVERPILOT_API_URL": ("api_url", str),
        "SERVERPILOT_ENROLLMENT_TOKEN": ("enrollment_token", str),
        "SERVERPILOT_AGENT_NAME": ("agent_name", str),
        "SERVERPILOT_COLLECTION_INTERVAL": ("collection_interval", int),
        "SERVERPILOT_HEARTBEAT_INTERVAL": ("heartbeat_interval", int),
        "SERVERPILOT_REQUEST_TIMEOUT": ("request_timeout", int),
        "SERVERPILOT_LOG_LEVEL": ("log_level", str),
        "SERVERPILOT_VERIFY_TLS": ("verify_tls", _coerce_bool),
        "SERVERPILOT_CA_BUNDLE": ("ca_bundle", str),
        "SERVERPILOT_COLLECTORS": ("enabled_collectors", lambda v: tuple(p.strip() for p in v.split(",") if p.strip())),
        "SERVERPILOT_STATE_PATH": ("state_path", Path),
    }
    updates = {}
    for env_name, (attr, caster) in env_map.items():
        raw = os.environ.get(env_name)
        if raw:
            updates[attr] = caster(raw)
    if updates:
        config = replace(config, **updates)
    if config.api_url.endswith("/"):
        config = replace(config, api_url=config.api_url.rstrip("/"))
    return config

@dataclass
class AgentState:
    agent_id: str | None = None
    agent_secret: str | None = None
    server_id: str | None = None
    enrolled_at: str | None = None
    collectors: tuple[str, ...] = field(default_factory=tuple)

    @property
    def enrolled(self) -> bool:
        return bool(self.agent_id and self.agent_secret)
