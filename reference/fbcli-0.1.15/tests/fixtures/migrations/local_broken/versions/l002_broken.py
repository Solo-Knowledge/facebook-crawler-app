"""Broken revision intentionally failing DDL.

Revision ID: l002_broken
Revises: l001
Create Date: 2026-10-24 13:10:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "l002_broken"
down_revision = "l001"


def upgrade() -> None:
    op.create_table(
        "broken_table",
        sa.Column("id", sa.Integer(), primary_key=True),
    )
    # Intentionally invalid statement to trigger failure mid-migration
    op.execute("SYNTAX ERROR INVALID DDL INTENTIONAL TEST FAILURE")


def downgrade() -> None:
    op.drop_table("broken_table")
