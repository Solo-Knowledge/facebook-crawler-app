"""Application service for group discovery and scan management."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy import select

from fbcli.adapters.database.engines import SessionFactory
from fbcli.adapters.database.server.models import Group as GroupModel
from fbcli.adapters.database.server.stateless_repositories import (
    AccessGrantRepository,
    AccountRepository,
)
from fbcli.application.ports import (
    BrowserPort,
    LocalRepository,
    RuntimePort,
    TargetRepository,
)
from fbcli.domain.errors import CommandError
from fbcli.domain.groups import (
    AddResult,
    Candidate,
    GroupInfo,
    GroupScan,
    ScanEvidence,
    Target,
    TargetRouting,
)


class GroupService:
    """Manages profile group discovery scans and snapshot inspection."""

    def __init__(
        self,
        local: Any,
        browser: BrowserPort | None,
        runtime: RuntimePort | None,
        session_factory: SessionFactory | None = None,
        grant_repo: AccessGrantRepository | None = None,
        account_repo: AccountRepository | None = None,
    ) -> None:
        self._local = local
        self._browser = browser
        self._runtime = runtime
        self._session_factory = session_factory
        self._grant_repo = grant_repo
        self._account_repo = account_repo

    async def record_scanned_groups(
        self,
        account_id: UUID,
        groups: Sequence[GroupInfo],
        access_status: str = "MEMBER",
    ) -> None:
        """Record scanned groups and access grants in server database."""
        factory = self._session_factory
        grant_repo = self._grant_repo
        if factory is None or grant_repo is None:
            return

        def _sync() -> None:
            session = factory()
            try:
                now = datetime.now(UTC)
                for g in groups:
                    grp = session.scalars(
                        select(GroupModel).where(GroupModel.external_group_id == g.external_id)
                    ).first()
                    if grp is None:
                        grp = GroupModel(
                            id=uuid4(),
                            external_group_id=g.external_id,
                            name=g.name or g.external_id,
                            canonical_url=g.canonical_url
                            or f"https://www.facebook.com/groups/{g.external_id}",
                            first_seen_at=now,
                            last_seen_at=now,
                        )
                        session.add(grp)
                        session.flush()
                    else:
                        grp.last_seen_at = now
                        if g.name:
                            grp.name = g.name
                        if g.canonical_url:
                            grp.canonical_url = g.canonical_url

                session.commit()
            finally:
                session.close()

        await asyncio.to_thread(_sync)

        for g in groups:
            session = factory()
            try:
                grp = session.scalars(
                    select(GroupModel).where(GroupModel.external_group_id == g.external_id)
                ).first()
                if grp is not None:
                    await grant_repo.record_grant(account_id, grp.id, access_status)
            finally:
                session.close()

    async def scan(
        self,
        profile_id: UUID,
        max_scrolls: int = 200,
        headed: bool = False,
    ) -> GroupScan:
        """Perform joined groups scan for profile, retaining immutable snapshot."""
        if self._local is None or self._browser is None or self._runtime is None:
            raise CommandError(
                code="SERVICE_UNCONFIGURED",
                message="GroupService requires local repository, browser, and runtime",
            )
        local: LocalRepository = cast(LocalRepository, self._local)
        browser: BrowserPort = self._browser
        runtime: RuntimePort = self._runtime

        profile = await local.get_profile(profile_id)
        async with runtime.lock("profile", str(profile.id)):
            scan_id = await local.start_scan(profile.id)
            ref = await browser.open(profile, headed=headed)
            try:

                async def _on_batch(batch: Sequence[GroupInfo]) -> None:
                    await local.append_scan(scan_id, batch)

                evidence = await browser.scan_groups(ref, max_scrolls, _on_batch)
            except Exception as exc:  # noqa: BLE001
                evidence = ScanEvidence(
                    outcome="FAILED",
                    stop_reason=str(exc),
                    evidence={"error": type(exc).__name__},
                )
            finally:
                await browser.close(ref)

            return await local.finish_scan(scan_id, evidence)

    async def list_scans(self, profile_id: UUID) -> list[GroupScan]:
        """List all scan snapshots for a profile."""
        if self._local is None:
            return []
        local: LocalRepository = cast(LocalRepository, self._local)
        return await local.list_scans(profile_id)

    async def get_groups(self, profile_id: UUID, scan_id: UUID | None = None) -> GroupScan:
        """Get group snapshot for a profile, defaulting to latest scan."""
        if self._local is None:
            raise CommandError(
                code="NO_SCANS",
                message=f"No group scans found for profile {profile_id}",
            )
        local: LocalRepository = cast(LocalRepository, self._local)
        if scan_id is not None:
            return await local.read_scan(scan_id)

        scans = await local.list_scans(profile_id)
        if not scans:
            raise CommandError(
                code="NO_SCANS",
                message=f"No group scans found for profile {profile_id}",
            )
        return scans[0]


class TargetService:
    """Manages crawl target selection, idempotent registration, and local routing."""

    def __init__(
        self,
        local: LocalRepository,
        target_repo: TargetRepository | None = None,
        grant_repo: AccessGrantRepository | None = None,
        account_repo: AccountRepository | None = None,
        session_factory: SessionFactory | None = None,
    ) -> None:
        self._local = local
        self._target_repo = target_repo
        self._grant_repo = grant_repo
        self._account_repo = account_repo
        self._session_factory = session_factory

    async def candidates(
        self,
        profile_id: UUID | None = None,
        scan_id: UUID | None = None,
    ) -> list[Candidate]:
        """List discovered candidate groups and match against server target status."""
        groups_and_scans = await self._local.list_candidate_groups(
            profile_id=profile_id, scan_id=scan_id
        )

        if self._target_repo is None:
            return [
                Candidate(group=g, scan_ids=sids, target_status="UNKNOWN")
                for g, sids in groups_and_scans
            ]

        try:
            targets = await self._target_repo.list()
            by_ext_id: dict[str, str] = {}
            for t in targets:
                if t.removed_at is not None:
                    by_ext_id[t.external_group_id] = "REMOVED"
                elif t.enabled:
                    by_ext_id[t.external_group_id] = "ENABLED"
                else:
                    by_ext_id[t.external_group_id] = "DISABLED"

            return [
                Candidate(
                    group=g,
                    scan_ids=sids,
                    target_status=by_ext_id.get(g.external_id, "NOT_SELECTED"),
                )
                for g, sids in groups_and_scans
            ]
        except Exception:  # noqa: BLE001
            return [
                Candidate(group=g, scan_ids=sids, target_status="UNKNOWN")
                for g, sids in groups_and_scans
            ]

    async def add(
        self,
        groups: Sequence[GroupInfo],
        profile_id: UUID | None = None,
    ) -> list[AddResult]:
        """Register targets on server first, then record local routing idempotently."""
        if self._target_repo is None:
            raise CommandError(
                code="NO_SERVER_DB",
                message="Server database connection is not configured",
            )

        # All groups are valid (accepting both numeric IDs and vanity slugs)
        valid_groups: list[GroupInfo] = list(groups)

        # Commit to server database first
        committed_targets: list[Target] = []
        if valid_groups:
            committed_targets = await self._target_repo.add(valid_groups)

        # Record access grants on server if profile_id and repositories are configured
        if (
            profile_id is not None
            and committed_targets
            and self._account_repo is not None
            and self._grant_repo is not None
        ):
            try:
                profile = await self._local.get_profile(profile_id)
                acc_id_str = getattr(profile, "account_id", None) or getattr(
                    profile, "facebook_account_id", None
                )
                if acc_id_str:
                    acc = await self._account_repo.upsert_account(
                        facebook_account_id=str(acc_id_str),
                        display_name=profile.name,
                    )
                    for target in committed_targets:
                        await self._grant_repo.record_grant(
                            account_id=acc.id,
                            group_id=target.group_id,
                            access_status="MEMBER",
                        )
            except Exception:  # noqa: BLE001, S110
                pass

        # Resolve database_id for local routing
        database_id: UUID | None = None
        if profile_id is not None and committed_targets:
            database_id = await self._target_repo.get_database_id()

        # Build results preserving input ordering
        results: list[AddResult] = []
        for target in committed_targets:
            routing_saved = False
            err_code: str | None = None

            if profile_id is not None and database_id is not None:
                try:
                    await self._local.save_target_routing(
                        database_id=database_id,
                        external_group_id=target.external_group_id,
                        profile_id=profile_id,
                        enabled=True,
                    )
                    routing_saved = True
                except Exception:  # noqa: BLE001
                    routing_saved = False
                    err_code = "LOCAL_ROUTING_FAILED"

            results.append(
                AddResult(
                    target=target,
                    routing_saved=routing_saved,
                    error_code=err_code,
                )
            )

        return results

    async def set_enabled(self, target_id: UUID, enabled: bool) -> Target:
        """Enable or disable target, restoring removed targets when enabling."""
        if self._target_repo is None:
            raise CommandError(
                code="NO_SERVER_DB",
                message="Server database connection is not configured",
            )
        return await self._target_repo.set_enabled(target_id, enabled)

    async def remove(self, target_id: UUID) -> Target:
        """Soft-remove target preserving groups, posts, and files."""
        if self._target_repo is None:
            raise CommandError(
                code="NO_SERVER_DB",
                message="Server database connection is not configured",
            )
        return await self._target_repo.remove(target_id)

    async def list(self) -> list[Target]:
        """List all crawl targets on server with local routing information."""
        if self._target_repo is None:
            return []
        targets = await self._target_repo.list()
        try:
            database_id = await self._target_repo.get_database_id()
            routings = await self._local.list_target_routings(database_id)
            routings_by_ext: dict[str, list[TargetRouting]] = {}
            for r in routings:
                routings_by_ext.setdefault(r.external_group_id, []).append(r)

            return [
                Target(
                    id=t.id,
                    group_id=t.group_id,
                    external_group_id=t.external_group_id,
                    enabled=t.enabled,
                    removed_at=t.removed_at,
                    name=t.name,
                    canonical_url=t.canonical_url,
                    priority=t.priority,
                    config=t.config,
                    routings=tuple(routings_by_ext.get(t.external_group_id, ())),
                )
                for t in targets
            ]
        except Exception:  # noqa: BLE001
            return targets

    async def get_by_selector(self, selector: str) -> Target:
        """Find target by target UUID or external group ID."""
        if self._target_repo is None:
            raise CommandError(
                code="NO_SERVER_DB",
                message="Server database connection is not configured",
            )
        if hasattr(self._target_repo, "get_by_selector"):
            return await self._target_repo.get_by_selector(selector)  # type: ignore[no-any-return]

        # Fallback to search list
        targets = await self.list()
        for t in targets:
            if str(t.id) == selector or t.external_group_id == selector:
                return t
        raise CommandError(code="TARGET_NOT_FOUND", message=f"Target '{selector}' not found")
