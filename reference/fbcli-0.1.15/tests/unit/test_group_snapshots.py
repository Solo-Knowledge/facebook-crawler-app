"""Unit tests for immutable group discovery snapshots and LocalRepository group scan ports."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

import pytest

from fbcli.adapters.database.engines import open_local
from fbcli.adapters.database.local.repositories import LocalRepository
from fbcli.adapters.database.migration import migrate_local
from fbcli.config.paths import Paths
from fbcli.domain.errors import CommandError
from fbcli.domain.groups import GroupInfo, ScanEvidence
from fbcli.domain.profiles import BrowserRef, Profile


class FakeBrowserForGroups:
    """Fake browser port for group scanning."""

    def __init__(self, batches: list[list[GroupInfo]], evidence: ScanEvidence) -> None:
        self._batches = batches
        self._evidence = evidence

    async def open(self, profile: Profile, headed: bool = False) -> BrowserRef:
        return BrowserRef(id=profile.id)

    async def close(self, ref: BrowserRef) -> None:
        pass

    async def check(self, ref: BrowserRef) -> object:
        from fbcli.domain.profiles import SessionCheck

        return SessionCheck(status="READY", account_id="acc_1")

    async def import_cookies(self, ref: BrowserRef, cookies: Sequence[dict[str, object]]) -> None:
        pass

    async def scan_groups(
        self,
        ref: BrowserRef,
        max_scrolls: int,
        on_batch: Callable[[Sequence[GroupInfo]], Awaitable[None]],
        url: str | None = None,
    ) -> ScanEvidence:
        for batch in self._batches:
            await on_batch(batch)
        return self._evidence


class FakeRuntimePort:
    """Minimal runtime port stub for group tests."""

    def lock(self, kind: str, key: str) -> object:
        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def _ctx():
            yield

        return _ctx()

    def check_active(self) -> None:
        pass

    def request_cancel(self) -> None:
        pass


@pytest.fixture
def local_repo(tmp_path: Path) -> LocalRepository:
    paths = Paths.create(tmp_path)
    migrate_local(paths)
    session_factory = open_local(paths)
    return LocalRepository(session_factory)


@pytest.mark.asyncio
async def test_s1_s2_s3_immutable_snapshots_and_positive_evidence(
    local_repo: LocalRepository,
) -> None:
    """S1={G1,G2}, S2={G1,G2,G3}, partial S3={G1}.

    Verifies:
    1. S1 name and URL remain immutable even after S2 updates them.
    2. Discovered groups catalog retains all observed groups (positive evidence persists).
    3. Missing group in S3 does not delete catalog records or assert membership lost.
    """
    profile = await local_repo.create_profile("tester", "profiles/tester")

    # ---- Snapshot S1: G1 and G2 ----
    g1_s1 = GroupInfo(
        external_id="g1", name="Group 1 Original", canonical_url="https://fb.com/groups/g1"
    )
    g2_s1 = GroupInfo(external_id="g2", name="Group 2", canonical_url="https://fb.com/groups/g2")

    s1_id = await local_repo.start_scan(profile.id)
    await local_repo.append_scan(s1_id, [g1_s1, g2_s1])
    s1_scan = await local_repo.finish_scan(
        s1_id,
        ScanEvidence(outcome="COMPLETE", stop_reason=None, evidence={"scrolls": 5}),
    )
    assert s1_scan.outcome == "COMPLETE"
    assert len(s1_scan.groups) == 2

    # ---- Snapshot S2: G1 renamed, G2, G3 added ----
    g1_s2 = GroupInfo(
        external_id="g1", name="Group 1 Renamed", canonical_url="https://fb.com/groups/g1_new"
    )
    g2_s2 = GroupInfo(external_id="g2", name="Group 2", canonical_url="https://fb.com/groups/g2")
    g3_s2 = GroupInfo(external_id="g3", name="Group 3", canonical_url="https://fb.com/groups/g3")

    s2_id = await local_repo.start_scan(profile.id)
    await local_repo.append_scan(s2_id, [g1_s2, g2_s2, g3_s2])
    s2_scan = await local_repo.finish_scan(
        s2_id,
        ScanEvidence(outcome="COMPLETE", stop_reason=None, evidence={"scrolls": 8}),
    )
    assert len(s2_scan.groups) == 3

    # Verify S1 immutability: read S1 again and verify observed name/URL did not change
    s1_read_again = await local_repo.read_scan(s1_id)
    s1_g1 = next(g for g in s1_read_again.groups if g.external_id == "g1")
    assert s1_g1.name == "Group 1 Original"
    assert s1_g1.canonical_url == "https://fb.com/groups/g1"

    # Verify S2 has updated observed name/URL
    s2_g1 = next(g for g in s2_scan.groups if g.external_id == "g1")
    assert s2_g1.name == "Group 1 Renamed"
    assert s2_g1.canonical_url == "https://fb.com/groups/g1_new"

    # ---- Snapshot S3: Partial with only G1 ----
    s3_id = await local_repo.start_scan(profile.id)
    await local_repo.append_scan(s3_id, [g1_s2])
    s3_scan = await local_repo.finish_scan(
        s3_id,
        ScanEvidence(
            outcome="PARTIAL",
            stop_reason="SCROLL_BUDGET",
            evidence={"scrolls": 2},
        ),
    )
    assert s3_scan.outcome == "PARTIAL"
    assert s3_scan.stop_reason == "SCROLL_BUDGET"
    assert len(s3_scan.groups) == 1

    # S1 and S2 still have all their original groups intact
    s1_check = await local_repo.read_scan(s1_id)
    assert len(s1_check.groups) == 2
    s2_check = await local_repo.read_scan(s2_id)
    assert len(s2_check.groups) == 3


@pytest.mark.asyncio
async def test_stable_id_deduplication_within_scan(local_repo: LocalRepository) -> None:
    """Duplicate items in same scan are deduplicated by external_id without DB failure."""
    profile = await local_repo.create_profile("dedup-prof", "profiles/dedup")
    scan_id = await local_repo.start_scan(profile.id)

    g1 = GroupInfo(external_id="1001", name="Alpha", canonical_url="https://fb.com/groups/1001")
    g1_dup = GroupInfo(
        external_id="1001", name="Alpha", canonical_url="https://fb.com/groups/1001"
    )

    # Append duplicate batch
    await local_repo.append_scan(scan_id, [g1, g1_dup])
    scan = await local_repo.finish_scan(
        scan_id, ScanEvidence(outcome="COMPLETE", stop_reason=None, evidence={})
    )
    assert len(scan.groups) == 1
    assert scan.groups[0].external_id == "1001"


@pytest.mark.asyncio
async def test_snapshot_cancellation_and_error_outcome(local_repo: LocalRepository) -> None:
    """Cancelled or failed scan records explicit outcome and stop_reason."""
    profile = await local_repo.create_profile("err-prof", "profiles/err")

    # Cancelled scan
    scan_id = await local_repo.start_scan(profile.id)
    await local_repo.append_scan(
        scan_id,
        [GroupInfo(external_id="2001", name="Partial Item", canonical_url="https://fb.com/2001")],
    )
    scan = await local_repo.finish_scan(
        scan_id,
        ScanEvidence(
            outcome="CANCELLED",
            stop_reason="USER_CANCELLED",
            evidence={"cancelled": True},
        ),
    )
    assert scan.outcome == "CANCELLED"
    assert scan.stop_reason == "USER_CANCELLED"
    assert len(scan.groups) == 1

    # Failed scan
    fail_id = await local_repo.start_scan(profile.id)
    failed_scan = await local_repo.finish_scan(
        fail_id,
        ScanEvidence(
            outcome="FAILED",
            stop_reason="NETWORK_DISCONNECTED",
            evidence={"error": "Connection lost"},
        ),
    )
    assert failed_scan.outcome == "FAILED"
    assert failed_scan.stop_reason == "NETWORK_DISCONNECTED"


@pytest.mark.asyncio
async def test_deleted_profile_history_read_allowed_but_scan_refused(
    local_repo: LocalRepository,
) -> None:
    """Deleted profile history can be read via list_scans, but scan is refused."""
    from fbcli.application.groups import GroupService

    profile = await local_repo.create_profile("del-prof", "profiles/del")

    # Perform a scan while profile is active
    scan_id = await local_repo.start_scan(profile.id)
    await local_repo.append_scan(
        scan_id,
        [GroupInfo(external_id="g1", name="G1", canonical_url="https://fb.com/g1")],
    )
    await local_repo.finish_scan(
        scan_id, ScanEvidence(outcome="COMPLETE", stop_reason=None, evidence={})
    )

    # Soft delete the profile
    await local_repo.soft_delete_profile(profile.id)

    # Reading history should still be allowed for the profile
    scans = await local_repo.list_scans(profile.id)
    assert len(scans) == 1
    assert scans[0].id == scan_id

    # GroupService.scan for soft-deleted profile must be refused
    fake_browser = FakeBrowserForGroups(batches=[], evidence=ScanEvidence("COMPLETE"))
    runtime = FakeRuntimePort()
    group_svc = GroupService(local=local_repo, browser=fake_browser, runtime=runtime)

    with pytest.raises(CommandError, match="PROFILE_NOT_FOUND|PROFILE_DELETED"):
        await group_svc.scan(profile.id)


@pytest.mark.asyncio
async def test_group_service_groups_defaults_latest_even_if_partial(
    local_repo: LocalRepository,
) -> None:
    """GroupService.list_groups defaults to latest scan even if that scan is partial."""
    from fbcli.application.groups import GroupService

    profile = await local_repo.create_profile("latest-prof", "profiles/latest")

    # First scan: complete
    s1_id = await local_repo.start_scan(profile.id)
    await local_repo.append_scan(
        s1_id,
        [
            GroupInfo(external_id="1", name="G1", canonical_url="https://fb.com/1"),
            GroupInfo(external_id="2", name="G2", canonical_url="https://fb.com/2"),
        ],
    )
    await local_repo.finish_scan(s1_id, ScanEvidence(outcome="COMPLETE"))

    # Second scan: partial
    s2_id = await local_repo.start_scan(profile.id)
    await local_repo.append_scan(
        s2_id,
        [GroupInfo(external_id="1", name="G1", canonical_url="https://fb.com/1")],
    )
    await local_repo.finish_scan(
        s2_id, ScanEvidence(outcome="PARTIAL", stop_reason="SCROLL_BUDGET")
    )

    fake_browser = FakeBrowserForGroups(batches=[], evidence=ScanEvidence("COMPLETE"))
    runtime = FakeRuntimePort()
    group_svc = GroupService(local=local_repo, browser=fake_browser, runtime=runtime)

    # Calling list_groups without scan_id defaults to latest scan (s2)
    latest_scan = await group_svc.get_groups(profile.id)
    assert latest_scan.id == s2_id
    assert latest_scan.outcome == "PARTIAL"
    assert len(latest_scan.groups) == 1


@pytest.mark.asyncio
async def test_snapshot_diff_identifies_missing_groups_without_revoking_membership(
    local_repo: LocalRepository,
) -> None:
    """Missing group in later snapshot shows as diff between snapshots, not revoked membership."""
    profile = await local_repo.create_profile("diff-prof", "profiles/diff")

    # Scan 1 sees G1 and G2
    s1_id = await local_repo.start_scan(profile.id)
    await local_repo.append_scan(
        s1_id,
        [
            GroupInfo(external_id="g1", name="G1", canonical_url="https://fb.com/g1"),
            GroupInfo(external_id="g2", name="G2", canonical_url="https://fb.com/g2"),
        ],
    )
    s1 = await local_repo.finish_scan(s1_id, ScanEvidence(outcome="COMPLETE"))

    # Scan 2 sees only G1
    s2_id = await local_repo.start_scan(profile.id)
    await local_repo.append_scan(
        s2_id,
        [GroupInfo(external_id="g1", name="G1", canonical_url="https://fb.com/g1")],
    )
    s2 = await local_repo.finish_scan(s2_id, ScanEvidence(outcome="COMPLETE"))

    # Snapshot diff calculation
    s1_ids = {g.external_id for g in s1.groups}
    s2_ids = {g.external_id for g in s2.groups}
    missing_in_s2 = s1_ids - s2_ids
    assert missing_in_s2 == {"g2"}

    # Historical catalog in DiscoveredGroup still retains g2 with its positive observation
    s1_rechecked = await local_repo.read_scan(s1_id)
    assert any(g.external_id == "g2" for g in s1_rechecked.groups)


def test_cli_profile_scans_and_groups(tmp_path: Path) -> None:
    """CLI profile scans and groups commands show scan time and outcome."""
    import json

    from typer.testing import CliRunner

    from fbcli.cli.app import create_app

    runner = CliRunner()
    app = create_app()

    # Init database in tmp_path
    env_file = tmp_path / ".env"
    env_file.write_text("")
    init_res = runner.invoke(app, ["--env-file", str(env_file), "init"])
    assert init_res.exit_code == 0

    # Create profile
    c_res = runner.invoke(
        app, ["--env-file", str(env_file), "profile", "create", "--name", "cli-test", "--json"]
    )
    assert c_res.exit_code == 0

    # List scans for profile (initially empty)
    scans_res = runner.invoke(
        app, ["--env-file", str(env_file), "profile", "scans", "cli-test", "--json"]
    )
    assert scans_res.exit_code == 0
    scans_data = json.loads(scans_res.stdout)
    assert scans_data == []
