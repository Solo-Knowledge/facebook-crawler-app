"""Local SQLite repositories."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select

from fbcli.adapters.database.engines import SessionFactory
from fbcli.adapters.database.local.models import (
    DiscoveredGroup as DiscoveredGroupModel,
)
from fbcli.adapters.database.local.models import (
    KnownDestination as KnownDestinationModel,
)
from fbcli.adapters.database.local.models import (
    LocalRun as LocalRunModel,
)
from fbcli.adapters.database.local.models import (
    Profile as ProfileModel,
)
from fbcli.adapters.database.local.models import (
    ProfileScan as ProfileScanModel,
)
from fbcli.adapters.database.local.models import (
    ProfileScanGroup as ProfileScanGroupModel,
)
from fbcli.adapters.database.local.models import (
    TargetProfile as TargetProfileModel,
)
from fbcli.domain.errors import CommandError
from fbcli.domain.groups import GroupInfo, GroupScan, ScanEvidence, TargetRouting
from fbcli.domain.profiles import Profile as DomainProfile


def _to_domain(row: ProfileModel) -> DomainProfile:
    return DomainProfile(
        id=UUID(row.id),
        name=row.name,
        account_id=row.facebook_account_id,
        session_status=row.session_status,
        relative_path=row.relative_path,
    )


class LocalRepository:
    """Repository accessing local SQLite tables."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def create_profile(self, name: str, relative_path: str) -> DomainProfile:
        """Create new active profile in local registry."""

        def _sync() -> DomainProfile:
            session = self._session_factory()
            try:
                prof_id = str(uuid4())
                row = ProfileModel(
                    id=prof_id,
                    name=name,
                    relative_path=relative_path,
                    session_status="UNKNOWN",
                    created_at=datetime.now(UTC),
                )
                session.add(row)
                session.commit()
                return _to_domain(row)
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def get_profile(self, profile_id: UUID, include_deleted: bool = False) -> DomainProfile:
        """Fetch profile by ID or raise CommandError if missing."""

        def _sync() -> DomainProfile:
            session = self._session_factory()
            try:
                stmt = select(ProfileModel).where(ProfileModel.id == str(profile_id))
                if not include_deleted:
                    stmt = stmt.where(ProfileModel.deleted_at.is_(None))
                row = session.scalars(stmt).first()
                if row is None:
                    raise CommandError(
                        code="PROFILE_NOT_FOUND",
                        message=f"Profile {profile_id} not found",
                    )
                return _to_domain(row)
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def list_profiles(self) -> list[DomainProfile]:
        """List all active profiles."""

        def _sync() -> list[DomainProfile]:
            session = self._session_factory()
            try:
                stmt = select(ProfileModel).where(ProfileModel.deleted_at.is_(None))
                rows = session.scalars(stmt).all()
                return [_to_domain(r) for r in rows]
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def update_profile_status(
        self,
        profile_id: UUID,
        session_status: str,
        account_id: str | None = None,
    ) -> DomainProfile:
        """Update session status and optional Facebook account ID."""

        def _sync() -> DomainProfile:
            session = self._session_factory()
            try:
                stmt = select(ProfileModel).where(
                    ProfileModel.id == str(profile_id),
                    ProfileModel.deleted_at.is_(None),
                )
                row = session.scalars(stmt).first()
                if row is None:
                    raise CommandError(
                        code="PROFILE_NOT_FOUND",
                        message=f"Profile {profile_id} not found",
                    )
                row.session_status = session_status
                row.last_checked_at = datetime.now(UTC)
                if account_id is not None:
                    row.facebook_account_id = account_id
                session.commit()
                return _to_domain(row)
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def soft_delete_profile(self, profile_id: UUID) -> None:
        """Mark profile as soft-deleted."""

        def _sync() -> None:
            session = self._session_factory()
            try:
                stmt = select(ProfileModel).where(
                    ProfileModel.id == str(profile_id),
                    ProfileModel.deleted_at.is_(None),
                )
                row = session.scalars(stmt).first()
                if row is not None:
                    row.deleted_at = datetime.now(UTC)
                    session.commit()
            finally:
                session.close()

        await asyncio.to_thread(_sync)

    async def find_profile_by_account(self, account_id: str) -> DomainProfile | None:
        """Find active profile by Facebook account ID."""

        def _sync() -> DomainProfile | None:
            session = self._session_factory()
            try:
                stmt = select(ProfileModel).where(
                    ProfileModel.facebook_account_id == account_id,
                    ProfileModel.deleted_at.is_(None),
                )
                row = session.scalars(stmt).first()
                return _to_domain(row) if row is not None else None
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def start_scan(self, profile_id: UUID) -> UUID:
        """Create new profile scan record in RUNNING status."""

        def _sync() -> UUID:
            session = self._session_factory()
            try:
                prof = session.scalars(
                    select(ProfileModel).where(ProfileModel.id == str(profile_id))
                ).first()
                if prof is None:
                    raise CommandError(
                        code="PROFILE_NOT_FOUND",
                        message=f"Profile {profile_id} not found",
                    )
                if prof.deleted_at is not None:
                    raise CommandError(
                        code="PROFILE_DELETED",
                        message=f"Profile {profile_id} is deleted and cannot be scanned",
                    )
                scan_id = str(uuid4())
                row = ProfileScanModel(
                    id=scan_id,
                    profile_id=str(profile_id),
                    started_at=datetime.now(UTC),
                    runtime_status="RUNNING",
                    outcome="UNKNOWN",
                )
                session.add(row)
                session.commit()
                return UUID(scan_id)
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def append_scan(self, scan_id: UUID, groups: Sequence[GroupInfo]) -> None:
        """Record batch of discovered groups for an active scan."""

        def _sync() -> None:
            session = self._session_factory()
            try:
                scan_id_str = str(scan_id)
                seen_in_batch: set[str] = set()
                for g in groups:
                    if g.external_id in seen_in_batch:
                        continue
                    seen_in_batch.add(g.external_id)

                    dg = session.scalars(
                        select(DiscoveredGroupModel).where(
                            DiscoveredGroupModel.external_group_id == g.external_id
                        )
                    ).first()
                    now = datetime.now(UTC)
                    if dg is None:
                        dg_id = str(uuid4())
                        dg = DiscoveredGroupModel(
                            id=dg_id,
                            external_group_id=g.external_id,
                            name=g.name,
                            canonical_url=g.canonical_url,
                            first_seen_at=now,
                            last_seen_at=now,
                        )
                        session.add(dg)
                        session.flush()
                    else:
                        dg.last_seen_at = now
                        if g.name:
                            dg.name = g.name
                        if g.canonical_url:
                            dg.canonical_url = g.canonical_url

                    existing = session.scalars(
                        select(ProfileScanGroupModel).where(
                            ProfileScanGroupModel.scan_id == scan_id_str,
                            ProfileScanGroupModel.group_id == dg.id,
                        )
                    ).first()
                    if existing is None:
                        psg = ProfileScanGroupModel(
                            scan_id=scan_id_str,
                            group_id=dg.id,
                            observed_name=g.name,
                            observed_url=g.canonical_url,
                        )
                        session.add(psg)
                session.commit()
            finally:
                session.close()

        await asyncio.to_thread(_sync)

    async def finish_scan(self, scan_id: UUID, evidence: ScanEvidence) -> GroupScan:
        """Finalize scan with outcome, stop reason, and evidence."""

        def _sync() -> GroupScan:
            session = self._session_factory()
            try:
                scan_id_str = str(scan_id)
                scan_row = session.scalars(
                    select(ProfileScanModel).where(ProfileScanModel.id == scan_id_str)
                ).first()
                if scan_row is None:
                    raise CommandError(code="SCAN_NOT_FOUND", message=f"Scan {scan_id} not found")
                now = datetime.now(UTC)
                scan_row.finished_at = now
                scan_row.runtime_status = (
                    "COMPLETED"
                    if evidence.outcome not in ("FAILED", "CANCELLED")
                    else evidence.outcome
                )
                scan_row.outcome = evidence.outcome
                scan_row.stop_reason = evidence.stop_reason
                scan_row.evidence = evidence.evidence
                session.commit()

                group_rows = session.scalars(
                    select(ProfileScanGroupModel).where(
                        ProfileScanGroupModel.scan_id == scan_id_str
                    )
                ).all()
                group_infos: list[GroupInfo] = []
                for psg in group_rows:
                    dg = session.scalars(
                        select(DiscoveredGroupModel).where(DiscoveredGroupModel.id == psg.group_id)
                    ).first()
                    group_infos.append(
                        GroupInfo(
                            external_id=dg.external_group_id if dg else "",
                            name=psg.observed_name,
                            canonical_url=psg.observed_url,
                        )
                    )

                return GroupScan(
                    id=scan_id,
                    profile_id=UUID(scan_row.profile_id),
                    outcome=scan_row.outcome,
                    stop_reason=scan_row.stop_reason,
                    groups=tuple(group_infos),
                    observed_at=scan_row.finished_at or scan_row.started_at,
                    runtime_status=scan_row.runtime_status,
                )
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def read_scan(self, scan_id: UUID) -> GroupScan:
        """Read immutable scan snapshot by scan ID."""

        def _sync() -> GroupScan:
            session = self._session_factory()
            try:
                scan_id_str = str(scan_id)
                scan_row = session.scalars(
                    select(ProfileScanModel).where(ProfileScanModel.id == scan_id_str)
                ).first()
                if scan_row is None:
                    raise CommandError(code="SCAN_NOT_FOUND", message=f"Scan {scan_id} not found")

                group_rows = session.scalars(
                    select(ProfileScanGroupModel).where(
                        ProfileScanGroupModel.scan_id == scan_id_str
                    )
                ).all()
                group_infos: list[GroupInfo] = []
                for psg in group_rows:
                    dg = session.scalars(
                        select(DiscoveredGroupModel).where(DiscoveredGroupModel.id == psg.group_id)
                    ).first()
                    group_infos.append(
                        GroupInfo(
                            external_id=dg.external_group_id if dg else "",
                            name=psg.observed_name,
                            canonical_url=psg.observed_url,
                        )
                    )

                return GroupScan(
                    id=scan_id,
                    profile_id=UUID(scan_row.profile_id),
                    outcome=scan_row.outcome,
                    stop_reason=scan_row.stop_reason,
                    groups=tuple(group_infos),
                    observed_at=scan_row.finished_at or scan_row.started_at,
                    runtime_status=scan_row.runtime_status,
                )
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def list_scans(self, profile_id: UUID) -> list[GroupScan]:
        """List all historical scans for a profile ordered latest first."""

        def _sync() -> list[GroupScan]:
            session = self._session_factory()
            try:
                prof_id_str = str(profile_id)
                scan_rows = session.scalars(
                    select(ProfileScanModel)
                    .where(ProfileScanModel.profile_id == prof_id_str)
                    .order_by(ProfileScanModel.started_at.desc())
                ).all()

                scans: list[GroupScan] = []
                for scan_row in scan_rows:
                    group_rows = session.scalars(
                        select(ProfileScanGroupModel).where(
                            ProfileScanGroupModel.scan_id == scan_row.id
                        )
                    ).all()
                    group_infos: list[GroupInfo] = []
                    for psg in group_rows:
                        dg = session.scalars(
                            select(DiscoveredGroupModel).where(
                                DiscoveredGroupModel.id == psg.group_id
                            )
                        ).first()
                        group_infos.append(
                            GroupInfo(
                                external_id=dg.external_group_id if dg else "",
                                name=psg.observed_name,
                                canonical_url=psg.observed_url,
                            )
                        )
                    scans.append(
                        GroupScan(
                            id=UUID(scan_row.id),
                            profile_id=UUID(scan_row.profile_id),
                            outcome=scan_row.outcome,
                            stop_reason=scan_row.stop_reason,
                            groups=tuple(group_infos),
                            observed_at=scan_row.finished_at or scan_row.started_at,
                            runtime_status=scan_row.runtime_status,
                        )
                    )
                return scans
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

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

        def _sync() -> None:
            session = self._session_factory()
            try:
                db_id_str = str(database_id)
                prof_id_str = str(profile_id)
                now = datetime.now(UTC)

                # Ensure KnownDestination exists for database_id
                dest = session.scalars(
                    select(KnownDestinationModel).where(
                        KnownDestinationModel.database_id == db_id_str
                    )
                ).first()
                if dest is None:
                    dest = KnownDestinationModel(
                        database_id=db_id_str,
                        first_seen_at=now,
                        last_seen_at=now,
                    )
                    session.add(dest)
                    session.flush()
                else:
                    dest.last_seen_at = now

                # Upsert TargetProfile
                tp = session.scalars(
                    select(TargetProfileModel).where(
                        TargetProfileModel.database_id == db_id_str,
                        TargetProfileModel.external_group_id == external_group_id,
                        TargetProfileModel.profile_id == prof_id_str,
                    )
                ).first()

                if tp is None:
                    tp = TargetProfileModel(
                        database_id=db_id_str,
                        external_group_id=external_group_id,
                        profile_id=prof_id_str,
                        enabled=enabled,
                        priority=priority,
                        access_status=access_status,
                    )
                    session.add(tp)
                else:
                    tp.enabled = enabled
                    tp.priority = priority
                    if access_status != "UNKNOWN":
                        tp.access_status = access_status

                session.commit()
            finally:
                session.close()

        await asyncio.to_thread(_sync)

    async def list_target_routings(
        self,
        database_id: UUID,
        external_group_id: str | None = None,
    ) -> list[TargetRouting]:
        """List local target routings for a database destination."""

        def _sync() -> list[TargetRouting]:
            session = self._session_factory()
            try:
                db_id_str = str(database_id)
                stmt = select(TargetProfileModel).where(
                    TargetProfileModel.database_id == db_id_str
                )
                if external_group_id is not None:
                    stmt = stmt.where(TargetProfileModel.external_group_id == external_group_id)

                rows = session.scalars(stmt).all()
                return [
                    TargetRouting(
                        database_id=UUID(r.database_id),
                        external_group_id=r.external_group_id,
                        profile_id=UUID(r.profile_id),
                        enabled=r.enabled,
                        priority=r.priority,
                        access_status=r.access_status,
                        last_verified_at=r.last_verified_at,
                    )
                    for r in rows
                ]
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def sync_target_routings(self, target_database_id: UUID) -> int:
        """Sync and rebind all local target routings to target database ID."""

        def _sync() -> int:
            session = self._session_factory()
            try:
                db_id_str = str(target_database_id)
                now = datetime.now(UTC)
                dest = session.scalars(
                    select(KnownDestinationModel).where(
                        KnownDestinationModel.database_id == db_id_str
                    )
                ).first()
                if dest is None:
                    dest = KnownDestinationModel(
                        database_id=db_id_str,
                        first_seen_at=now,
                        last_seen_at=now,
                    )
                    session.add(dest)
                    session.flush()

                existing_current = list(
                    session.scalars(
                        select(TargetProfileModel).where(
                            TargetProfileModel.database_id == db_id_str
                        )
                    ).all()
                )
                seen_keys: set[tuple[str, str]] = {
                    (c.external_group_id, c.profile_id) for c in existing_current
                }

                rows = list(session.scalars(select(TargetProfileModel)).all())
                updated_count = 0
                for r in rows:
                    if r.database_id != db_id_str:
                        key = (r.external_group_id, r.profile_id)
                        if key not in seen_keys:
                            new_tp = TargetProfileModel(
                                database_id=db_id_str,
                                external_group_id=r.external_group_id,
                                profile_id=r.profile_id,
                                enabled=r.enabled,
                                priority=r.priority,
                                access_status=r.access_status,
                                last_verified_at=r.last_verified_at,
                            )
                            session.add(new_tp)
                            seen_keys.add(key)
                        session.delete(r)
                        updated_count += 1
                session.commit()
                return updated_count
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def list_candidate_groups(
        self,
        profile_id: UUID | None = None,
        scan_id: UUID | None = None,
    ) -> list[tuple[GroupInfo, tuple[UUID, ...]]]:
        """List candidate groups with observed scan IDs from local snapshots."""

        def _sync() -> list[tuple[GroupInfo, tuple[UUID, ...]]]:
            session = self._session_factory()
            try:
                stmt = (
                    select(ProfileScanGroupModel, DiscoveredGroupModel, ProfileScanModel)
                    .join(
                        DiscoveredGroupModel,
                        ProfileScanGroupModel.group_id == DiscoveredGroupModel.id,
                    )
                    .join(
                        ProfileScanModel,
                        ProfileScanGroupModel.scan_id == ProfileScanModel.id,
                    )
                )
                if scan_id is not None:
                    stmt = stmt.where(ProfileScanGroupModel.scan_id == str(scan_id))
                if profile_id is not None:
                    stmt = stmt.where(ProfileScanModel.profile_id == str(profile_id))

                stmt = stmt.order_by(ProfileScanModel.started_at.desc())
                rows = session.execute(stmt).all()

                groups_by_ext_id: dict[str, GroupInfo] = {}
                scans_by_ext_id: dict[str, list[UUID]] = {}

                for psg, dg, scan in rows:
                    ext_id = dg.external_group_id
                    if ext_id not in groups_by_ext_id:
                        groups_by_ext_id[ext_id] = GroupInfo(
                            external_id=ext_id,
                            name=psg.observed_name or dg.name,
                            canonical_url=psg.observed_url or dg.canonical_url,
                        )
                        scans_by_ext_id[ext_id] = []

                    sid = UUID(scan.id)
                    if sid not in scans_by_ext_id[ext_id]:
                        scans_by_ext_id[ext_id].append(sid)

                if scan_id is None and profile_id is None:
                    all_dgs = session.scalars(select(DiscoveredGroupModel)).all()
                    for dg in all_dgs:
                        if dg.external_group_id not in groups_by_ext_id:
                            groups_by_ext_id[dg.external_group_id] = GroupInfo(
                                external_id=dg.external_group_id,
                                name=dg.name,
                                canonical_url=dg.canonical_url,
                            )
                            scans_by_ext_id[dg.external_group_id] = []

                return [
                    (groups_by_ext_id[ext_id], tuple(scans_by_ext_id[ext_id]))
                    for ext_id in groups_by_ext_id
                ]
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def get_local_run_by_remote_id(self, remote_run_id: UUID) -> dict[str, object] | None:
        """Fetch local run record by remote run ID."""

        def _sync() -> dict[str, object] | None:
            session = self._session_factory()
            try:
                r = session.scalars(
                    select(LocalRunModel).where(LocalRunModel.remote_run_id == str(remote_run_id))
                ).first()
                if r is None:
                    return None
                return {
                    "id": r.id,
                    "database_id": r.database_id,
                    "remote_run_id": r.remote_run_id,
                    "process_identity": r.process_identity,
                    "status": r.status,
                }
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def update_local_run_status(self, remote_run_id: UUID, status: str) -> None:
        """Update local run status."""

        def _sync() -> None:
            session = self._session_factory()
            try:
                r = session.scalars(
                    select(LocalRunModel).where(LocalRunModel.remote_run_id == str(remote_run_id))
                ).first()
                if r is not None:
                    r.status = status
                    session.commit()
            finally:
                session.close()

        await asyncio.to_thread(_sync)

    async def create_local_run(
        self,
        remote_run_id: UUID,
        process_identity: dict[str, object],
        database_id: UUID | None = None,
        status: str = "RUNNING",
    ) -> str:
        """Record local run metadata with process identity."""

        def _sync() -> str:
            session = self._session_factory()
            try:
                run_local_id = str(uuid4())
                run_row = LocalRunModel(
                    id=run_local_id,
                    database_id=str(database_id) if database_id else None,
                    remote_run_id=str(remote_run_id),
                    process_identity=process_identity,
                    status=status,
                    heartbeat_at=datetime.now(UTC),
                )
                session.add(run_row)
                session.commit()
                return run_local_id
            finally:
                session.close()

        return await asyncio.to_thread(_sync)
