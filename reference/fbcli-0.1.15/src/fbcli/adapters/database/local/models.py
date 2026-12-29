"""SQLAlchemy models for local SQLite database."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class LocalMetadata(Base):
    __tablename__ = "local_metadata"

    installation_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    format_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )


class Profile(Base):
    __tablename__ = "profiles"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    relative_path: Mapped[str] = mapped_column(String(512), unique=True, nullable=False)
    facebook_account_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    session_status: Mapped[str] = mapped_column(String(64), default="UNKNOWN")
    last_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    scans: Mapped[list[ProfileScan]] = relationship("ProfileScan", back_populates="profile")

    __table_args__ = (
        Index(
            "uq_profiles_active_name",
            "name",
            unique=True,
            sqlite_where=(deleted_at.is_(None)),
        ),
        Index(
            "uq_profiles_active_fb_account",
            "facebook_account_id",
            unique=True,
            sqlite_where=(deleted_at.is_(None) & facebook_account_id.is_not(None)),
        ),
    )


class DiscoveredGroup(Base):
    __tablename__ = "discovered_groups"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    external_group_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )


class ProfileScan(Base):
    __tablename__ = "profile_scans"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    profile_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    runtime_status: Mapped[str] = mapped_column(String(64), default="RUNNING")
    outcome: Mapped[str] = mapped_column(String(64), default="UNKNOWN")
    stop_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)
    evidence: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)

    profile: Mapped[Profile] = relationship("Profile", back_populates="scans")
    groups: Mapped[list[ProfileScanGroup]] = relationship(
        "ProfileScanGroup", back_populates="scan"
    )


class ProfileScanGroup(Base):
    __tablename__ = "profile_scan_groups"

    scan_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("profile_scans.id", ondelete="CASCADE"), primary_key=True
    )
    group_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("discovered_groups.id", ondelete="CASCADE"),
        primary_key=True,
    )
    observed_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    observed_url: Mapped[str] = mapped_column(Text, nullable=False)
    membership_evidence: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)

    scan: Mapped[ProfileScan] = relationship("ProfileScan", back_populates="groups")
    group: Mapped[DiscoveredGroup] = relationship("DiscoveredGroup")


class KnownDestination(Base):
    __tablename__ = "known_destinations"

    database_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )


class TargetProfile(Base):
    __tablename__ = "target_profiles"

    database_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("known_destinations.database_id"), primary_key=True
    )
    external_group_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    profile_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    priority: Mapped[int] = mapped_column(Integer, default=100)
    access_status: Mapped[str] = mapped_column(String(64), default="UNKNOWN")
    last_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class LocalRun(Base):
    __tablename__ = "local_runs"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    database_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    remote_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    process_identity: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(64), default="RUNNING")
    heartbeat_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class LocalTransfer(Base):
    __tablename__ = "local_transfers"

    database_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    attachment_version_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    staging_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    profile_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    local_state: Mapped[str] = mapped_column(String(64), default="PENDING")
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    byte_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
