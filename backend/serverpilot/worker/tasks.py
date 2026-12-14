"""Celery tasks. Each task wraps the same async service functions the API uses."""

from __future__ import annotations

import asyncio
from typing import Any

from serverpilot.worker.celery_app import celery_app


def run_async(coro) -> Any:
    return asyncio.run(coro)


@celery_app.task(name="serverpilot.maintenance")
def maintenance() -> dict:
    from serverpilot.scheduler import run_maintenance_cycle

    return run_async(run_maintenance_cycle())


@celery_app.task(name="serverpilot.poll_agentless")
def poll_agentless() -> dict:
    from serverpilot.scheduler import poll_agentless_servers

    return run_async(poll_agentless_servers())


@celery_app.task(name="serverpilot.retention")
def retention() -> dict:
    from serverpilot.scheduler import run_retention

    return run_async(run_retention())


@celery_app.task(name="serverpilot.dispatch_job")
def dispatch_job(job_id: str) -> None:
    import uuid as uuid_module

    from serverpilot.services.execution import dispatch

    run_async(dispatch(uuid_module.UUID(job_id)))
