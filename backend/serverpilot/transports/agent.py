"""Agent transport: queue the job, let the agent pull it, wait for the result.

The agent dials out (long-poll), so no inbound port is required on managed hosts.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from serverpilot.core.config import settings
from serverpilot.core.security import utcnow
from serverpilot.db.session import session_scope
from serverpilot.models import Agent, ExecutionJob, Server
from serverpilot.models.enums import AgentStatus, JobStatus, TransportKind
from serverpilot.transports.base import ConnectionTestResult, OperationResult, Stopwatch

DEFAULT_AGENT_CAPABILITIES = {
    "get_system_metrics",
    "get_system_info",
    "get_processes",
    "get_services",
    "get_service_status",
    "get_docker_containers",
    "get_container_logs",
    "start_service",
    "stop_service",
    "restart_service",
    "start_container",
    "stop_container",
    "restart_container",
}

POLL_INTERVAL_SECONDS = 0.25


class AgentTransport:
    kind = TransportKind.AGENT

    def __init__(self, server: Server, agent: Agent) -> None:
        self.server = server
        self.agent = agent
        self.server_id = server.id

    async def capabilities(self) -> set[str]:
        declared = set(self.agent.capabilities or [])
        return declared or DEFAULT_AGENT_CAPABILITIES

    def is_online(self) -> bool:
        if not self.agent.enabled or self.agent.revoked_at is not None:
            return False
        if self.agent.status is not AgentStatus.ONLINE:
            return False
        if self.agent.last_heartbeat_at is None:
            return False
        return utcnow() - self.agent.last_heartbeat_at <= timedelta(
            seconds=settings.agent_offline_after_seconds
        )

    async def execute(
        self,
        operation: str,
        params: dict[str, Any],
        *,
        timeout: int,
        job_id: uuid.UUID | None = None,
    ) -> OperationResult:
        if job_id is None:
            return OperationResult.failure(
                self.kind, "agent transport requires a pre-created execution job"
            )
        if not self.is_online():
            return OperationResult.failure(self.kind, "agent is offline")

        deadline = utcnow() + timedelta(seconds=timeout + 5)
        with Stopwatch() as sw:
            while utcnow() < deadline:
                await asyncio.sleep(POLL_INTERVAL_SECONDS)
                async with session_scope() as db:
                    job = await db.get(ExecutionJob, job_id)
                    if job is None:
                        return OperationResult.failure(self.kind, "execution job disappeared")
                    if job.status is JobStatus.SUCCEEDED:
                        return OperationResult(
                            ok=True,
                            transport=self.kind,
                            data=job.result or {},
                            duration_ms=job.duration_ms or sw.elapsed_ms,
                        )
                    if job.status is JobStatus.FAILED:
                        return OperationResult.failure(
                            self.kind, job.error or "agent reported failure", duration_ms=sw.elapsed_ms
                        )
                    if job.status in {JobStatus.CANCELLED, JobStatus.EXPIRED}:
                        return OperationResult.failure(
                            self.kind, f"job ended as {job.status}", duration_ms=sw.elapsed_ms
                        )
                    if job.status is JobStatus.UNCERTAIN:
                        return OperationResult.failure(
                            self.kind,
                            job.error or "outcome unknown",
                            certain=False,
                            duration_ms=sw.elapsed_ms,
                        )
            return OperationResult.failure(
                self.kind,
                f"agent did not pick up the job within {timeout}s",
                certain=False,
                duration_ms=sw.elapsed_ms,
            )

    async def test_connection(self) -> ConnectionTestResult:
        async with session_scope() as db:
            fresh = await db.get(Agent, self.agent.id)
            online = fresh is not None and fresh.status is AgentStatus.ONLINE
            heartbeat = fresh.last_heartbeat_at if fresh else None
        if not online or heartbeat is None:
            return ConnectionTestResult(
                ok=False,
                transport="agent",
                message="agent is not online (no recent heartbeat)",
                details={"last_heartbeat_at": heartbeat.isoformat() if heartbeat else None},
            )
        age = (utcnow() - heartbeat).total_seconds()
        return ConnectionTestResult(
            ok=True,
            transport="agent",
            message="agent is online",
            latency_ms=int(age * 1000),
            details={
                "agent_id": str(self.agent.id),
                "version": self.agent.version,
                "last_heartbeat_at": heartbeat.isoformat(),
            },
        )


async def load_agent_transport(server_id: uuid.UUID) -> AgentTransport | None:
    async with session_scope() as db:
        server = await db.get(Server, server_id)
        if server is None:
            return None
        agent = (
            await db.execute(select(Agent).where(Agent.server_id == server_id))
        ).scalar_one_or_none()
        if agent is None or not agent.enabled or agent.revoked_at is not None:
            return None
        return AgentTransport(server, agent)
