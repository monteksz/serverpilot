"""single bootstrap administrator

Adds `users.is_bootstrap_admin` plus the partial unique index that guarantees at most
one administrator can ever be created by self-registration, and backfills the flag for
existing installations (the oldest admin becomes the bootstrap admin when none is set).

Revision ID: 9932849f6a1f
Revises: 73ea6be27315
Create Date: 2026-12-14 06:39:51.551490
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import serverpilot.db.types  # noqa: F401  (registers the GUID type used by the metadata)

revision = "9932849f6a1f"
down_revision = "73ea6be27315"
branch_labels = None
depends_on = None

INDEX_NAME = "uq_users_single_bootstrap_admin"
WHERE_CLAUSE = sa.text("is_bootstrap_admin")


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "is_bootstrap_admin",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    # Backfill: on an existing installation the oldest administrator takes the flag so
    # future registrations keep being operators. Safe with zero or several admins.
    op.execute(
        """
        UPDATE users SET is_bootstrap_admin = true
        WHERE id = (
            SELECT id FROM users
            WHERE role = 'ADMIN'
            ORDER BY created_at, id
            LIMIT 1
        )
        AND NOT EXISTS (SELECT 1 FROM users WHERE is_bootstrap_admin)
        """
    )
    op.create_index(
        INDEX_NAME,
        "users",
        ["is_bootstrap_admin"],
        unique=True,
        postgresql_where=WHERE_CLAUSE,
    )


def downgrade() -> None:
    op.drop_index(INDEX_NAME, table_name="users", postgresql_where=WHERE_CLAUSE)
    op.drop_column("users", "is_bootstrap_admin")
