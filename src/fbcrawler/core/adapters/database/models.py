"""SQLAlchemy tables, ported from the CLI server schema (no file, lease or coverage tables)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    false,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator


class UtcDateTime(TypeDecorator[datetime]):
    """Store aware datetimes as UTC; SQLite drops the zone, so read it back as UTC."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("datetime must have a time zone")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class Base(DeclarativeBase):
    """Base for all tables."""


class AppMetadata(Base):
    __tablename__ = "app_metadata"

    database_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class Group(Base):
    __tablename__ = "groups"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    external_group_id: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(500), nullable=False)
    canonical_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class CrawlTarget(Base):
    __tablename__ = "crawl_targets"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    group_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("groups.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    removed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    config: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)
    next_discovery_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    next_activity_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    checkpoint: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)
    last_success_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


class WorkerNodeModel(Base):
    __tablename__ = "worker_nodes"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    hostname: Mapped[str] = mapped_column(String(255), nullable=False)
    installation_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_heartbeat_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        UtcDateTime, default=lambda: datetime.now(UTC), nullable=False
    )


class ProfileAccountModel(Base):
    __tablename__ = "profile_accounts"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    facebook_account_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(
        String(64), default="ACTIVE", server_default="ACTIVE", nullable=False
    )
    first_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    last_verified_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


class WorkerProfileModel(Base):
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
    # None while the session has never been checked on this device.
    last_checked_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    paused: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )


class GroupAccessGrantModel(Base):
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
    last_verified_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class Actor(Base):
    __tablename__ = "actors"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    identity_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    external_actor_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    canonical_profile_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(500), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class Post(Base):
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
    content_truncated: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )
    published_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    published_at_raw: Mapped[str | None] = mapped_column(String(255), nullable=True)
    time_confidence: Mapped[str] = mapped_column(String(50), nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, index=True)
    last_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    content_changed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)

    # Refresh columns
    last_comment_attempt_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    last_comment_refresh_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    next_comment_crawl_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    last_comment_outcome: Mapped[str | None] = mapped_column(String(50), nullable=True)
    comment_unchanged_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    comment_failure_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    comment_refresh_interval_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_activity_observed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


class Comment(Base):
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
    published_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    published_at_raw: Mapped[str | None] = mapped_column(String(255), nullable=True)
    time_confidence: Mapped[str] = mapped_column(String(50), nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, index=True)
    last_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    content_changed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


class CrawlRun(Base):
    __tablename__ = "crawl_runs"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    installation_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    command: Mapped[str] = mapped_column(String(100), nullable=False)
    effective_config: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)
    runtime_status: Mapped[str] = mapped_column(String(50), nullable=False)
    started_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    summary: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)


class CrawlAttempt(Base):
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
    started_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    metrics: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)


class PostObservation(Base):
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
    content_change: Mapped[str | None] = mapped_column(String(16), nullable=True)
    media_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    observed_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, index=True)


class CrawlProfile(Base):
    """A named set of crawl limits the operator can reuse."""

    __tablename__ = "crawl_profiles"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    limits: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class TargetWork(Base):
    """A request to visit a group and who holds it right now (one row per group)."""

    __tablename__ = "target_work"

    target_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("crawl_targets.id", ondelete="CASCADE"),
        primary_key=True,
    )
    requested_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    stop_requested: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )
    holder: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    hold_until: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    progress: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    interrupted_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    skipped: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )


class WorkerState(Base):
    """The single row (id = 1) that tells the app how the background worker is doing."""

    __tablename__ = "worker_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    paused: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    last_task_wake_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    problem_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    problem_text: Mapped[str | None] = mapped_column(String(500), nullable=True)
