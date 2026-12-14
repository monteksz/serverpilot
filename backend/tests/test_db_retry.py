"""Transient database races must be retried after a rollback, never on a poisoned session.

A real-host run produced this: an agent heartbeat collided with telemetry submission, PostgreSQL
raised `DeadlockDetectedError`, the retry ran on the aborted transaction, and the agent received
a 500 (`PendingRollbackError`). These tests pin the fix.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from serverpilot.db.retry import is_transient, retry_transient
from serverpilot.models import AgentHeartbeat
from serverpilot.db.session import session_scope
from tests.conftest import API


def _deadlock() -> OperationalError:
    """The shape asyncpg/SQLAlchemy produce for a deadlock."""
    return OperationalError("SELECT 1", {}, Exception("deadlock detected"))


class _FakeSession:
    def __init__(self) -> None:
        self.rollbacks = 0

    async def rollback(self) -> None:
        self.rollbacks += 1


async def test_transient_error_is_retried_after_rollback():
    session = _FakeSession()
    calls = {"n": 0}

    async def operation() -> str:
        calls["n"] += 1
        if calls["n"] < 3:
            raise _deadlock()
        return "ok"

    assert await retry_transient(operation, session=session, base_delay=0) == "ok"
    assert calls["n"] == 3
    assert session.rollbacks == 2      # one rollback before each retry
    assert is_transient(_deadlock()) is True


async def test_non_transient_error_is_not_retried_and_not_rolled_back():
    session = _FakeSession()

    async def operation() -> None:
        raise ValueError("bad data")

    with pytest.raises(ValueError):
        await retry_transient(operation, session=session, base_delay=0)
    assert session.rollbacks == 0


async def test_retry_gives_up_after_the_attempt_budget():
    session = _FakeSession()
    calls = {"n": 0}

    async def operation() -> None:
        calls["n"] += 1
        raise _deadlock()

    with pytest.raises(OperationalError):
        await retry_transient(operation, session=session, attempts=3, base_delay=0)
    assert calls["n"] == 3


async def test_heartbeat_survives_a_deadlock_on_commit(client, server, agent):
    """End to end: a deadlock inside the heartbeat write must still return 200 and persist."""
    headers = agent["headers"]
    agent_id = agent["agent_id"]

    from sqlalchemy.ext.asyncio import AsyncSession

    original_commit = AsyncSession.commit
    state = {"armed": True, "raised": 0}

    async def flaky_commit(self, *args, **kwargs):
        if state["armed"]:
            state["armed"] = False
            state["raised"] += 1
            raise _deadlock()
        return await original_commit(self, *args, **kwargs)

    AsyncSession.commit = flaky_commit  # type: ignore[method-assign]
    try:
        response = await client.post(
            f"{API}/agents/heartbeat", json={"agent_version": "0.1.3"}, headers=headers
        )
    finally:
        AsyncSession.commit = original_commit  # type: ignore[method-assign]

    assert state["raised"] == 1, "the fault injection did not fire"
    assert response.status_code == 200, response.text
    assert response.json()["ok"] is True

    # The retry must have written the heartbeat row, not just returned 200.
    async with session_scope() as db:
        count = await db.scalar(
            select(func.count()).select_from(AgentHeartbeat).where(
                AgentHeartbeat.agent_id == agent_id
            )
        )
    assert count and count >= 1
