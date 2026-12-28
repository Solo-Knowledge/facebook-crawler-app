"""Initial server schema for PostgreSQL and SQL Server.

Revision ID: s001_initial
Revises: None
Create Date: 2026-10-24 12:00:00.000000

"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "s001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. app_metadata
    op.create_table(
        "app_metadata",
        sa.Column("database_id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    # Seed singleton app_metadata with newly generated database_id
    now = datetime.now(UTC)
    db_id = uuid.uuid4()
    meta_table = sa.table(
        "app_metadata",
        sa.column("database_id", sa.Uuid(as_uuid=True)),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    op.bulk_insert(meta_table, [{"database_id": db_id, "created_at": now}])

    # 2. groups
    op.create_table(
        "groups",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("external_group_id", sa.String(255), unique=True, nullable=False, index=True),
        sa.Column("name", sa.String(500), nullable=False),
        sa.Column("canonical_url", sa.String(1000), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
    )

    # 3. crawl_targets
    op.create_table(
        "crawl_targets",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "group_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("groups.id", ondelete="CASCADE"),
            unique=True,
            nullable=False,
        ),
        sa.Column("enabled", sa.Boolean, default=True, nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("priority", sa.Integer, default=100, nullable=False),
        sa.Column("config", sa.JSON, nullable=False),
        sa.Column("next_discovery_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_activity_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("checkpoint", sa.JSON, nullable=False),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
    )

    # 4. actors
    op.create_table(
        "actors",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("identity_key", sa.String(255), unique=True, nullable=False, index=True),
        sa.Column("external_actor_id", sa.String(255), nullable=True),
        sa.Column("canonical_profile_url", sa.String(1000), nullable=True),
        sa.Column("display_name", sa.String(500), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
    )

    # 5. posts
    op.create_table(
        "posts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "group_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("groups.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("external_post_id", sa.String(255), nullable=False, index=True),
        sa.Column(
            "author_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("actors.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column("permalink", sa.String(1000), nullable=False),
        sa.Column("content", sa.Text, nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_at_raw", sa.String(255), nullable=True),
        sa.Column("time_confidence", sa.String(50), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("content_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_comment_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_comment_refresh_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_comment_crawl_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_comment_outcome", sa.String(50), nullable=True),
        sa.Column("comment_unchanged_count", sa.Integer, default=0, nullable=False),
        sa.Column("comment_failure_count", sa.Integer, default=0, nullable=False),
        sa.Column("comment_refresh_interval_minutes", sa.Integer, nullable=True),
        sa.Column("last_activity_observed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("group_id", "external_post_id", name="uq_posts_group_external"),
    )

    # 6. comments
    op.create_table(
        "comments",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "post_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("posts.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("external_comment_id", sa.String(255), nullable=False, index=True),
        sa.Column("id_confidence", sa.String(50), nullable=False),
        sa.Column("parent_comment_id", sa.Uuid(as_uuid=True), nullable=True, index=True),
        sa.Column("external_parent_comment_id", sa.String(255), nullable=True),
        sa.Column(
            "author_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("actors.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column("permalink", sa.String(1000), nullable=True),
        sa.Column("content", sa.Text, nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_at_raw", sa.String(255), nullable=True),
        sa.Column("time_confidence", sa.String(50), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("content_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("post_id", "external_comment_id", name="uq_comments_post_external"),
        sa.UniqueConstraint("id", "post_id", name="uq_comments_id_post"),
        sa.ForeignKeyConstraint(
            ["parent_comment_id", "post_id"],
            ["comments.id", "comments.post_id"],
            name="fk_comments_parent_same_post",
        ),
    )

    # 7. crawl_runs
    op.create_table(
        "crawl_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("installation_id", sa.String(255), nullable=False, index=True),
        sa.Column("command", sa.String(100), nullable=False),
        sa.Column("effective_config", sa.JSON, nullable=False),
        sa.Column("runtime_status", sa.String(50), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summary", sa.JSON, nullable=False),
    )

    # 8. crawl_attempts
    op.create_table(
        "crawl_attempts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "run_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("crawl_runs.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "target_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("crawl_targets.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("attempt_number", sa.Integer, nullable=False),
        sa.Column("profile_reference", sa.String(255), nullable=False),
        sa.Column("work_kind", sa.String(50), nullable=False),
        sa.Column("runtime_status", sa.String(50), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.String(100), nullable=True),
        sa.Column("metrics", sa.JSON, nullable=False),
        sa.UniqueConstraint(
            "run_id",
            "target_id",
            "work_kind",
            "attempt_number",
            name="uq_attempts_run_target_kind_num",
        ),
    )

    # 9. post_observations
    op.create_table(
        "post_observations",
        sa.Column(
            "attempt_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("crawl_attempts.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "post_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("posts.id", ondelete="NO ACTION"),
            primary_key=True,
        ),
        sa.Column("content_outcome", sa.String(50), nullable=False),
        sa.Column("comments_outcome", sa.String(50), nullable=True),
        sa.Column("attachments_outcome", sa.String(50), nullable=True),
        sa.Column("stop_reason", sa.String(100), nullable=True),
        sa.Column("evidence", sa.JSON, nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
    )

    # 10. crawl_coverage
    op.create_table(
        "crawl_coverage",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "target_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("crawl_targets.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "attempt_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("crawl_attempts.id", ondelete="NO ACTION"),
            nullable=False,
            index=True,
        ),
        sa.Column("lower_bound", sa.DateTime(timezone=True), nullable=True),
        sa.Column("upper_bound", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.String(50), nullable=False),
        sa.Column("evidence", sa.JSON, nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
    )

    # 11. storage_locations
    op.create_table(
        "storage_locations",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("logical_name", sa.String(255), nullable=False),
        sa.Column("bucket", sa.String(255), nullable=False),
        sa.Column("object_prefix", sa.String(500), nullable=False),
        sa.Column("endpoint_identity", sa.String(500), nullable=False),
    )

    # 12. files
    op.create_table(
        "files",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "storage_location_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("storage_locations.id", ondelete="NO ACTION"),
            nullable=False,
            index=True,
        ),
        sa.Column("object_key", sa.String(1000), nullable=False),
        sa.Column("object_version_id", sa.String(255), nullable=True),
        sa.Column("sha256", sa.String(64), nullable=False, index=True),
        sa.Column("byte_size", sa.BigInteger, nullable=False),
        sa.Column("mime_type", sa.String(255), nullable=False),
        sa.Column("etag", sa.String(255), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("storage_location_id", "sha256", name="uq_files_storage_sha256"),
        sa.UniqueConstraint(
            "storage_location_id", "object_key", name="uq_files_storage_object_key"
        ),
    )

    # 13. attachments
    op.create_table(
        "attachments",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "post_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("posts.id", ondelete="CASCADE"),
            nullable=True,
            index=True,
        ),
        sa.Column(
            "comment_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("comments.id", ondelete="NO ACTION"),
            nullable=True,
            index=True,
        ),
        sa.Column("source_identity_key", sa.String(255), nullable=False),
        sa.Column("source_attachment_id", sa.String(255), nullable=True),
        sa.Column("identity_confidence", sa.String(50), nullable=False),
        sa.Column("kind", sa.String(50), nullable=False),
        sa.Column("original_filename", sa.String(500), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(post_id IS NOT NULL AND comment_id IS NULL) OR (post_id IS NULL AND comment_id IS NOT NULL)",
            name="ck_attachments_owner_xor",
        ),
    )

    # Filtered/partial indexes for attachments
    op.create_index(
        "ix_attachments_post_source",
        "attachments",
        ["post_id", "source_identity_key"],
        unique=True,
        postgresql_where=sa.text("post_id IS NOT NULL"),
        mssql_where=sa.text("post_id IS NOT NULL"),
    )
    op.create_index(
        "ix_attachments_comment_source",
        "attachments",
        ["comment_id", "source_identity_key"],
        unique=True,
        postgresql_where=sa.text("comment_id IS NOT NULL"),
        mssql_where=sa.text("comment_id IS NOT NULL"),
    )

    # 14. attachment_versions
    op.create_table(
        "attachment_versions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "attachment_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("attachments.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("variant_key", sa.String(50), nullable=False),
        sa.Column("revision_key", sa.String(100), nullable=False),
        sa.Column("source_url", sa.Text, nullable=True),
        sa.Column("source_url_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_page_url", sa.Text, nullable=False),
        sa.Column(
            "file_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("files.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column("transfer_status", sa.String(50), default="PENDING", nullable=False, index=True),
        sa.Column("expected_sha256", sa.String(64), nullable=True),
        sa.Column("expected_byte_size", sa.BigInteger, nullable=True),
        sa.Column(
            "storage_location_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("storage_locations.id", ondelete="NO ACTION"),
            nullable=False,
            index=True,
        ),
        sa.Column("planned_object_key", sa.String(1000), nullable=True),
        sa.Column("retry_count", sa.Integer, default=0, nullable=False),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(100), nullable=True),
        sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "attachment_id", "variant_key", "revision_key", name="uq_versions_att_variant_rev"
        ),
        sa.CheckConstraint(
            "transfer_status != 'READY' OR file_id IS NOT NULL",
            name="ck_attachment_versions_ready_has_file",
        ),
    )


def downgrade() -> None:
    op.drop_table("attachment_versions")
    op.drop_index("ix_attachments_comment_source", table_name="attachments")
    op.drop_index("ix_attachments_post_source", table_name="attachments")
    op.drop_table("attachments")
    op.drop_table("files")
    op.drop_table("storage_locations")
    op.drop_table("crawl_coverage")
    op.drop_table("post_observations")
    op.drop_table("crawl_attempts")
    op.drop_table("crawl_runs")
    op.drop_table("comments")
    op.drop_table("posts")
    op.drop_table("actors")
    op.drop_table("crawl_targets")
    op.drop_table("groups")
    op.drop_table("app_metadata")
