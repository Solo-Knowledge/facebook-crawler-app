"""Integration tests for server-managed workflow, profile sync, group scan grants, and planning."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fbcli.adapters.database.local.fs_profiles import LocalProfileManager
from fbcli.adapters.database.server.models import (
    Group,
    GroupAccessGrantModel,
    ProfileAccountModel,
    ServerBase,
    WorkerProfileModel,
)
from fbcli.adapters.database.server.repositories import PlanningRepository, TargetRepository
from fbcli.adapters.database.server.stateless_repositories import (
    AccessGrantRepository,
    AccountRepository,
    CrawlLeaseRepository,
    WorkerProfileRepository,
    WorkerRepository,
)
from fbcli.application.groups import GroupService
from fbcli.application.profiles import ProfileService
from fbcli.config.paths import Paths
from fbcli.domain.crawl import CrawlConfig
from fbcli.domain.groups import GroupInfo
from fbcli.domain.profiles import BrowserRef, Profile, SessionCheck


@pytest.fixture
def server_session_factory() -> sessionmaker[Any]:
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


class FakeBrowserRuntime:
    """Fake BrowserPort for integration testing."""

    def __init__(self, check_result: SessionCheck) -> None:
        self.check_result = check_result
        self.opened: list[Profile] = []

    async def open(self, profile: Profile, headed: bool = False) -> BrowserRef:
        self.opened.append(profile)
        return BrowserRef(id=profile.id)

    async def close(self, ref: BrowserRef) -> None:
        pass

    async def check(self, ref: BrowserRef) -> SessionCheck:
        return self.check_result

    async def import_cookies(self, ref: BrowserRef, cookies: list[dict[str, object]]) -> None:
        pass


class FakeRuntimePort:
    """Fake RuntimePort for locks."""

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lock(self, kind: str, key: str):
        yield

    def check_active(self) -> None:
        pass

    def request_cancel(self) -> None:
        pass


@pytest.mark.asyncio
async def test_server_planning_with_access_grants(
    server_session_factory: sessionmaker[Any],
) -> None:
    # 1. Setup server worker, account, groups, crawl targets, and access grants
    worker_repo = WorkerRepository(server_session_factory)
    account_repo = AccountRepository(server_session_factory)
    worker_profile_repo = WorkerProfileRepository(server_session_factory)
    grant_repo = AccessGrantRepository(server_session_factory)
    lease_repo = CrawlLeaseRepository(server_session_factory)
    target_repo = TargetRepository(server_session_factory)

    worker_id = uuid4()
    await worker_repo.register_or_heartbeat(worker_id, "test-worker", "Worker 1")

    other_worker_id = uuid4()
    await worker_repo.register_or_heartbeat(other_worker_id, "other-worker", "Worker 2")

    account = await account_repo.upsert_account("100000000000009", "Test User")
    local_profile_id = uuid4()

    # Register local profile presence for worker
    await worker_profile_repo.register_presence(
        worker_id=worker_id,
        account_id=account.id,
        local_profile_key=str(local_profile_id),
        session_status="READY",
    )

    # Add 3 crawl targets on server:
    # 1: target_with_grant - account has grant, not leased
    # 2: target_without_grant - account has NO grant
    # 3: target_leased_other - account has grant, but leased by other worker
    targets = await target_repo.add(
        [
            GroupInfo(
                external_id="111", name="Target 1", canonical_url="https://fb.com/groups/111"
            ),
            GroupInfo(
                external_id="222", name="Target 2", canonical_url="https://fb.com/groups/222"
            ),
            GroupInfo(
                external_id="333", name="Target 3", canonical_url="https://fb.com/groups/333"
            ),
        ]
    )
    t1, _, t3 = targets[0], targets[1], targets[2]

    # Grants: account has grant for t1 and t3, but NOT t2
    await grant_repo.record_grant(account.id, t1.group_id, "MEMBER")
    await grant_repo.record_grant(account.id, t3.group_id, "MEMBER")

    # Lease t3 to other_worker_id with future expiration
    now = datetime.now(UTC)
    await lease_repo.acquire_lease(
        target_id=t3.id,
        worker_id=other_worker_id,
        account_id=account.id,
        mode="discover",
        lease_token="token-xyz",
        expires_at=now + timedelta(minutes=15),
    )

    # PlanningRepository wired to server DB and worker_id
    planning_repo = PlanningRepository(
        session_factory=server_session_factory,
        local_repo=None,
        worker_id=worker_id,
    )

    config = CrawlConfig(mode="discover", all_targets=True)
    items, unrouted = await planning_repo.plan_with_reasons(config, now)

    # Assertions:
    # t1 must be planned with profile_id matching local_profile_key
    assert len(items) == 1
    assert items[0].target_id == t1.id
    assert items[0].profile_id == local_profile_id
    assert items[0].external_group_id == "111"

    # t2 and t3 must be unrouted with clear reasons
    unrouted_map = {u.external_group_id: u for u in unrouted}
    assert "222" in unrouted_map
    assert "not available on this worker" in unrouted_map["222"].reason.lower()

    assert "333" in unrouted_map
    assert "leased" in unrouted_map["333"].reason.lower()


@pytest.mark.asyncio
async def test_profile_service_syncs_to_server_database(
    server_session_factory: sessionmaker[Any], tmp_path: Path
) -> None:
    # Test that ProfileService registers presence and account binding on server DB
    paths = Paths.create(tmp_path / ".local")
    fs_manager = LocalProfileManager(paths)
    worker_id = UUID(fs_manager.get_device_id())

    account_repo = AccountRepository(server_session_factory)
    worker_profile_repo = WorkerProfileRepository(server_session_factory)
    worker_repo = WorkerRepository(server_session_factory)

    browser = FakeBrowserRuntime(SessionCheck(status="READY", account_id="100000000000009"))
    runtime = FakeRuntimePort()

    profile_service = ProfileService(
        local=fs_manager,
        browser=browser,
        runtime=runtime,
        account_repo=account_repo,
        worker_profile_repo=worker_profile_repo,
        worker_repo=worker_repo,
        worker_id=worker_id,
    )

    # Create profile without cookies (interactive login simulation)
    results = await profile_service.create(name="worker-profile")
    assert len(results) == 1
    created_prof = results[0].profile
    assert created_prof is not None
    assert created_prof.account_id == "100000000000009"
    assert created_prof.session_status == "READY"

    # Verify server DB state
    session = server_session_factory()
    try:
        # Account registered in profile_accounts
        acc = session.scalars(
            select(ProfileAccountModel).where(
                ProfileAccountModel.facebook_account_id == "100000000000009"
            )
        ).first()
        assert acc is not None
        assert acc.display_name == "worker-profile"

        # Worker profile registered in worker_profiles
        wp = session.scalars(
            select(WorkerProfileModel).where(
                WorkerProfileModel.worker_id == worker_id,
                WorkerProfileModel.account_id == acc.id,
            )
        ).first()
        assert wp is not None
        assert wp.local_profile_key == str(created_prof.id)
        assert wp.session_status == "READY"
    finally:
        session.close()


@pytest.mark.asyncio
async def test_group_service_records_scanned_groups_and_grants(
    server_session_factory: sessionmaker[Any],
) -> None:
    # Test that GroupService recording scanned groups updates groups and group_access_grants on server DB
    account_repo = AccountRepository(server_session_factory)
    grant_repo = AccessGrantRepository(server_session_factory)

    acc = await account_repo.upsert_account("100000000000009", "Scanner Account")

    group_service = GroupService(
        local=None,
        browser=None,
        runtime=None,
        session_factory=server_session_factory,
        grant_repo=grant_repo,
        account_repo=account_repo,
    )

    scanned_groups = [
        GroupInfo(
            external_id="grp-alpha",
            name="Alpha Group",
            canonical_url="https://fb.com/groups/grp-alpha",
        ),
        GroupInfo(
            external_id="grp-beta",
            name="Beta Group",
            canonical_url="https://fb.com/groups/grp-beta",
        ),
    ]

    await group_service.record_scanned_groups(acc.id, scanned_groups, access_status="MEMBER")

    session = server_session_factory()
    try:
        # Check groups table
        groups = list(session.scalars(select(Group).order_by(Group.external_group_id)).all())
        assert len(groups) == 2
        assert groups[0].external_group_id == "grp-alpha"
        assert groups[0].name == "Alpha Group"
        assert groups[1].external_group_id == "grp-beta"

        # Check group_access_grants table
        grants = list(
            session.scalars(
                select(GroupAccessGrantModel).where(GroupAccessGrantModel.account_id == acc.id)
            ).all()
        )
        assert len(grants) == 2
        assert all(g.access_status == "MEMBER" for g in grants)
    finally:
        session.close()
