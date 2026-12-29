"""Second isolated revision N+1.

Revision ID: l002
Revises: l001
Create Date: 2026-10-24 13:05:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "l002"
down_revision = "l001"


def upgrade() -> None:
    op.add_column("items", sa.Column("description", sa.String(255), nullable=True))


def downgrade() -> None:
    op.drop_column("items", "description")
