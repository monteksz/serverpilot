"""Task enqueueing with an explicit, observable failure path.

Publishing to the broker can fail (Redis down, `noeviction` reached, network split).
That must never take down an HTTP request or silently drop work, so every publish goes
through `enqueue_task`, which returns a result object instead of raising, and callers
decide what to do - today: log, record on the job, and fall back to in-process dispatch.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from serverpilot.worker.celery_app import celery_app

logger = logging.getLogger(__name__)

RETRY_POLICY = {
    "max_retries": 2,
    "interval_start": 0,
    "interval_step": 0.5,
    "interval_max": 2,
}


@dataclass(frozen=True)
class EnqueueResult:
    ok: bool
    task_id: str | None = None
    error: str | None = None

    @property
    def failed(self) -> bool:
        return not self.ok


def enqueue_task(task_name: str, *args: Any, **kwargs: Any) -> EnqueueResult:
    """Publish a task by name. Never raises; returns a structured outcome."""
    try:
        async_result = celery_app.send_task(
            task_name,
            args=list(args),
            kwargs=kwargs or None,
            retry=True,
            retry_policy=RETRY_POLICY,
        )
    except Exception as exc:  # kombu/redis/OS errors all surface here
        message = f"{exc.__class__.__name__}: {exc}"
        logger.warning("could not enqueue %s on the broker: %s", task_name, message)
        return EnqueueResult(ok=False, error=message[:500])
    logger.debug("enqueued %s as %s", task_name, async_result.id)
    return EnqueueResult(ok=True, task_id=async_result.id)


def broker_mode() -> str:
    """Which dispatch path the API is configured to use (shown in /health)."""
    from serverpilot.core.config import settings

    return "celery" if settings.celery_dispatch_enabled else "in-process"
