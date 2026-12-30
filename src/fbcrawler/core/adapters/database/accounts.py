"""The status of each session on this device, kept with its Facebook account."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from fbcrawler.core.adapters.database.engine import SessionFactory
from fbcrawler.core.adapters.database.models import (
    ProfileAccountModel,
    WorkerNodeModel,
    WorkerProfileModel,
)
from fbcrawler.core.adapters.database.unit import transact
from fbcrawler.core.adapters.session_store import StoredSession

UNCHECKED = "UNCHECKED"
STATUSES = frozenset({"READY", "LOGIN_REQUIRED", "CHALLENGED", UNCHECKED})


@dataclass(frozen=True)
class SessionStatus:
    status: str
    checked_at: datetime | None
    paused: bool = False


class AccountRepository:
    """Statuses of the sessions of one device; the session folders stay the source of truth."""

    def __init__(self, factory: SessionFactory, device_id: str) -> None:
        self._factory = factory
        self._device_id = device_id
        self._worker_id = uuid5(NAMESPACE_URL, f"fbcrawler-device:{device_id}")

    async def sync(self, sessions: Sequence[StoredSession]) -> None:
        """Make the rows match the sessions on disk; new ones start as unchecked."""
        await transact(self._factory, lambda s: self._sync(s, sessions), write=True)

    async def set_status(self, session_id: UUID, status: str, checked_at: datetime) -> None:
        if status not in STATUSES:
            raise ValueError(f"Trạng thái không hợp lệ: {status}")
        if checked_at.tzinfo is None:
            raise ValueError("checked_at must have a time zone")
        await transact(
            self._factory,
            lambda s: self._set(
                s, session_id, status, None if status == UNCHECKED else checked_at
            ),
            write=True,
        )

    async def set_paused(self, session_id: UUID, paused: bool) -> None:
        """Pause or resume a session; its login status is not touched."""
        await transact(self._factory, lambda s: self._pause(s, session_id, paused), write=True)

    async def statuses(self) -> dict[UUID, SessionStatus]:
        return await transact(self._factory, self._read, write=False)

    async def reset_all(self) -> None:
        await transact(self._factory, self._reset, write=True)

    def _profiles(self, session: Session) -> list[WorkerProfileModel]:
        return list(
            session.scalars(
                select(WorkerProfileModel).where(WorkerProfileModel.worker_id == self._worker_id)
            )
        )

    def _sync(self, session: Session, sessions: Sequence[StoredSession]) -> None:
        now = datetime.now(UTC)
        if session.get(WorkerNodeModel, self._worker_id) is None:
            session.add(
                WorkerNodeModel(
                    id=self._worker_id, hostname=self._device_id, last_heartbeat_at=now
                )
            )
            session.flush()
        wanted = {str(s.id) for s in sessions}
        existing = self._profiles(session)
        for row in existing:
            if row.local_profile_key not in wanted:
                session.delete(row)
        session.flush()
        have = {row.local_profile_key for row in existing if row.local_profile_key in wanted}
        for stored in sessions:
            if str(stored.id) in have:
                continue
            account = session.scalar(
                select(ProfileAccountModel).where(
                    ProfileAccountModel.facebook_account_id == stored.account_id
                )
            )
            if account is None:
                account = ProfileAccountModel(
                    id=uuid4(), facebook_account_id=stored.account_id, first_seen_at=now
                )
                session.add(account)
                session.flush()
            session.add(
                WorkerProfileModel(
                    id=uuid4(),
                    worker_id=self._worker_id,
                    account_id=account.id,
                    local_profile_key=str(stored.id),
                    session_status=UNCHECKED,
                    last_checked_at=None,
                )
            )
            session.flush()
        # Accounts no device profile points to any more.
        used = select(WorkerProfileModel.account_id)
        for orphan in session.scalars(
            select(ProfileAccountModel).where(ProfileAccountModel.id.not_in(used))
        ):
            session.delete(orphan)

    def _set(
        self, session: Session, session_id: UUID, status: str, checked_at: datetime | None
    ) -> None:
        for row in self._profiles(session):
            if row.local_profile_key == str(session_id):
                row.session_status = status
                row.last_checked_at = checked_at
                return
        raise LookupError("Session chưa được đồng bộ vào database")

    def _pause(self, session: Session, session_id: UUID, paused: bool) -> None:
        for row in self._profiles(session):
            if row.local_profile_key == str(session_id):
                row.paused = paused
                return
        raise LookupError("Session chưa được đồng bộ vào database")

    def _read(self, session: Session) -> dict[UUID, SessionStatus]:
        return {
            UUID(row.local_profile_key): SessionStatus(
                row.session_status, row.last_checked_at, row.paused
            )
            for row in self._profiles(session)
        }

    def _reset(self, session: Session) -> None:
        for row in self._profiles(session):
            row.session_status = UNCHECKED
            row.last_checked_at = None
