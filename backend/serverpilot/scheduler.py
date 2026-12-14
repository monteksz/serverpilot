"""In-process scheduler.

Runs the periodic work that must not depend on Celery being up: offline detection,
stale lease reclamation, approval expiry, SSH polling for agent-less servers and
metric retention. Celery workers may run the same functions (see worker/celery_app.py)
for multi-process deployments; both paths are idempotent.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from serverpilot.core.config import settings
from serverpilot.core.security import utcnow
from serverpilot.db.session import session_scope
from serverpilot.models import Server
from serverpilot.models.enums import MetricSource, TransportPreference
from serverpilot.services import alerts as alerts_service
from serverpilot.services import execution as execution_service
from serverpilot.services import metrics as metrics_service
from serverpilot.transports.registry import (
    NoTransportAvailable,
    agent_is_online,
    select_transport,
    ssh_configured,
)

logger = logging.getLogger(__name__)

SSH_POLL_INTERVAL_SECONDS = 60
RETENTION_INTERVAL_SECONDS = 3600


async def run_maintenance_cycle() -> dict:
    async with session_scope() as db:
        fired = await alerts_service.check_offline_servers(db)
        reclaimed = await execution_service.reclaim_stale_jobs(db)
        expired = await execution_service.expire_pending_approvals(db, hours=24)
        recovered = await execution_service.recover_unclaimed_jobs(db)
    # Spawn only after the transaction committed: a rollback must not leave tasks running.
    for job_id in recovered:
        execution_service.spawn(job_id)
    if fired or reclaimed or expired or recovered:
        logger.info(
            "maintenance cycle: alerts=%s reclaimed=%s expired_approvals=%s recovered=%s",
            len(fired), reclaimed, expired, len(recovered),
        )
    return {
        "alerts": len(fired),
        "reclaimed": reclaimed,
        "expired_approvals": expired,
        "recovered": len(recovered),
    }


async def poll_agentless_servers() -> dict:
    """Collect metrics over SSH for servers that have no healthy agent."""
    collected: list[str] = []
    failed: dict[str, str] = {}
    async with session_scope() as db:
        servers = (
            await db.execute(
                select(Server)
                .options(selectinload(Server.agent), selectinload(Server.credential))
                .where(Server.is_active.is_(True))
            )
        ).scalars().all()

    for server in servers:
        if agent_is_online(server.agent):
            continue
        if server.transport_preference is TransportPreference.AGENT_ONLY:
            continue
        if not ssh_configured(server):
            continue
        try:
            choice = await select_transport(server.id, "get_system_metrics")
        except NoTransportAvailable as exc:
            failed[str(server.id)] = str(exc)
            continue
        result = await choice.transport.execute("get_system_metrics", {}, timeout=45)
        async with session_scope() as db:
            fresh = await db.get(Server, server.id)
            if fresh is None:
                continue
            if not result.ok:
                fresh.last_error = f"{choice.kind.value} poll failed: {result.error}"[:1000]
                failed[str(server.id)] = result.error or "unknown"
                continue
            sample = await metrics_service.ingest_metrics(
                db,
                fresh,
                result.data,
                source=MetricSource.SSH if choice.kind.value == "ssh" else MetricSource.AGENT,
                collected_at=utcnow(),
            )
            fresh.last_error = None
            await alerts_service.evaluate_metrics(db, fresh, sample)
        collected.append(str(server.id))
    if collected or failed:
        logger.info("polled agentless servers: ok=%s failed=%s", len(collected), len(failed))
    return {"collected": collected, "failed": failed}


async def run_retention() -> dict:
    async with session_scope() as db:
        return await metrics_service.apply_retention(
            db,
            metrics_days=settings.metrics_retention_days,
            process_hours=settings.process_snapshot_retention_hours,
        )


async def scheduler_loop(stop_event: asyncio.Event) -> None:
    logger.info("scheduler started")
    last_retention = utcnow() - timedelta(seconds=RETENTION_INTERVAL_SECONDS)
    last_poll = utcnow() - timedelta(seconds=SSH_POLL_INTERVAL_SECONDS)
    while not stop_event.is_set():
        try:
            await run_maintenance_cycle()
        except Exception:  # pragma: no cover - keep the loop alive
            logger.exception("maintenance cycle failed")
        now = utcnow()
        if (now - last_poll).total_seconds() >= SSH_POLL_INTERVAL_SECONDS:
            last_poll = now
            try:
                await poll_agentless_servers()
            except Exception:  # pragma: no cover
                logger.exception("agentless polling failed")
        if (now - last_retention).total_seconds() >= RETENTION_INTERVAL_SECONDS:
            last_retention = now
            try:
                deleted = await run_retention()
                logger.info("retention: %s", deleted)
            except Exception:  # pragma: no cover
                logger.exception("retention failed")
        try:
            await asyncio.wait_for(
                stop_event.wait(), timeout=settings.offline_check_interval_seconds
            )
        except asyncio.TimeoutError:
            continue
    logger.info("scheduler stopped")
