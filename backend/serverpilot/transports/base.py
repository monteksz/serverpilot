"""Transport abstraction shared by the agent and SSH transports."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from serverpilot.models.enums import TransportKind


class TransportError(Exception):
    """Raised when a transport cannot run an operation at all (connectivity/auth)."""


@dataclass
class OperationResult:
    ok: bool
    transport: TransportKind
    data: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    duration_ms: int = 0
    verified: bool | None = None
    verification_note: str | None = None
    certain: bool = True
    """certain=False means we could not determine whether the remote side applied the
    change (dropped connection, timeout). Callers must not retry such operations
    blindly - they are surfaced as UNCERTAIN and verified out of band."""

    @classmethod
    def failure(
        cls,
        transport: TransportKind,
        error: str,
        *,
        certain: bool = True,
        duration_ms: int = 0,
    ) -> OperationResult:
        return cls(
            ok=False,
            transport=transport,
            error=error,
            certain=certain,
            duration_ms=duration_ms,
        )


@dataclass
class ConnectionTestResult:
    ok: bool
    transport: str
    message: str
    latency_ms: int | None = None
    details: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class Transport(Protocol):
    kind: TransportKind
    server_id: uuid.UUID

    async def capabilities(self) -> set[str]: ...

    async def execute(self, operation: str, params: dict[str, Any], *, timeout: int) -> OperationResult: ...

    async def test_connection(self) -> ConnectionTestResult: ...


class Stopwatch:
    def __enter__(self) -> Stopwatch:
        self._start = time.perf_counter()
        return self

    def __exit__(self, *exc: object) -> None:
        self.elapsed_ms = int((time.perf_counter() - self._start) * 1000)

    elapsed_ms: int = 0
