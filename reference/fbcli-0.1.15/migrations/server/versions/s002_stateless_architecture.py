"""Add server-managed worker, account, grant, and lease tables.

Revision ID: s002_stateless_architecture
Revises: s001_initial
Create Date: 2026-10-28 00:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "s002_stateless_architecture"
down_revision: str | None = "s001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "worker_nodes",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("hostname", sa.String(255), nullable=False),
        sa.Column("installation_label", sa.String(255), nullable=True),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "profile_accounts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("facebook_account_id", sa.String(128), unique=True, nullable=False),
        sa.Column("display_name", sa.String(255), nullable=True),
        sa.Column("status", sa.String(64), server_default="ACTIVE", nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "worker_profiles",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "worker_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("worker_nodes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "account_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("profile_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("local_profile_key", sa.String(128), nullable=False),
        sa.Column("session_status", sa.String(64), nullable=False),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("worker_id", "account_id", name="uq_worker_profiles_worker_account"),
    )
    op.create_table(
        "group_access_grants",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "account_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("profile_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "group_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("groups.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("access_status", sa.String(64), nullable=False),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("account_id", "group_id", name="uq_group_access_grants_account_group"),
    )
    op.create_table(
        "crawl_leases",
        sa.Column(
            "target_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("crawl_targets.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "worker_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("worker_nodes.id"),
            nullable=False,
        ),
        sa.Column(
            "account_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("profile_accounts.id"),
            nullable=False,
        ),
        sa.Column("mode", sa.String(64), nullable=False),
        sa.Column("lease_token", sa.String(64), nullable=False),
        sa.Column("acquired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("crawl_leases")
    op.drop_table("group_access_grants")
    op.drop_table("worker_profiles")
    op.drop_table("profile_accounts")
    op.drop_table("worker_nodes")
