"""API v1 router aggregation."""

from __future__ import annotations

from fastapi import APIRouter

from serverpilot.api.v1 import (
    agents,
    ai,
    alerts,
    audit,
    auth,
    docker,
    management,
    monitoring,
    servers,
    settings,
    users,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(servers.router)
api_router.include_router(agents.router)
api_router.include_router(monitoring.router)
api_router.include_router(docker.router)
api_router.include_router(management.router)
api_router.include_router(alerts.router)
api_router.include_router(ai.router)
api_router.include_router(audit.router)
api_router.include_router(settings.router)
api_router.include_router(users.router)
