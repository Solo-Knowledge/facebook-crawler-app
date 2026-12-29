"""Second server isolated revision N+1.

Revision ID: s002
Revises: s001
Create Date: 2026-10-24 13:05:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "s002"
down_revision = "s001"


def upgrade() -> None:
    op.add_column(
        "server_items", sa.Column("status", sa.String(50), nullable=True, server_default="ACTIVE")
    )


def downgrade() -> None:
    op.drop_column("server_items", "status")
