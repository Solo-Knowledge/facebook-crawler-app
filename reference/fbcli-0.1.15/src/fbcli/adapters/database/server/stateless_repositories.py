"""Server repositories for worker presence, accounts, access grants, and crawl leases."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select

from fbcli.adapters.database.engines import SessionFactory
from fbcli.adapters.database.server.models import (
    CrawlLeaseModel,
    GroupAccessGrantModel,
    ProfileAccountModel,
    WorkerNodeModel,
    WorkerProfileModel,
)
from fbcli.domain.errors import CommandError


def _ensure_utc(dt: datetime) -> datetime:
    """Ensure datetime has UTC timezone."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


class WorkerRepository:
    """Repository managing worker node registration and heartbeat."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def register_or_heartbeat(
        self,
        worker_id: UUID,
        hostname: str,
        installation_label: str | None = None,
    ) -> WorkerNodeModel:
        """Register worker node or update last heartbeat timestamp."""

        def _sync() -> WorkerNodeModel:
            session = self._session_factory()
            try:
                now = datetime.now(UTC)
                worker = session.scalars(
                    select(WorkerNodeModel).where(WorkerNodeModel.id == worker_id)
                ).first()
                if worker is None:
                    worker = WorkerNodeModel(
                        id=worker_id,
                        hostname=hostname,
                        installation_label=installation_label,
                        last_heartbeat_at=now,
                        created_at=now,
                    )
                    session.add(worker)
                else:
                    worker.hostname = hostname
                    if installation_label is not None:
                        worker.installation_label = installation_label
                    worker.last_heartbeat_at = now
                session.commit()
                session.refresh(worker)
                return worker
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def get_worker(self, worker_id: UUID) -> WorkerNodeModel | None:
        """Fetch worker node by ID."""

        def _sync() -> WorkerNodeModel | None:
            session = self._session_factory()
            try:
                return session.scalars(
                    select(WorkerNodeModel).where(WorkerNodeModel.id == worker_id)
                ).first()
            finally:
                session.close()

        return await asyncio.to_thread(_sync)


class WorkerProfileRepository:
    """Repository managing worker profile presence and session status."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def register_presence(
        self,
        worker_id: UUID,
        account_id: UUID,
        local_profile_key: str,
        session_status: str,
    ) -> WorkerProfileModel:
        """Register or update worker profile presence and session status."""

        def _sync() -> WorkerProfileModel:
            session = self._session_factory()
            try:
                now = datetime.now(UTC)
                profile = session.scalars(
                    select(WorkerProfileModel).where(
                        WorkerProfileModel.worker_id == worker_id,
                        WorkerProfileModel.account_id == account_id,
                    )
                ).first()
                if profile is None:
                    profile = WorkerProfileModel(
                        id=uuid4(),
                        worker_id=worker_id,
                        account_id=account_id,
                        local_profile_key=local_profile_key,
                        session_status=session_status,
                        last_checked_at=now,
                    )
                    session.add(profile)
                else:
                    profile.local_profile_key = local_profile_key
                    profile.session_status = session_status
                    profile.last_checked_at = now
                session.commit()
                session.refresh(profile)
                return profile
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def list_worker_profiles(self, worker_id: UUID) -> list[WorkerProfileModel]:
        """List all active profile presences for a worker."""

        def _sync() -> list[WorkerProfileModel]:
            session = self._session_factory()
            try:
                return list(
                    session.scalars(
                        select(WorkerProfileModel).where(WorkerProfileModel.worker_id == worker_id)
                    ).all()
                )
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def update_session_status(
        self,
        worker_id: UUID,
        account_id: UUID,
        session_status: str,
    ) -> WorkerProfileModel | None:
        """Update session status for a worker profile binding."""

        def _sync() -> WorkerProfileModel | None:
            session = self._session_factory()
            try:
                now = datetime.now(UTC)
                profile = session.scalars(
                    select(WorkerProfileModel).where(
                        WorkerProfileModel.worker_id == worker_id,
                        WorkerProfileModel.account_id == account_id,
                    )
                ).first()
                if profile is None:
                    return None
                profile.session_status = session_status
                profile.last_checked_at = now
                session.commit()
                session.refresh(profile)
                return profile
            finally:
                session.close()

        return await asyncio.to_thread(_sync)


