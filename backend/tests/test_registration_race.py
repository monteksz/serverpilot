"""First-administrator claim must be safe under concurrency (Phase 1 finding)."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from serverpilot.core.security import hash_password, utcnow
from serverpilot.db.session import session_scope
from serverpilot.models import User
from serverpilot.models.enums import RoleEnum
from serverpilot.services.registration import claim_registration_role
from tests.conftest import API

PASSWORD = "Sup3rSecret!pass"


async def _register(client, email: str):
    return await client.post(f"{API}/auth/register", json={"email": email, "password": PASSWORD})


async def _roles() -> list[tuple[str, str, bool]]:
    async with session_scope() as db:
        rows = (await db.execute(select(User).order_by(User.created_at))).scalars().all()
        return [(u.email, u.role.value, u.is_bootstrap_admin) for u in rows]


async def test_first_registration_is_the_single_bootstrap_admin(client):
    response = await _register(client, "first@example.com")
    assert response.status_code == 201, response.text
    assert response.json()["user"]["role"] == "admin"
    rows = await _roles()
    assert rows == [("first@example.com", RoleEnum.ADMIN.value, True)]


async def test_second_registration_is_read_only_by_default(client):
    await _register(client, "first@example.com")
    second = await _register(client, "second@example.com")
    assert second.status_code == 201
    # Self-registration is an open endpoint: it must not hand out server/management rights.
    assert second.json()["user"]["role"] == "viewer"
    roles = {email: (role, boot) for email, role, boot in await _roles()}
    assert roles["first@example.com"] == (RoleEnum.ADMIN.value, True)
    assert roles["second@example.com"] == (RoleEnum.VIEWER.value, False)


async def test_concurrent_role_claim_yields_exactly_one_admin():
    """Deterministic proof at the database layer: two sessions, one window.

    Each task takes the advisory lock, decides the role, inserts the user and commits -
    exactly what the register endpoint does. Without the lock both would read count=0.
    """
    async def register_one(email: str) -> RoleEnum:
        async with session_scope() as db:
            claim = await claim_registration_role(db)
            db.add(
                User(
                    email=email,
                    hashed_password=hash_password(PASSWORD),
                    role=claim.role,
                    is_bootstrap_admin=claim.is_bootstrap_admin,
                    is_active=True,
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )
            await db.flush()
            return claim.role

    results = await asyncio.gather(
        register_one("race-a@example.com"),
        register_one("race-b@example.com"),
        register_one("race-c@example.com"),
        return_exceptions=False,
    )
    assert results.count(RoleEnum.ADMIN) == 1, results
    assert results.count(RoleEnum.VIEWER) == 2, results
    rows = await _roles()
    assert len(rows) == 3
    assert sum(1 for _email, _role, boot in rows if boot) == 1


async def test_concurrent_http_registrations_produce_one_admin(client):
    responses = await asyncio.gather(
        *[_register(client, f"burst-{i}@example.com") for i in range(4)]
    )
    statuses = [r.status_code for r in responses]
    assert statuses.count(201) >= 1, statuses
    assert set(statuses) <= {201, 409}
    rows = await _roles()
    admins = [email for email, role, _boot in rows if role == RoleEnum.ADMIN.value]
    assert len(admins) == 1, (statuses, rows)
    assert sum(1 for _e, _r, boot in rows if boot) == 1


async def test_database_rejects_a_second_bootstrap_admin():
    """The partial unique index is the real guarantee, independent of the lock."""
    async with session_scope() as db:
        db.add(
            User(
                email="boot-1@example.com",
                hashed_password="x",
                role=RoleEnum.ADMIN,
                is_bootstrap_admin=True,
                is_active=True,
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
    with pytest.raises(IntegrityError):
        async with session_scope() as db:
            db.add(
                User(
                    email="boot-2@example.com",
                    hashed_password="x",
                    role=RoleEnum.ADMIN,
                    is_bootstrap_admin=True,
                    is_active=True,
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
            )


async def test_promoted_admins_are_not_bootstrap_admins(client, admin):
    """Promoting an operator later must stay possible: the constraint is on the flag."""
    await _register(client, "later@example.com")
    async with session_scope() as db:
        user = (
            await db.execute(select(User).where(User.email == "later@example.com"))
        ).scalar_one()
        user.role = RoleEnum.ADMIN
        user_id = user.id
    rows = await _roles()
    admins = [email for email, role, _boot in rows if role == RoleEnum.ADMIN.value]
    assert len(admins) == 2, rows  # two admins, but only one flagged as bootstrap
    assert sum(1 for _e, _r, boot in rows if boot) == 1
    assert user_id is not None


async def test_registration_audit_records_the_bootstrap_flag(client):
    await _register(client, "audited@example.com")
    async with session_scope() as db:
        from serverpilot.models import AuditLog

        entry = (
            await db.execute(select(AuditLog).where(AuditLog.action == "auth.register"))
        ).scalars().first()
    assert entry is not None
    assert entry.detail["bootstrap_admin"] is True
    assert entry.detail["role"] == "admin"
