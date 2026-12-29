"""Unit tests for stateless server repositories."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fbcli.adapters.database.server.models import CrawlTarget, Group, ServerBase
from fbcli.adapters.database.server.stateless_repositories import (
    AccessGrantRepository,
    AccountRepository,
    CrawlLeaseRepository,
    WorkerProfileRepository,
    WorkerRepository,
)


@pytest.fixture
def server_session_factory() -> Iterator[sessionmaker[Any]]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerBase.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    try:
        yield factory
    finally:
        engine.dispose()


@pytest.mark.asyncio
async def test_worker_repository(server_session_factory: sessionmaker[Any]) -> None:
    repo = WorkerRepository(server_session_factory)
    worker_id = uuid4()
    worker = await repo.register_or_heartbeat(worker_id, "test-hostname", "label-1")
    assert worker.id == worker_id
    assert worker.hostname == "test-hostname"
    assert worker.installation_label == "label-1"

    fetched = await repo.get_worker(worker_id)
    assert fetched is not None
    assert fetched.id == worker_id

    missing = await repo.get_worker(uuid4())
    assert missing is None


@pytest.mark.asyncio
async def test_account_repository(server_session_factory: sessionmaker[Any]) -> None:
    repo = AccountRepository(server_session_factory)
    account = await repo.upsert_account("100000000000009", "Test User")
    assert account.facebook_account_id == "100000000000009"
    assert account.display_name == "Test User"
    assert account.status == "ACTIVE"

    fetched = await repo.get_account("100000000000009")
    assert fetched is not None
    assert fetched.id == account.id

    updated = await repo.update_status("100000000000009", "CHECKPOINT")
    assert updated.status == "CHECKPOINT"


@pytest.mark.asyncio
async def test_worker_profile_repository(server_session_factory: sessionmaker[Any]) -> None:
    w_repo = WorkerRepository(server_session_factory)
    a_repo = AccountRepository(server_session_factory)
    wp_repo = WorkerProfileRepository(server_session_factory)

    worker_id = uuid4()
    await w_repo.register_or_heartbeat(worker_id, "host-1")
    account = await a_repo.upsert_account("999999", "Profile Owner")

    profile = await wp_repo.register_presence(worker_id, account.id, "profile-key-1", "READY")
    assert profile.local_profile_key == "profile-key-1"
    assert profile.session_status == "READY"

    profiles = await wp_repo.list_worker_profiles(worker_id)
    assert len(profiles) == 1
    assert profiles[0].account_id == account.id

    updated = await wp_repo.update_session_status(worker_id, account.id, "EXPIRED")
    assert updated is not None
    assert updated.session_status == "EXPIRED"


@pytest.mark.asyncio
async def test_access_grant_repository(server_session_factory: sessionmaker[Any]) -> None:
    a_repo = AccountRepository(server_session_factory)
    g_repo = AccessGrantRepository(server_session_factory)

    account = await a_repo.upsert_account("111111", "Grant User")

    # Create group in db
    group_id = uuid4()
    with server_session_factory() as session:
        session.add(
            Group(
                id=group_id,
                external_group_id="ext-grp-1",
                name="Test Group",
                canonical_url="https://facebook.com/groups/test",
                first_seen_at=datetime.now(UTC),
                last_seen_at=datetime.now(UTC),
            )
        )
        session.commit()

    grant = await g_repo.record_grant(account.id, group_id, "MEMBER")
    assert grant.access_status == "MEMBER"

    grants_acc = await g_repo.list_grants_for_account(account.id)
    assert len(grants_acc) == 1

    grants_grp = await g_repo.list_grants_for_group(group_id)
    assert len(grants_grp) == 1

    has_access = await g_repo.check_access(account.id, group_id)
    assert has_access is True


@pytest.mark.asyncio
async def test_crawl_lease_repository(server_session_factory: sessionmaker[Any]) -> None:
    w_repo = WorkerRepository(server_session_factory)
    a_repo = AccountRepository(server_session_factory)
    lease_repo = CrawlLeaseRepository(server_session_factory)

    worker_id = uuid4()
    await w_repo.register_or_heartbeat(worker_id, "lease-worker")
    account = await a_repo.upsert_account("222222", "Lease User")

    target_id = uuid4()
    with server_session_factory() as session:
        group = Group(
            id=uuid4(),
            external_group_id="ext-grp-lease",
            name="Lease Group",
            canonical_url="https://facebook.com/groups/lease",
            first_seen_at=datetime.now(UTC),
            last_seen_at=datetime.now(UTC),
        )
        session.add(group)
        session.commit()
        target = CrawlTarget(id=target_id, group_id=group.id)
        session.add(target)
        session.commit()

    future = datetime.now(UTC) + timedelta(minutes=15)
    acquired = await lease_repo.acquire_lease(
        target_id, worker_id, account.id, "discover", "token-1", future
    )
    assert acquired is True

    leased = await lease_repo.is_leased(target_id)
    assert leased is True

    # Another worker cannot acquire active lease
    other_worker = uuid4()
    await w_repo.register_or_heartbeat(other_worker, "other-worker")
    acquired_other = await lease_repo.acquire_lease(
        target_id, other_worker, account.id, "discover", "token-2", future
    )
    assert acquired_other is False

    # Renew lease
    renewed = await lease_repo.renew_lease(target_id, "token-1", future + timedelta(minutes=5))
    assert renewed is True

    # Release lease
    released = await lease_repo.release_lease(target_id, "token-1")
    assert released is True

    leased_after = await lease_repo.is_leased(target_id)
    assert leased_after is False