class AccountRepository:
    """Repository managing global profile accounts registry."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def upsert_account(
        self,
        facebook_account_id: str,
        display_name: str | None = None,
    ) -> ProfileAccountModel:
        """Upsert profile account by Facebook account ID."""

        def _sync() -> ProfileAccountModel:
            session = self._session_factory()
            try:
                now = datetime.now(UTC)
                account = session.scalars(
                    select(ProfileAccountModel).where(
                        ProfileAccountModel.facebook_account_id == facebook_account_id
                    )
                ).first()
                if account is None:
                    account = ProfileAccountModel(
                        id=uuid4(),
                        facebook_account_id=facebook_account_id,
                        display_name=display_name,
                        status="ACTIVE",
                        first_seen_at=now,
                        last_verified_at=now,
                    )
                    session.add(account)
                else:
                    if display_name is not None:
                        account.display_name = display_name
                    account.last_verified_at = now
                session.commit()
                session.refresh(account)
                return account
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def get_account(self, facebook_account_id: str) -> ProfileAccountModel | None:
        """Fetch profile account by Facebook account ID."""

        def _sync() -> ProfileAccountModel | None:
            session = self._session_factory()
            try:
                return session.scalars(
                    select(ProfileAccountModel).where(
                        ProfileAccountModel.facebook_account_id == facebook_account_id
                    )
                ).first()
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def update_status(self, facebook_account_id: str, status: str) -> ProfileAccountModel:
        """Update account status and return updated record."""

        def _sync() -> ProfileAccountModel:
            session = self._session_factory()
            try:
                now = datetime.now(UTC)
                account = session.scalars(
                    select(ProfileAccountModel).where(
                        ProfileAccountModel.facebook_account_id == facebook_account_id
                    )
                ).first()
                if account is None:
                    raise CommandError(
                        code="ACCOUNT_NOT_FOUND",
                        message=f"Account {facebook_account_id} not found",
                    )
                account.status = status
                account.last_verified_at = now
                session.commit()
                session.refresh(account)
                return account
            finally:
                session.close()

        return await asyncio.to_thread(_sync)


class AccessGrantRepository:
    """Repository managing group access grants per account."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def record_grant(
        self,
        account_id: UUID,
        group_id: UUID,
        access_status: str,
    ) -> GroupAccessGrantModel:
        """Record or update group access grant for an account."""

        def _sync() -> GroupAccessGrantModel:
            session = self._session_factory()
            try:
                now = datetime.now(UTC)
                grant = session.scalars(
                    select(GroupAccessGrantModel).where(
                        GroupAccessGrantModel.account_id == account_id,
                        GroupAccessGrantModel.group_id == group_id,
                    )
                ).first()
                if grant is None:
                    grant = GroupAccessGrantModel(
                        id=uuid4(),
                        account_id=account_id,
                        group_id=group_id,
                        access_status=access_status,
                        last_verified_at=now,
                    )
                    session.add(grant)
                else:
                    grant.access_status = access_status
                    grant.last_verified_at = now
                session.commit()
                session.refresh(grant)
                return grant
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def list_grants_for_account(self, account_id: UUID) -> list[GroupAccessGrantModel]:
        """List all group access grants for an account."""

        def _sync() -> list[GroupAccessGrantModel]:
            session = self._session_factory()
            try:
                return list(
                    session.scalars(
                        select(GroupAccessGrantModel).where(
                            GroupAccessGrantModel.account_id == account_id
                        )
                    ).all()
                )
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def list_grants_for_group(self, group_id: UUID) -> list[GroupAccessGrantModel]:
        """List all account access grants for a group."""

        def _sync() -> list[GroupAccessGrantModel]:
            session = self._session_factory()
            try:
                return list(
                    session.scalars(
                        select(GroupAccessGrantModel).where(
                            GroupAccessGrantModel.group_id == group_id
                        )
                    ).all()
                )
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def check_access(self, account_id: UUID, group_id: UUID) -> bool:
        """Return True if account holds active member/admin/moderator grant for group."""

        def _sync() -> bool:
            session = self._session_factory()
            try:
                grant = session.scalars(
                    select(GroupAccessGrantModel).where(
                        GroupAccessGrantModel.account_id == account_id,
                        GroupAccessGrantModel.group_id == group_id,
                    )
                ).first()
                return bool(
                    grant is not None and grant.access_status in ("MEMBER", "ADMIN", "MODERATOR")
                )
            finally:
                session.close()

        return await asyncio.to_thread(_sync)


