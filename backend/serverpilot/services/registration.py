"""Self-registration policy.

The first account created through /auth/register becomes the administrator. That rule
must hold under concurrency, so it is enforced twice:

1. `claim_registration_role` takes a PostgreSQL transaction-scoped advisory lock, which
   serialises the count-then-insert window across API workers (and across processes).
2. `users.uq_users_single_bootstrap_admin` is a partial unique index on
   `is_bootstrap_admin`, so even a caller that bypasses the lock - a future endpoint,
   a manual script, a retry after a crash - cannot create a second bootstrap admin.

The count is only used to decide *which* role to assign; it is never the guarantee.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from serverpilot.models import User
from serverpilot.models.enums import RoleEnum

# Arbitrary but stable 64-bit key; must not collide with other advisory locks.
BOOTSTRAP_ADMIN_LOCK_KEY = 4_815_162_342_001


@dataclass(frozen=True)
class RegistrationRole:
    role: RoleEnum
    is_bootstrap_admin: bool

    @property
    def reason(self) -> str:
        return "first registered account" if self.is_bootstrap_admin else "subsequent registration"


async def _dialect_name(db: AsyncSession) -> str:
    bind = db.get_bind()
    return bind.dialect.name if bind is not None else ""


async def claim_registration_role(db: AsyncSession) -> RegistrationRole:
    """Decide the role for a new self-registered account.

    Must be called inside the same transaction that inserts the user: the advisory
    lock is released on commit/rollback, which is exactly the window we need to close.
    """
    if await _dialect_name(db) == "postgresql":
        await db.execute(
            text("SELECT pg_advisory_xact_lock(:key)"), {"key": BOOTSTRAP_ADMIN_LOCK_KEY}
        )
    users = (await db.execute(select(func.count(User.id)))).scalar_one()
    bootstrap_taken = (
        await db.execute(
            select(func.count(User.id)).where(User.is_bootstrap_admin.is_(True))
        )
    ).scalar_one()
    if users == 0 and bootstrap_taken == 0:
        return RegistrationRole(role=RoleEnum.ADMIN, is_bootstrap_admin=True)
    # Read-only by default: self-registration is an open endpoint, so it must not grant the
    # right to add servers or start management jobs. Admins promote via PATCH /users/{id}.
    from serverpilot.core.config import settings

    role = (
        RoleEnum.OPERATOR
        if settings.default_registration_role == "operator"
        else RoleEnum.VIEWER
    )
    return RegistrationRole(role=role, is_bootstrap_admin=False)
