"""WebSocket feed for the dashboard (live overview snapshots)."""

from __future__ import annotations

import asyncio
import json
import uuid

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import select

from serverpilot.core.security import TokenError, decode_token
from serverpilot.db.session import session_scope
from serverpilot.models import Server, User
from serverpilot.services import metrics as metrics_service
from serverpilot.services.alerts import active_counts

router = APIRouter(tags=["realtime"])

PUSH_INTERVAL_SECONDS = 5


async def _snapshot() -> dict:
    async with session_scope() as db:
        servers = (await db.execute(select(Server).order_by(Server.name))).scalars().all()
        rows = []
        for server in servers:
            latest = await metrics_service.latest_metrics(db, server.id)
            rows.append(
                {
                    "id": str(server.id),
                    "name": server.name,
                    "status": server.status.value,
                    "last_seen_at": server.last_seen_at.isoformat() if server.last_seen_at else None,
                    "cpu_percent": latest.cpu_percent if latest else None,
                    "memory_percent": latest.memory_percent if latest else None,
                    "disk_percent": latest.disk_percent if latest else None,
                    "load1": latest.load1 if latest else None,
                }
            )
        total, critical = await active_counts(db)
    return {"type": "overview", "servers": rows, "active_alerts": total, "critical_alerts": critical}


@router.websocket("/ws/overview")
async def overview_socket(websocket: WebSocket, token: str = "") -> None:
    try:
        claims = decode_token(token, "access")
        user_id = uuid.UUID(claims["sub"])
    except (TokenError, KeyError, ValueError):
        await websocket.close(code=4401)
        return
    async with session_scope() as db:
        user = await db.get(User, user_id)
        if user is None or not user.is_active:
            await websocket.close(code=4403)
            return
    await websocket.accept()
    try:
        while True:
            await websocket.send_text(json.dumps(await _snapshot(), default=str))
            await asyncio.sleep(PUSH_INTERVAL_SECONDS)
    except WebSocketDisconnect:
        return
    except Exception:  # pragma: no cover
        await websocket.close(code=1011)
        return
