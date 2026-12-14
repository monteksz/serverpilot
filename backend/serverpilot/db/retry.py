"""Retry helper for transient database races.

Concurrent telemetry + heartbeat + scheduler writes can produce deadlocks or
serialization failures. These are safe to retry: the affected statements are either
pure inserts or idempotent updates.
"""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Awaitable, Callable, TypeVar

from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

T = TypeVar("T")

TRANSIENT_MARKERS = (
    "deadlock detected",
    "could not serialize access",
    "deadlock_detected",
    "SerializationFailure",
    "InvalidCachedStatementError",
)


def is_transient(error: BaseException) -> bool:
    if not isinstance(error, (DBAPIError, OperationalError)):
        return False
    text = str(error).lower()
    return any(marker.lower() in text for marker in TRANSIENT_MARKERS)


async def retry_transient(
    operation: Callable[[], Awaitable[T]],
    *,
    session: AsyncSession | None = None,
    attempts: int = 3,
    base_delay: float = 0.05,
) -> T:
    """Run `operation`, retrying transient database races.

    A deadlock or serialization failure aborts the current transaction: PostgreSQL refuses
    further statements on that connection until it is rolled back. Retrying the operation
    without rolling back therefore raises `PendingRollbackError` and the client sees a 500 -
    observed on a real host where an agent heartbeat collided with telemetry submission.

    Passing `session` makes this helper roll the session back before each retry. The
    operation itself must re-read the rows it mutates (ORM instances are expired by the
    rollback), which is why the call sites refetch by id inside the closure.
    """
    last: BaseException | None = None
    for attempt in range(1, attempts + 1):
        try:
            return await operation()
        except BaseException as exc:  # noqa: BLE001 - re-raised below when not transient
            if not is_transient(exc):
                raise
            last = exc
            if session is not None:
                # Clears the aborted transaction so the next attempt can run.
                await session.rollback()
            delay = base_delay * (2 ** (attempt - 1)) * (0.5 + random.random())
            logger.warning(
                "transient database error (attempt %s/%s), retrying in %.2fs: %s",
                attempt, attempts, delay, exc.__class__.__name__,
            )
            await asyncio.sleep(delay)
    assert last is not None
    raise last
