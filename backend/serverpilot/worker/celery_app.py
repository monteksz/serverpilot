"""Celery application.

Redis here is a *broker plus result backend*, never a cache: the compose file pins
`maxmemory-policy noeviction` so queued messages are never evicted, and results expire
so the backend cannot grow without bound. The API runs its own scheduler, so an outage
of Redis degrades dispatch throughput instead of stopping monitoring.
"""

from __future__ import annotations

from celery import Celery
from celery.schedules import crontab

from serverpilot.core.config import settings

celery_app = Celery(
    "serverpilot",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["serverpilot.worker.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    # --- delivery guarantees -------------------------------------------------------
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    # --- bounded retention in Redis ------------------------------------------------
    result_expires=3600,
    result_backend_transport_options={"global_keyprefix": "serverpilot:"},
    # --- reliability ---------------------------------------------------------------
    broker_connection_retry_on_startup=True,
    broker_pool_limit=10,
    broker_transport_options={
        # A management operation may legitimately run for a couple of minutes; keep the
        # visibility timeout well above the longest catalog timeout (120s) so a long
        # task is not redelivered while it is still running.
        "visibility_timeout": 900,
        "socket_timeout": 5,
        "socket_connect_timeout": 5,
        # Do not retry publishes forever: the API falls back to in-process dispatch and
        # records the failure on the job instead of hanging the HTTP request.
        "max_retries": 2,
    },
    task_default_queue="serverpilot",
    task_time_limit=900,
    task_soft_time_limit=840,
    worker_max_tasks_per_child=200,
)

celery_app.conf.beat_schedule = {
    "maintenance": {
        "task": "serverpilot.maintenance",
        "schedule": float(settings.offline_check_interval_seconds),
    },
    "ssh-poll": {
        "task": "serverpilot.poll_agentless",
        "schedule": 60.0,
    },
    "retention": {
        "task": "serverpilot.retention",
        "schedule": crontab(minute=17, hour="*"),
    },
}
