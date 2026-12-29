"""Domain models for Facebook groups and discovery scans."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID


@dataclass(frozen=True)
class GroupInfo:
    """Discovered Facebook group information."""

    external_id: str
    name: str | None = None
    canonical_url: str = ""


@dataclass(frozen=True)
class ScanEvidence:
    """Evidence and outcome metadata collected during group scanning."""

    outcome: str
    stop_reason: str | None = None
    evidence: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class GroupScan:
    """Immutable snapshot record of a group discovery scan for a profile."""

    id: UUID
    profile_id: UUID
    outcome: str
    stop_reason: str | None = None
    groups: tuple[GroupInfo, ...] = ()
    observed_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    runtime_status: str = "COMPLETED"


@dataclass(frozen=True)
class TargetRouting:
    """Local routing entry linking a target group to an active profile."""

    database_id: UUID
    external_group_id: str
    profile_id: UUID
    enabled: bool = True
    priority: int = 100
    access_status: str = "UNKNOWN"
    last_verified_at: datetime | None = None


@dataclass(frozen=True)
class Target:
    """Crawl target registered on the server database."""

    id: UUID
    group_id: UUID
    external_group_id: str
    enabled: bool = True
    removed_at: datetime | None = None
    name: str | None = None
    canonical_url: str = ""
    priority: int = 100
    config: dict[str, object] = field(default_factory=dict)
    routings: tuple[TargetRouting, ...] = ()


@dataclass(frozen=True)
class Candidate:
    """Discovered candidate group correlated with server target status."""

    group: GroupInfo
    scan_ids: tuple[UUID, ...]
    target_status: str


@dataclass(frozen=True)
class AddResult:
    """Result of adding a group as target and saving local routing."""

    target: Target | None
    routing_saved: bool
    error_code: str | None = None
