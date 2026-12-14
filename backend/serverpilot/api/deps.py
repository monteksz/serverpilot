"""Shared FastAPI dependencies: authentication, authorization, agent auth."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from serverpilot.core.rbac import Permission, has_permission
from serverpilot.core.security import TokenError, decode_token, verify_agent_secret
from serverpilot.core.security import utcnow
from serverpilot.db.session import get_db
from serverpilot.models import Agent, Server, User
from serverpilot.models.enums import AgentStatus

DbSession = Annotated[AsyncSession, Depends(get_db)]


def _unauthorized(message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "unauthorized", "message": message},
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(
    db: DbSession, request: Request, authorization: Annotated[str | None, Header()] = None
) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise _unauthorized("missing bearer token")
    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = decode_token(token, "access")
    except TokenError as exc:
        raise _unauthorized(str(exc)) from exc
    try:
        user_id = uuid.UUID(payload["sub"])
    except (KeyError, ValueError) as exc:
        raise _unauthorized("malformed token subject") from exc
    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        raise _unauthorized("user not found or inactive")
    request.state.user = user
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_permission(permission: Permission):
    async def _dependency(user: CurrentUser) -> User:
        if not has_permission(user.role.value, permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "forbidden",
                    "message": f"role '{user.role.value}' lacks permission '{permission.value}'",
                },
            )
        return user

    return _dependency


async def get_server(db: DbSession, server_id: uuid.UUID) -> Server:
    server = await db.get(Server, server_id)
    if server is None:
        raise HTTPException(
            status_code=404, detail={"code": "not_found", "message": "server not found"}
        )
    return server


class AgentIdentity:
    def __init__(self, agent: Agent, server: Server) -> None:
        self.agent = agent
        self.server = server
        self.id = agent.id
        self.server_id = server.id


async def get_current_agent(
    db: DbSession,
    x_agent_id: Annotated[str | None, Header(alias="X-Agent-Id")] = None,
    x_agent_secret: Annotated[str | None, Header(alias="X-Agent-Secret")] = None,
) -> AgentIdentity:
    if not x_agent_id or not x_agent_secret:
        raise _unauthorized("agent credentials missing")
    try:
        agent_id = uuid.UUID(x_agent_id)
    except ValueError as exc:
        raise _unauthorized("malformed agent id") from exc
    agent = await db.get(Agent, agent_id)
    if agent is None or agent.revoked_at is not None or not agent.enabled:
        raise _unauthorized("agent unknown, disabled or revoked")
    if not verify_agent_secret(x_agent_secret, agent.secret_hash):
        raise _unauthorized("agent secret rejected")
    server = await db.get(Server, agent.server_id)
    if server is None:
        raise _unauthorized("agent is not attached to a server")
    return AgentIdentity(agent, server)


CurrentAgent = Annotated[AgentIdentity, Depends(get_current_agent)]


class PageParams:
    def __init__(
        self,
        limit: int = Query(default=50, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> None:
        self.limit = limit
        self.offset = offset


PageQuery = Annotated[PageParams, Depends()]


def mark_agent_online(agent: Agent) -> None:
    agent.status = AgentStatus.ONLINE
    agent.last_heartbeat_at = utcnow()