class CrawlLeaseRepository:
    """Repository managing atomic crawl leases for targets."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def acquire_lease(
        self,
        target_id: UUID,
        worker_id: UUID,
        account_id: UUID,
        mode: str,
        lease_token: str,
        expires_at: datetime,
    ) -> bool:
        """Attempt to atomically acquire or renew crawl lease for target."""
        clean_expires_at = _ensure_utc(expires_at)

        def _sync() -> bool:
            session = self._session_factory()
            try:
                now = datetime.now(UTC)
                lease = session.scalars(
                    select(CrawlLeaseModel).where(CrawlLeaseModel.target_id == target_id)
                ).first()

                if lease is None:
                    lease = CrawlLeaseModel(
                        target_id=target_id,
                        worker_id=worker_id,
                        account_id=account_id,
                        mode=mode,
                        lease_token=lease_token,
                        acquired_at=now,
                        expires_at=clean_expires_at,
                    )
                    session.add(lease)
                    session.commit()
                    return True

                current_expiry = _ensure_utc(lease.expires_at)
                if current_expiry <= now or lease.worker_id == worker_id:
                    lease.worker_id = worker_id
                    lease.account_id = account_id
                    lease.mode = mode
                    lease.lease_token = lease_token
                    lease.acquired_at = now
                    lease.expires_at = clean_expires_at
                    session.commit()
                    return True
                return False
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def renew_lease(
        self,
        target_id: UUID,
        lease_token: str,
        expires_at: datetime,
    ) -> bool:
        """Renew active crawl lease matching target and lease token."""
        clean_expires_at = _ensure_utc(expires_at)

        def _sync() -> bool:
            session = self._session_factory()
            try:
                now = datetime.now(UTC)
                lease = session.scalars(
                    select(CrawlLeaseModel).where(CrawlLeaseModel.target_id == target_id)
                ).first()
                if lease is not None and lease.lease_token == lease_token:
                    current_expiry = _ensure_utc(lease.expires_at)
                    if current_expiry > now:
                        lease.expires_at = clean_expires_at
                        session.commit()
                        return True
                return False
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def release_lease(self, target_id: UUID, lease_token: str) -> bool:
        """Release active crawl lease matching target and lease token."""

        def _sync() -> bool:
            session = self._session_factory()
            try:
                lease = session.scalars(
                    select(CrawlLeaseModel).where(CrawlLeaseModel.target_id == target_id)
                ).first()
                if lease is not None and lease.lease_token == lease_token:
                    session.delete(lease)
                    session.commit()
                    return True
                return False
            finally:
                session.close()

        return await asyncio.to_thread(_sync)

    async def is_leased(self, target_id: UUID) -> bool:
        """Return True if target currently holds an unexpired crawl lease."""

        def _sync() -> bool:
            session = self._session_factory()
            try:
                now = datetime.now(UTC)
                lease = session.scalars(
                    select(CrawlLeaseModel).where(CrawlLeaseModel.target_id == target_id)
                ).first()
                if lease is not None:
                    current_expiry = _ensure_utc(lease.expires_at)
                    if current_expiry > now:
                        return True
                return False
            finally:
                session.close()

        return await asyncio.to_thread(_sync)
