"""SQLAlchemy models for PostgreSQL and SQL Server server database."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class ServerBase(DeclarativeBase):
    """Base for server database models."""


class AppMetadata(ServerBase):
    __tablename__ = "app_metadata"

    database_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Group(ServerBase):
    __tablename__ = "groups"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    external_group_id: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(500), nullable=False)
    canonical_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CrawlTarget(ServerBase):
    __tablename__ = "crawl_targets"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    group_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("groups.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    config: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)
    next_discovery_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    next_activity_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    checkpoint: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)
    last_success_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class WorkerNodeModel(ServerBase):
    __tablename__ = "worker_nodes"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    hostname: Mapped[str] = mapped_column(String(255), nullable=False)
    installation_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class ProfileAccountModel(ServerBase):
    __tablename__ = "profile_accounts"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    facebook_account_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(
        String(64), default="ACTIVE", server_default="ACTIVE", nullable=False
    )
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class WorkerProfileModel(ServerBase):
    __tablename__ = "worker_profiles"
    __table_args__ = (
        UniqueConstraint("worker_id", "account_id", name="uq_worker_profiles_worker_account"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    worker_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("worker_nodes.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("profile_accounts.id", ondelete="CASCADE"), nullable=False
    )
    local_profile_key: Mapped[str] = mapped_column(String(128), nullable=False)
    session_status: Mapped[str] = mapped_column(String(64), nullable=False)
    last_checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GroupAccessGrantModel(ServerBase):
    __tablename__ = "group_access_grants"
    __table_args__ = (
        UniqueConstraint("account_id", "group_id", name="uq_group_access_grants_account_group"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("profile_accounts.id", ondelete="CASCADE"), nullable=False
    )
    group_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("groups.id", ondelete="CASCADE"), nullable=False
    )
    access_status: Mapped[str] = mapped_column(String(64), nullable=False)
    last_verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CrawlLeaseModel(ServerBase):
    __tablename__ = "crawl_leases"

    target_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("crawl_targets.id", ondelete="CASCADE"), primary_key=True
    )
    worker_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("worker_nodes.id"), nullable=False
    )
    account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("profile_accounts.id"), nullable=False
    )
    mode: Mapped[str] = mapped_column(String(64), nullable=False)
    lease_token: Mapped[str] = mapped_column(String(64), nullable=False)
    acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Actor(ServerBase):
    __tablename__ = "actors"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    identity_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    external_actor_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    canonical_profile_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(500), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Post(ServerBase):
    __tablename__ = "posts"
    __table_args__ = (
        UniqueConstraint("group_id", "external_post_id", name="uq_posts_group_external"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    group_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_post_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    author_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("actors.id", ondelete="SET NULL"), nullable=True, index=True
    )
    permalink: Mapped[str] = mapped_column(String(1000), nullable=False)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_at_raw: Mapped[str | None] = mapped_column(String(255), nullable=True)
    time_confidence: Mapped[str] = mapped_column(String(50), nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    content_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Refresh columns
    last_comment_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_comment_refresh_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    next_comment_crawl_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_comment_outcome: Mapped[str | None] = mapped_column(String(50), nullable=True)
    comment_unchanged_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    comment_failure_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    comment_refresh_interval_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_activity_observed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Comment(ServerBase):
    __tablename__ = "comments"
    __table_args__ = (
        UniqueConstraint("post_id", "external_comment_id", name="uq_comments_post_external"),
        UniqueConstraint("id", "post_id", name="uq_comments_id_post"),
        ForeignKeyConstraint(
            ["parent_comment_id", "post_id"],
            ["comments.id", "comments.post_id"],
            name="fk_comments_parent_same_post",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    post_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("posts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_comment_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    id_confidence: Mapped[str] = mapped_column(String(50), nullable=False)
    parent_comment_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    external_parent_comment_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    author_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("actors.id", ondelete="SET NULL"), nullable=True, index=True
    )
    permalink: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_at_raw: Mapped[str | None] = mapped_column(String(255), nullable=True)
    time_confidence: Mapped[str] = mapped_column(String(50), nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    content_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class CrawlRun(ServerBase):
    __tablename__ = "crawl_runs"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    installation_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    command: Mapped[str] = mapped_column(String(100), nullable=False)
    effective_config: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)
    runtime_status: Mapped[str] = mapped_column(String(50), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    summary: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)


class CrawlAttempt(ServerBase):
    __tablename__ = "crawl_attempts"
    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "target_id",
            "work_kind",
            "attempt_number",
            name="uq_attempts_run_target_kind_num",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("crawl_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    target_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("crawl_targets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    profile_reference: Mapped[str] = mapped_column(String(255), nullable=False)
    work_kind: Mapped[str] = mapped_column(String(50), nullable=False)
    runtime_status: Mapped[str] = mapped_column(String(50), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    metrics: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)


class PostObservation(ServerBase):
    __tablename__ = "post_observations"

    attempt_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("crawl_attempts.id", ondelete="CASCADE"), primary_key=True
    )
    post_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("posts.id", ondelete="NO ACTION"), primary_key=True
    )
    content_outcome: Mapped[str] = mapped_column(String(50), nullable=False)
    comments_outcome: Mapped[str | None] = mapped_column(String(50), nullable=True)
    attachments_outcome: Mapped[str | None] = mapped_column(String(50), nullable=True)
    stop_reason: Mapped[str | None] = mapped_column(String(100), nullable=True)
    evidence: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CrawlCoverage(ServerBase):
    __tablename__ = "crawl_coverage"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    target_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("crawl_targets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attempt_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("crawl_attempts.id", ondelete="NO ACTION"),
        nullable=False,
        index=True,
    )
    lower_bound: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    upper_bound: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    outcome: Mapped[str] = mapped_column(String(50), nullable=False)
    evidence: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class StorageLocation(ServerBase):
    __tablename__ = "storage_locations"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    logical_name: Mapped[str] = mapped_column(String(255), nullable=False)
    bucket: Mapped[str] = mapped_column(String(255), nullable=False)
    object_prefix: Mapped[str] = mapped_column(String(500), nullable=False)
    endpoint_identity: Mapped[str] = mapped_column(String(500), nullable=False)


class File(ServerBase):
    __tablename__ = "files"
    __table_args__ = (
        UniqueConstraint("storage_location_id", "sha256", name="uq_files_storage_sha256"),
        UniqueConstraint("storage_location_id", "object_key", name="uq_files_storage_object_key"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    storage_location_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("storage_locations.id", ondelete="NO ACTION"),
        nullable=False,
        index=True,
    )
    object_key: Mapped[str] = mapped_column(String(1000), nullable=False)
    object_version_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    byte_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(255), nullable=False)
    etag: Mapped[str | None] = mapped_column(String(255), nullable=True)
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Attachment(ServerBase):
    __tablename__ = "attachments"
    __table_args__ = (
        CheckConstraint(
            "(post_id IS NOT NULL AND comment_id IS NULL) OR (post_id IS NULL AND comment_id IS NOT NULL)",
            name="ck_attachments_owner_xor",
        ),
        Index(
            "ix_attachments_post_source",
            "post_id",
            "source_identity_key",
            unique=True,
            postgresql_where=text("post_id IS NOT NULL"),
            mssql_where=text("post_id IS NOT NULL"),
        ),
        Index(
            "ix_attachments_comment_source",
            "comment_id",
            "source_identity_key",
            unique=True,
            postgresql_where=text("comment_id IS NOT NULL"),
            mssql_where=text("comment_id IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    post_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("posts.id", ondelete="CASCADE"), nullable=True, index=True
    )
    comment_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("comments.id", ondelete="NO ACTION"),
        nullable=True,
        index=True,
    )
    source_identity_key: Mapped[str] = mapped_column(String(255), nullable=False)
    source_attachment_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    identity_confidence: Mapped[str] = mapped_column(String(50), nullable=False)
    kind: Mapped[str] = mapped_column(String(50), nullable=False)
    original_filename: Mapped[str | None] = mapped_column(String(500), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    post: Mapped[Post | None] = relationship("Post")
    comment: Mapped[Comment | None] = relationship("Comment")


class AttachmentVersion(ServerBase):
    __tablename__ = "attachment_versions"
    __table_args__ = (
        UniqueConstraint(
            "attachment_id", "variant_key", "revision_key", name="uq_versions_att_variant_rev"
        ),
        CheckConstraint(
            "transfer_status != 'READY' OR file_id IS NOT NULL",
            name="ck_attachment_versions_ready_has_file",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    attachment_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("attachments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attachment: Mapped[Attachment] = relationship("Attachment")
    variant_key: Mapped[str] = mapped_column(String(50), nullable=False)
    revision_key: Mapped[str] = mapped_column(String(100), nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_url_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    source_page_url: Mapped[str] = mapped_column(Text, nullable=False)
    file_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("files.id", ondelete="SET NULL"), nullable=True, index=True
    )
    transfer_status: Mapped[str] = mapped_column(
        String(50), default="PENDING", nullable=False, index=True
    )
    expected_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expected_byte_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    storage_location_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("storage_locations.id", ondelete="NO ACTION"),
        nullable=False,
        index=True,
    )
    planned_object_key: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
