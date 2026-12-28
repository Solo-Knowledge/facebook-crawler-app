"""Application protocol ports decouled from external frameworks and drivers."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from pathlib import Path
from typing import Literal, Protocol
from uuid import UUID

from fbcli.domain.crawl import CrawlConfig, ScanOutcome, UnroutedTarget, WorkItem
from fbcli.domain.groups import (
    GroupInfo,
    GroupScan,
    ScanEvidence,
    Target,
    TargetRouting,
)
from fbcli.domain.identities import ProcessIdentity, SchemaStatus
from fbcli.domain.observations import Observation, PersistResult, PostDraft
from fbcli.domain.profiles import BrowserRef, Profile, SessionCheck
from fbcli.domain.refresh import RefreshDecision
from fbcli.domain.transfers import StagedFile, TransferPolicy, VerifiedObject, Version


class MigrationPort(Protocol):
    """Port for database migrations and status inspection."""

    def status(self, kind: Literal["local", "server"]) -> SchemaStatus:
        """Inspect schema status."""
        ...

    def migrate(self, kind: Literal["local", "server"]) -> SchemaStatus:
        """Apply schema migrations."""
        ...


class RuntimePort(Protocol):
    """Port for concurrency locks and cancellation checks."""

    def lock(self, kind: str, key: str) -> AbstractAsyncContextManager[None]:
        """Acquire hierarchical advisory lock."""
        ...

    def check_active(self) -> None:
        """Check if execution is still active, raising if cancelled."""
        ...

    def request_cancel(self) -> None:
        """Signal cooperative cancellation to runtime."""
        ...


class ProcessPort(Protocol):
    """Port for process inspection and safe cancellation."""

    async def cancel(self, identity: ProcessIdentity) -> bool:
        """Safely cancel process avoiding PID reuse races."""
        ...


class BrowserPort(Protocol):
    """Port for browser runtime control."""

    async def open(self, profile: Profile, headed: bool = False) -> BrowserRef:
        """Open persistent browser context for profile."""
        ...

    async def close(self, ref: BrowserRef) -> None:
        """Close browser context."""
        ...

    async def check(self, ref: BrowserRef) -> SessionCheck:
        """Verify active session status within browser context."""
        ...

    async def import_cookies(self, ref: BrowserRef, cookies: Sequence[dict[str, object]]) -> None:
        """Import cookie batch into browser context."""
        ...

    async def scan_groups(
        self,
        ref: BrowserRef,
        max_scrolls: int,
        on_batch: Callable[[Sequence[GroupInfo]], Awaitable[None]],
        url: str | None = None,
    ) -> ScanEvidence:
        """Discover joined groups in browser context with progressive batch callback."""
        ...

    async def scan_feed(
        self,
        ref: BrowserRef,
        config: CrawlConfig,
        on_post: Callable[[PostDraft, Observation], Awaitable[None]],
        url: str | None = None,
        progress_callback: Callable[[str], None] | None = None,
    ) -> ScanOutcome:
        """Scan group feed posts with budget and evidence completeness."""
        ...

    async def refresh_comments(
        self,
        ref: BrowserRef,
        permalink: str,
        config: CrawlConfig,
        on_snapshot: Callable[[PostDraft, Observation], Awaitable[None]],
    ) -> ScanOutcome:
        """Refresh post comments with hierarchical expansion and completeness."""
        ...


class LocalRepository(Protocol):
    """Port owning async profile read, write, and soft-delete."""

    async def create_profile(self, name: str, relative_path: str) -> Profile:
        """Create new active profile in local registry."""
        ...

    async def get_profile(self, profile_id: UUID) -> Profile:
        """Fetch profile by ID or raise CommandError if missing."""
        ...

    async def list_profiles(self) -> list[Profile]:
        """List all active (non-soft-deleted) profiles."""
        ...

    async def update_profile_status(
        self,
        profile_id: UUID,
        session_status: str,
        account_id: str | None = None,
    ) -> Profile:
        """Update session status and optional Facebook account ID."""
        ...

    async def soft_delete_profile(self, profile_id: UUID) -> None:
        """Mark profile as soft-deleted."""
        ...

    async def find_profile_by_account(self, account_id: str) -> Profile | None:
        """Find active profile by Facebook account ID."""
        ...

    async def start_scan(self, profile_id: UUID) -> UUID:
        """Create new profile scan record in RUNNING status."""
        ...

    async def append_scan(self, scan_id: UUID, groups: Sequence[GroupInfo]) -> None:
        """Record batch of discovered groups for an active scan."""
        ...

    async def finish_scan(self, scan_id: UUID, evidence: ScanEvidence) -> GroupScan:
        """Finalize scan with outcome, stop reason, and evidence."""
        ...

    async def read_scan(self, scan_id: UUID) -> GroupScan:
        """Read immutable scan snapshot by scan ID."""
        ...

    async def list_scans(self, profile_id: UUID) -> list[GroupScan]:
        """List all historical scans for a profile ordered latest first."""
        ...

    async def save_target_routing(
        self,
        database_id: UUID,
        external_group_id: str,
        profile_id: UUID,
        enabled: bool = True,
        priority: int = 100,
        access_status: str = "UNKNOWN",
    ) -> None:
        """Save or update local profile routing for target group."""
        ...

    async def list_target_routings(
        self,
        database_id: UUID,
        external_group_id: str | None = None,
    ) -> list[TargetRouting]:
        """List local target routings for a database destination."""
        ...

    async def sync_target_routings(self, target_database_id: UUID) -> int:
        """Sync and rebind all local target routings to target database ID."""
        ...

    async def list_candidate_groups(
        self,
        profile_id: UUID | None = None,
        scan_id: UUID | None = None,
    ) -> list[tuple[GroupInfo, tuple[UUID, ...]]]:
        """List candidate groups with observed scan IDs from local snapshots."""
        ...

    async def get_local_run_by_remote_id(self, remote_run_id: UUID) -> dict[str, object] | None:
        """Fetch local run record by remote run ID."""
        ...

    async def update_local_run_status(self, remote_run_id: UUID, status: str) -> None:
        """Update local run status."""
        ...

    async def create_local_run(
        self,
        remote_run_id: UUID,
        process_identity: dict[str, object],
        database_id: UUID | None = None,
        status: str = "RUNNING",
    ) -> str:
        """Record local run metadata with process identity."""
        ...


class TargetRepository(Protocol):
    """Port for server database crawl targets management."""

    async def get_database_id(self) -> UUID:
        """Get unique database identifier."""
        ...

    async def add(self, groups: Sequence[GroupInfo]) -> list[Target]:
        """Register groups as crawl targets idempotently preserving existing state."""
        ...

    async def set_enabled(self, target_id: UUID, enabled: bool) -> Target:
        """Enable or disable target, clearing removed_at when enabled."""
        ...

    async def remove(self, target_id: UUID) -> Target:
        """Soft-remove target setting removed_at and disabling."""
        ...

    async def list(self) -> list[Target]:
        """List all registered crawl targets on server."""
        ...


class ContentRepository(Protocol):
    """Port for server database content and observation persistence."""

    async def ingest_post(
        self,
        attempt_id: UUID,
        group_id: UUID,
        draft: PostDraft,
        observation: Observation,
        storage_id: UUID | None,
        checkpoint: dict[str, object] | None = None,
    ) -> PersistResult:
        """Atomically persist post, comments, attachments, observation, and checkpoint."""
        ...


class FileCatalog(Protocol):
    """Port for attachment versions query, planning, and state transitions."""

    async def due(self, now: datetime, limit: int = 100) -> list[Version]:
        """Fetch pending attachment versions due for download or transfer."""
        ...

    async def get(self, version_id: UUID) -> Version:
        """Fetch single version by ID or raise CommandError if missing."""
        ...

    async def record_plan(
        self,
        version_id: UUID,
        sha256: str,
        size: int,
        object_key: str,
    ) -> Version:
        """Record planned object key and expected content checksum/size."""
        ...

    async def finish(self, version_id: UUID, verified: VerifiedObject) -> UUID:
        """Atomically link version to file record and mark READY."""
        ...

    async def set_state(
        self,
        version_id: UUID,
        from_states: Sequence[str] | set[str] | tuple[str, ...],
        to_state: str,
        error_code: str | None = None,
        retry_at: datetime | None = None,
    ) -> bool:
        """Compare-and-set state transition. Returns True if updated."""
        ...

    async def source_changed(
        self,
        version_id: UUID,
        staged: StagedFile,
        source_url: str | None,
    ) -> Version:
        """Mark old version FAILED with SOURCE_CHANGED and create successor version."""
        ...

    async def list_versions(self, limit: int = 100) -> list[Version]:
        """List attachment versions in catalog ordered by observation time."""
        ...

    async def get_file(self, file_id: UUID) -> VerifiedObject:
        """Fetch verified file metadata by file ID."""
        ...


class ObjectStore(Protocol):
    """Port for object storage upload, verification, and presigned downloads."""

    async def upload(self, staged: StagedFile, object_key: str) -> None:
        """Upload staged file to object storage at specified key."""
        ...

    async def verify(
        self,
        object_key: str,
        sha256: str,
        size: int,
        version_id: str | None = None,
    ) -> VerifiedObject | None:
        """Verify object existence, size, and checksum in object store."""
        ...

    async def download_url(self, file: VerifiedObject, expires_seconds: int = 3600) -> str:
        """Generate presigned download URL for verified object."""
        ...


class PlanningRepository(Protocol):
    """Port for planning crawl work items and identifying unrouted targets."""

    async def plan(self, config: CrawlConfig, now: datetime) -> list[WorkItem]:
        """Plan work items based on enabled targets and local routings."""
        ...

    async def plan_with_reasons(
        self, config: CrawlConfig, now: datetime
    ) -> tuple[list[WorkItem], list[UnroutedTarget]]:
        """Plan work items and report unrouted targets."""
        ...

    async def get_due_comment_posts(
        self, group_id: UUID, limit: int, now: datetime
    ) -> list[tuple[UUID, str, str, int | None, int]]:
        """Fetch posts due for comment refresh (post_id, external_post_id, permalink, interval, failures)."""
        ...

    async def update_post_refresh_decision(
        self,
        post_id: UUID,
        outcome: str,
        decision: RefreshDecision,
        now: datetime,
    ) -> None:
        """Update post next_comment_crawl_at, interval, and failures."""
        ...


class SourceDownloader(Protocol):
    """Port for downloading attachment versions and reacquiring expired URLs."""

    async def download(
        self, version: Version, destination: Path, policy: TransferPolicy
    ) -> StagedFile:
        """Stream download version content to destination enforcing policy bounds."""
        ...

    async def reacquire(self, version: Version) -> str:
        """Reacquire fresh source URL from source page using authenticated session."""
        ...


class StagingPort(Protocol):
    """Port for managing local staged attachment files and metadata."""

    async def load(self, version_id: UUID) -> StagedFile | None:
        """Load valid staged file for attachment version if present."""
        ...

    async def record(
        self, version_id: UUID, staged: StagedFile, profile_id: UUID | None = None
    ) -> None:
        """Record staged file metadata and manifest in local storage registry."""
        ...

    async def cleanup(self, version_id: UUID) -> None:
        """Clean up staged file and local transfer record."""
        ...


# DOM HTML parser bridge for contract testing
from fbcli.application.dom_parsers import (
    parse_comments_html,
    parse_post_html,
    parse_relative_timestamp,
)

__all__ = [
    "parse_comments_html",
    "parse_post_html",
    "parse_relative_timestamp",
]
