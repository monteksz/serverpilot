"""Servers, SSH credentials, agents and enrollments."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Enum as SAEnum, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from serverpilot.db.base import Base, TimestampMixin, UUIDPrimaryKey
from serverpilot.db.types import GUID, JSONType
from serverpilot.models.enums import (
    AgentStatus,
    ServerStatus,
    TransportPreference,
)


class Server(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "servers"
    __table_args__ = (Index("ix_servers_group_status", "group_name", "status"),)

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    hostname: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    group_name: Mapped[str | None] = mapped_column(String(64))
    tags: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    status: Mapped[ServerStatus] = mapped_column(
        SAEnum(ServerStatus, name="server_status", native_enum=False, length=20),
        default=ServerStatus.UNKNOWN,
        nullable=False,
    )
    transport_preference: Mapped[TransportPreference] = mapped_column(
        SAEnum(TransportPreference, name="transport_preference", native_enum=False, length=20),
        default=TransportPreference.AUTO,
        nullable=False,
    )
    os_name: Mapped[str | None] = mapped_column(String(128))
    kernel_version: Mapped[str | None] = mapped_column(String(128))
    architecture: Mapped[str | None] = mapped_column(String(32))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    last_error: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    credential: Mapped[ServerCredential | None] = relationship(
        back_populates="server", cascade="all, delete-orphan", uselist=False
    )
    agent: Mapped[Agent | None] = relationship(
        back_populates="server", cascade="all, delete-orphan", uselist=False
    )


class ServerCredential(UUIDPrimaryKey, TimestampMixin, Base):
    """SSH connection material. The private key is Fernet-encrypted, never plaintext."""

    __tablename__ = "server_credentials"

    server_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("servers.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    port: Mapped[int] = mapped_column(Integer, default=22, nullable=False)
    auth_method: Mapped[str] = mapped_column(String(32), default="key", nullable=False)
    private_key_encrypted: Mapped[str | None] = mapped_column(Text)
    passphrase_encrypted: Mapped[str | None] = mapped_column(Text)
    password_encrypted: Mapped[str | None] = mapped_column(Text)
    # Host key pinning data captured during an explicitly confirmed test.
    host_key_type: Mapped[str | None] = mapped_column(String(32))
    host_key_b64: Mapped[str | None] = mapped_column(Text)
    host_fingerprint: Mapped[str | None] = mapped_column(String(128))
    host_key_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    use_sudo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sudo_command: Mapped[str] = mapped_column(String(32), default="sudo -n", nullable=False)
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_test_ok: Mapped[bool | None] = mapped_column(Boolean)
    last_test_error: Mapped[str | None] = mapped_column(Text)

    server: Mapped[Server] = relationship(back_populates="credential")

    @property
    def has_private_key(self) -> bool:
        return bool(self.private_key_encrypted)


class AgentEnrollment(UUIDPrimaryKey, TimestampMixin, Base):
    """Single-use enrollment token issued by an admin for a specific server."""

    __tablename__ = "agent_enrollments"

    server_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("servers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    token_hint: Mapped[str] = mapped_column(String(16), nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="SET NULL")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    used_by_agent_id: Mapped[uuid.UUID | None] = mapped_column(GUID)


class Agent(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "agents"

    server_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("servers.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    secret_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[AgentStatus] = mapped_column(
        SAEnum(AgentStatus, name="agent_status", native_enum=False, length=20),
        default=AgentStatus.PENDING,
        nullable=False,
    )
    version: Mapped[str | None] = mapped_column(String(32))
    platform: Mapped[str | None] = mapped_column(String(64))
    collectors: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    capabilities: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    last_telemetry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    enrolled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    server: Mapped[Server] = relationship(back_populates="agent")

    @property
    def is_usable(self) -> bool:
        return self.enabled and self.revoked_at is None


class AgentHeartbeat(UUIDPrimaryKey, Base):
    __tablename__ = "agent_heartbeats"
    __table_args__ = (Index("ix_agent_heartbeats_agent_time", "agent_id", "created_at"),)

    agent_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("agents.id", ondelete="CASCADE"), nullable=False
    )
    agent_version: Mapped[str | None] = mapped_column(String(32))
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
