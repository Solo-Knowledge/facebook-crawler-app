"""Broken server revision intentionally failing DDL.

Revision ID: s002_broken
Revises: s001
Create Date: 2026-10-24 13:10:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "s002_broken"
down_revision = "s001"


def upgrade() -> None:
    op.create_table(
        "broken_server_table",
        sa.Column("id", sa.Integer(), primary_key=True),
    )
    # Intentionally invalid statement to trigger failure mid-migration
    op.execute("FAIL_ME_NOW_BROKEN_SERVER_SQL")


def downgrade() -> None:
    op.drop_table("broken_server_table")
