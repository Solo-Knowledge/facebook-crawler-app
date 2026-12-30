"""Session statuses kept in the database."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select

from fbcrawler.core.adapters.database.accounts import AccountRepository, SessionStatus
from fbcrawler.core.adapters.database.engine import SessionFactory
from fbcrawler.core.adapters.database.models import ProfileAccountModel
from fbcrawler.core.adapters.session_store import StoredSession


def stored(account_id: str) -> StoredSession:
    return StoredSession(uuid4(), f"s-{account_id}", account_id, "browser")


async def test_new_sessions_are_unchecked(database: SessionFactory) -> None:
    repo = AccountRepository(database, "dev")
    a = stored("1")
    await repo.sync([a])
    assert await repo.statuses() == {a.id: SessionStatus("UNCHECKED", None)}


async def test_status_round_trip_and_reset(database: SessionFactory) -> None:
    repo = AccountRepository(database, "dev")
    a, b = stored("1"), stored("2")
    await repo.sync([a, b])
    when = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
    await repo.set_status(a.id, "READY", when)
    assert (await repo.statuses())[a.id] == SessionStatus("READY", when)
    await repo.sync([a, b])
    assert (await repo.statuses())[a.id] == SessionStatus("READY", when)
    await repo.reset_all()
    assert set((await repo.statuses()).values()) == {SessionStatus("UNCHECKED", None)}


async def test_sync_drops_sessions_that_are_gone(database: SessionFactory) -> None:
    repo = AccountRepository(database, "dev")
    a, b = stored("1"), stored("2")
    await repo.sync([a, b])
    await repo.sync([b])
    assert set(await repo.statuses()) == {b.id}


async def test_devices_do_not_share_statuses(database: SessionFactory) -> None:
    a = stored("1")
    await AccountRepository(database, "one").sync([a])
    await AccountRepository(database, "two").sync([])
    assert set(await AccountRepository(database, "one").statuses()) == {a.id}


async def test_sync_removes_accounts_nobody_uses(database: SessionFactory) -> None:
    repo = AccountRepository(database, "dev")
    a, b = stored("1"), stored("2")
    await repo.sync([a, b])
    await repo.sync([b])
    with database() as session:
        accounts = session.scalars(select(ProfileAccountModel.facebook_account_id)).all()
    assert list(accounts) == ["2"]


async def test_paused_survives_status_changes_reset_sync_and_new_login(
    database: SessionFactory,
) -> None:
    repo = AccountRepository(database, "dev")
    a = stored("1")
    await repo.sync([a])
    assert (await repo.statuses())[a.id].paused is False
    await repo.set_paused(a.id, True)
    when = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)
    await repo.set_status(a.id, "READY", when)
    assert (await repo.statuses())[a.id] == SessionStatus("READY", when, True)
    await repo.sync([a])
    assert (await repo.statuses())[a.id].paused is True
    await repo.set_status(a.id, "LOGIN_REQUIRED", when)  # a new login or a check
    assert (await repo.statuses())[a.id].paused is True
    await repo.reset_all()
    assert (await repo.statuses())[a.id] == SessionStatus("UNCHECKED", None, True)
    await repo.set_paused(a.id, False)
    assert (await repo.statuses())[a.id].paused is False


async def test_pausing_an_unknown_session_fails(database: SessionFactory) -> None:
    import pytest

    with pytest.raises(LookupError):
        await AccountRepository(database, "dev").set_paused(uuid4(), True)
