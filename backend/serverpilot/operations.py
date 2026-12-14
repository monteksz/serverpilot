"""The registered operation catalog.

No transport may execute anything that is not in this catalog. Each entry declares
which transports can serve it, whether it needs human approval, its timeout and the
permission required to request it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field, field_validator

from serverpilot.core.rbac import Permission
from serverpilot.models.enums import TransportKind

SAFE_UNIT_RE = re.compile(r"^[A-Za-z0-9_.@-]{1,128}$")
SAFE_CONTAINER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


class EmptyParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ServiceParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=128)

    @field_validator("name")
    @classmethod
    def _safe_unit(cls, v: str) -> str:
        if not SAFE_UNIT_RE.match(v):
            raise ValueError("invalid systemd unit name")
        return v


class ContainerParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=128)

    @field_validator("id")
    @classmethod
    def _safe_container(cls, v: str) -> str:
        if not SAFE_CONTAINER_RE.match(v):
            raise ValueError("invalid container id/name")
        return v


class ContainerLogsParams(ContainerParams):
    tail: int = Field(default=200, ge=1, le=2000)


class ProcessQueryParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=25, ge=1, le=200)


@dataclass(frozen=True)
class OperationSpec:
    name: str
    description: str
    params_model: type[BaseModel]
    permission: Permission
    transports: frozenset[TransportKind] = frozenset({TransportKind.AGENT, TransportKind.SSH})
    requires_approval: bool = False
    timeout_seconds: int = 30
    mutating: bool = False
    verified_by: str | None = None
    extra: dict = field(default_factory=dict)


_READ_BOTH = frozenset({TransportKind.AGENT, TransportKind.SSH})
_MUTATE_BOTH = frozenset({TransportKind.AGENT, TransportKind.SSH})

CATALOG: dict[str, OperationSpec] = {
    spec.name: spec
    for spec in [
        OperationSpec(
            name="get_system_metrics",
            description="Collect CPU, memory, disk, network and system counters.",
            params_model=EmptyParams,
            permission=Permission.METRICS_READ,
            transports=_READ_BOTH,
            timeout_seconds=30,
            verified_by="cpu_percent",
        ),
        OperationSpec(
            name="get_system_info",
            description="Hostname, OS, kernel, architecture, uptime and boot time.",
            params_model=EmptyParams,
            permission=Permission.METRICS_READ,
            transports=_READ_BOTH,
            timeout_seconds=20,
        ),
        OperationSpec(
            name="get_processes",
            description="Running processes ordered by CPU usage.",
            params_model=ProcessQueryParams,
            permission=Permission.METRICS_READ,
            transports=_READ_BOTH,
            timeout_seconds=30,
            verified_by="processes",
        ),
        OperationSpec(
            name="get_services",
            description="list-units overview of systemd services.",
            params_model=EmptyParams,
            permission=Permission.METRICS_READ,
            transports=_READ_BOTH,
            timeout_seconds=30,
            verified_by="services",
        ),
        OperationSpec(
            name="get_service_status",
            description="Detailed status for a single systemd unit.",
            params_model=ServiceParams,
            permission=Permission.METRICS_READ,
            transports=_READ_BOTH,
            timeout_seconds=20,
        ),
        OperationSpec(
            name="get_docker_containers",
            description="List containers with state and resource usage.",
            params_model=EmptyParams,
            permission=Permission.METRICS_READ,
            transports=_READ_BOTH,
            timeout_seconds=30,
            verified_by="containers",
        ),
        OperationSpec(
            name="get_container_logs",
            description="Tail logs of a container.",
            params_model=ContainerLogsParams,
            permission=Permission.METRICS_READ,
            transports=_READ_BOTH,
            timeout_seconds=30,
        ),
        OperationSpec(
            name="start_service",
            description="Start a systemd unit.",
            params_model=ServiceParams,
            permission=Permission.MANAGEMENT_EXECUTE,
            transports=_MUTATE_BOTH,
            requires_approval=True,
            timeout_seconds=90,
            mutating=True,
            verified_by="service_active",
        ),
        OperationSpec(
            name="stop_service",
            description="Stop a systemd unit.",
            params_model=ServiceParams,
            permission=Permission.MANAGEMENT_EXECUTE,
            transports=_MUTATE_BOTH,
            requires_approval=True,
            timeout_seconds=90,
            mutating=True,
            verified_by="service_inactive",
        ),
        OperationSpec(
            name="restart_service",
            description="Restart a systemd unit.",
            params_model=ServiceParams,
            permission=Permission.MANAGEMENT_EXECUTE,
            transports=_MUTATE_BOTH,
            requires_approval=True,
            timeout_seconds=120,
            mutating=True,
            verified_by="service_active",
        ),
        OperationSpec(
            name="start_container",
            description="Start a Docker container.",
            params_model=ContainerParams,
            permission=Permission.MANAGEMENT_EXECUTE,
            transports=_MUTATE_BOTH,
            requires_approval=True,
            timeout_seconds=90,
            mutating=True,
            verified_by="container_running",
        ),
        OperationSpec(
            name="stop_container",
            description="Stop a Docker container.",
            params_model=ContainerParams,
            permission=Permission.MANAGEMENT_EXECUTE,
            transports=_MUTATE_BOTH,
            requires_approval=True,
            timeout_seconds=90,
            mutating=True,
            verified_by="container_stopped",
        ),
        OperationSpec(
            name="restart_container",
            description="Restart a Docker container.",
            params_model=ContainerParams,
            permission=Permission.MANAGEMENT_EXECUTE,
            transports=_MUTATE_BOTH,
            requires_approval=True,
            timeout_seconds=120,
            mutating=True,
            verified_by="container_running",
        ),
    ]
}


class UnknownOperation(Exception):
    pass


def get_operation(name: str) -> OperationSpec:
    try:
        return CATALOG[name]
    except KeyError as exc:
        raise UnknownOperation(f"operation '{name}' is not registered") from exc


def validate_params(name: str, params: dict | None) -> dict:
    spec = get_operation(name)
    model = spec.params_model.model_validate(params or {})
    return model.model_dump()
