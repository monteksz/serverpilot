"""Transport selection: agent first, SSH as fallback, gated by capability + health."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from serverpilot.core.config import settings
from serverpilot.core.security import utcnow
from serverpilot.db.session import session_scope
from serverpilot.models import Agent, Server
from serverpilot.models.enums import AgentStatus, TransportKind, TransportPreference
from serverpilot.operations import OperationSpec, get_operation
from serverpilot.transports.agent import AgentTransport
from serverpilot.transports.base import Transport
from serverpilot.transports.ssh import SSHTransport


class NoTransportAvailable(Exception):
    """No transport can serve this server/operation right now."""


@dataclass
class TransportChoice:
    transport: Transport
    kind: TransportKind
    reason: str


async def _load(server_id: uuid.UUID) -> Server:
    async with session_scope() as db:
        server = (
            await db.execute(
                select(Server)
                .options(selectinload(Server.agent), selectinload(Server.credential))
                .where(Server.id == server_id)
            )
        ).scalar_one_or_none()
        if server is None:
            raise NoTransportAvailable("server not found")
        return server


def agent_is_online(agent: Agent | None) -> bool:
    if agent is None or not agent.enabled or agent.revoked_at is not None:
        return False
    if agent.status is not AgentStatus.ONLINE or agent.last_heartbeat_at is None:
        return False
    return utcnow() - agent.last_heartbeat_at <= timedelta(
        seconds=settings.agent_offline_after_seconds
    )


def ssh_configured(server: Server) -> bool:
    cred = server.credential
    if cred is None:
        return False
    has_auth = bool(cred.private_key_encrypted or cred.password_encrypted)
    return has_auth and bool(cred.host_key_b64)


async def select_transport(server_id: uuid.UUID, operation: str | OperationSpec) -> TransportChoice:
    spec = operation if isinstance(operation, OperationSpec) else get_operation(operation)
    server = await _load(server_id)
    preference = server.transport_preference
    agent_ok = agent_is_online(server.agent)
    ssh_ok = ssh_configured(server)

    agent_supported = TransportKind.AGENT in spec.transports and server.agent is not None
    ssh_supported = TransportKind.SSH in spec.transports

    def agent_choice(reason: str) -> TransportChoice:
        assert server.agent is not None
        return TransportChoice(AgentTransport(server, server.agent), TransportKind.AGENT, reason)

    def ssh_choice(reason: str) -> TransportChoice:
        assert server.credential is not None
        return TransportChoice(SSHTransport(server, server.credential), TransportKind.SSH, reason)

    if preference is TransportPreference.AGENT_ONLY:
        if agent_supported and agent_ok:
            return agent_choice("agent preferred by server configuration")
        raise NoTransportAvailable(
            "this server is agent-only and the agent is not online"
        )

    if preference is TransportPreference.SSH_ONLY:
        if ssh_supported and ssh_ok:
            return ssh_choice("SSH preferred by server configuration")
        raise NoTransportAvailable(
            "this server is SSH-only but SSH is not fully configured (key auth + pinned host key)"
        )

    if agent_supported and agent_ok:
        return agent_choice("agent is online and supports this operation")
    if ssh_supported and ssh_ok:
        reason = "SSH fallback"
        if server.agent is not None:
            reason = "SSH fallback (agent offline or unhealthy)"
        return ssh_choice(reason)
    if agent_supported and not agent_ok and not ssh_ok:
        raise NoTransportAvailable(
            "agent is offline and no verified SSH credentials are configured for this server"
        )
    raise NoTransportAvailable("no transport can serve this operation for this server")


async def active_transport_kind(server_id: uuid.UUID) -> str | None:
    """Best-effort label for the dashboard: which transport would be used now."""
    try:
        choice = await select_transport(server_id, "get_system_metrics")
        return choice.kind.value
    except NoTransportAvailable:
        return None
