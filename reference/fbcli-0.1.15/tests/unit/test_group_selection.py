"""Unit tests for group selection, target repository, and routing."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from fbcli.adapters.database.engines import open_local
from fbcli.adapters.database.local.repositories import LocalRepository
from fbcli.adapters.database.migration import migrate_local
from fbcli.application.groups import TargetService
from fbcli.cli.app import app
from fbcli.config.paths import Paths
from fbcli.domain.errors import CommandError
from fbcli.domain.groups import (
    GroupInfo,
    ScanEvidence,
    Target,
)


class InMemoryTargetRepository:
    """In-memory stub of TargetRepository port."""

    def __init__(self, database_id: uuid.UUID | None = None) -> None:
        self.database_id = database_id or uuid.uuid4()
        self.targets: dict[uuid.UUID, Target] = {}
        self.by_external_id: dict[str, Target] = {}

    async def get_database_id(self) -> uuid.UUID:
        return self.database_id

    async def add(self, groups: list[GroupInfo]) -> list[Target]:
        results: list[Target] = []
        for g in groups:
            if g.external_id in self.by_external_id:
                # Keep existing target without changing enabled, removed_at, priority, config
                results.append(self.by_external_id[g.external_id])
            else:
                tid = uuid.uuid4()
                gid = uuid.uuid4()
                target = Target(
                    id=tid,
                    group_id=gid,
                    external_group_id=g.external_id,
                    enabled=True,
                    removed_at=None,
                    name=g.name,
                    canonical_url=g.canonical_url,
                    priority=100,
                    config={},
                )
                self.targets[tid] = target
                self.by_external_id[g.external_id] = target
                results.append(target)
        return results

    async def set_enabled(self, target_id: uuid.UUID, enabled: bool) -> Target:
        if target_id not in self.targets:
            raise CommandError(code="TARGET_NOT_FOUND", message=f"Target {target_id} not found")
        t = self.targets[target_id]
        new_removed_at = None if enabled else t.removed_at
        updated = Target(
            id=t.id,
            group_id=t.group_id,
            external_group_id=t.external_group_id,
            enabled=enabled,
            removed_at=new_removed_at,
            name=t.name,
            canonical_url=t.canonical_url,
            priority=t.priority,
            config=t.config,
        )
        self.targets[target_id] = updated
        self.by_external_id[t.external_group_id] = updated
        return updated

    async def remove(self, target_id: uuid.UUID) -> Target:
        if target_id not in self.targets:
            raise CommandError(code="TARGET_NOT_FOUND", message=f"Target {target_id} not found")
        t = self.targets[target_id]
        updated = Target(
            id=t.id,
            group_id=t.group_id,
            external_group_id=t.external_group_id,
            enabled=False,
            removed_at=datetime.now(UTC),
            name=t.name,
            canonical_url=t.canonical_url,
            priority=t.priority,
            config=t.config,
        )
        self.targets[target_id] = updated
        self.by_external_id[t.external_group_id] = updated
        return updated

    async def list(self) -> list[Target]:
        return list(self.targets.values())


@pytest.fixture
def local_repo(tmp_path: Path) -> LocalRepository:
    paths = Paths.create(tmp_path)
    migrate_local(paths)
    factory = open_local(paths)
    return LocalRepository(factory)


@pytest.mark.asyncio
async def test_two_profiles_same_group_one_target_two_routings(
    local_repo: LocalRepository,
) -> None:
    """Two profiles adding same group results in one server target and two local routings."""
    target_repo = InMemoryTargetRepository()
    service = TargetService(local=local_repo, target_repo=target_repo)

    p1 = await local_repo.create_profile("Profile 1", "prof1")
    p2 = await local_repo.create_profile("Profile 2", "prof2")

    group = GroupInfo(
        external_id="10001",
        name="Python Community",
        canonical_url="https://facebook.com/groups/10001",
    )

    # Profile 1 adds group
    res1 = await service.add([group], profile_id=p1.id)
    assert len(res1) == 1
    assert res1[0].routing_saved is True
    assert res1[0].target is not None

    # Profile 2 adds same group
    res2 = await service.add([group], profile_id=p2.id)
    assert len(res2) == 1
    assert res2[0].routing_saved is True
    assert res2[0].target is not None

    # Only one target in server repo
    server_targets = await target_repo.list()
    assert len(server_targets) == 1
    assert res1[0].target.id == res2[0].target.id

    # Two routings in local repo for this group
    routings = await local_repo.list_target_routings(
        database_id=target_repo.database_id,
        external_group_id="10001",
    )
    assert len(routings) == 2
    profile_ids = {r.profile_id for r in routings}
    assert profile_ids == {p1.id, p2.id}


@pytest.mark.asyncio
async def test_disabled_removed_add_preserves_status_config_priority(
    local_repo: LocalRepository,
) -> None:
    """Re-adding disabled or removed target preserves status, config, and priority."""
    target_repo = InMemoryTargetRepository()
    service = TargetService(local=local_repo, target_repo=target_repo)
    p = await local_repo.create_profile("Prof", "prof")

    group = GroupInfo(external_id="20002", name="AI Research")
    (res,) = await service.add([group], profile_id=p.id)
    target = res.target
    assert target is not None

    # Manually customize priority, config, and mark removed
    now = datetime.now(UTC)
    custom_target = Target(
        id=target.id,
        group_id=target.group_id,
        external_group_id=target.external_group_id,
        enabled=False,
        removed_at=now,
        name=target.name,
        canonical_url=target.canonical_url,
        priority=42,
        config={"refresh_interval": 3600},
    )
    target_repo.targets[target.id] = custom_target
    target_repo.by_external_id[target.external_group_id] = custom_target

    # Re-adding the group must NOT re-enable or overwrite config/priority
    (res_readd,) = await service.add([group], profile_id=p.id)
    preserved = res_readd.target
    assert preserved is not None
    assert preserved.enabled is False
    assert preserved.removed_at == now
    assert preserved.priority == 42
    assert preserved.config == {"refresh_interval": 3600}


@pytest.mark.asyncio
async def test_restore_only_explicit_enable(local_repo: LocalRepository) -> None:
    """Target is restored from removed state only by explicit enable call."""
    target_repo = InMemoryTargetRepository()
    service = TargetService(local=local_repo, target_repo=target_repo)
    p = await local_repo.create_profile("Prof", "prof")

    group = GroupInfo(external_id="30003", name="ML Group")
    (res,) = await service.add([group], profile_id=p.id)
    assert res.target is not None

    # Remove target
    removed = await service.remove(res.target.id)
    assert removed.enabled is False
    assert removed.removed_at is not None

    # Re-adding does not restore
    (readd_res,) = await service.add([group], profile_id=p.id)
    assert readd_res.target is not None
    assert readd_res.target.enabled is False
    assert readd_res.target.removed_at is not None

    # Explicit enable restores target and clears removed_at
    restored = await service.set_enabled(res.target.id, enabled=True)
    assert restored.enabled is True
    assert restored.removed_at is None


@pytest.mark.asyncio
async def test_vanity_group_successfully_added(local_repo: LocalRepository) -> None:
    """Vanity group ID/URL like indiehackervn can be successfully added as a crawl target."""
    target_repo = InMemoryTargetRepository()
    service = TargetService(local=local_repo, target_repo=target_repo)
    p = await local_repo.create_profile("Prof", "prof")

    vanity_group = GroupInfo(
        external_id="indiehackervn",
        name="Indie Hackers VN",
        canonical_url="https://facebook.com/groups/indiehackervn",
    )

    results = await service.add([vanity_group], profile_id=p.id)
    assert len(results) == 1
    assert results[0].target is not None
    assert results[0].target.external_group_id == "indiehackervn"
    assert results[0].routing_saved is True
    assert results[0].error_code is None


@pytest.mark.asyncio
async def test_offline_candidates_target_status_unknown(local_repo: LocalRepository) -> None:
    """When target_repo is None (offline), candidates report target_status UNKNOWN."""
    p = await local_repo.create_profile("Prof", "prof")
    scan_id = await local_repo.start_scan(p.id)
    groups = [
        GroupInfo(external_id="40001", name="Offline Group 1"),
        GroupInfo(external_id="40002", name="Offline Group 2"),
    ]
    await local_repo.append_scan(scan_id, groups)
    await local_repo.finish_scan(scan_id, ScanEvidence(outcome="COMPLETED"))

    # TargetService without target_repo (offline)
    service = TargetService(local=local_repo, target_repo=None)
    candidates = await service.candidates(profile_id=p.id)

    assert len(candidates) == 2
    for c in candidates:
        assert c.target_status == "UNKNOWN"
        assert scan_id in c.scan_ids


@pytest.mark.asyncio
async def test_candidates_correlated_with_server_targets(local_repo: LocalRepository) -> None:
    """Candidates report accurate status (ENABLED, DISABLED, REMOVED, NOT_SELECTED)."""
    p = await local_repo.create_profile("Prof", "prof")
    scan_id = await local_repo.start_scan(p.id)
    groups = [
        GroupInfo(external_id="50001", name="G1"),
        GroupInfo(external_id="50002", name="G2"),
        GroupInfo(external_id="50003", name="G3"),
        GroupInfo(external_id="50004", name="G4"),
    ]
    await local_repo.append_scan(scan_id, groups)
    await local_repo.finish_scan(scan_id, ScanEvidence(outcome="COMPLETED"))

    target_repo = InMemoryTargetRepository()
    service = TargetService(local=local_repo, target_repo=target_repo)

    # Add G1 (enabled), G2 (disabled), G3 (removed), G4 left unselected
    (_r1,) = await service.add([groups[0]], profile_id=p.id)
    (r2,) = await service.add([groups[1]], profile_id=p.id)
    (r3,) = await service.add([groups[2]], profile_id=p.id)

    assert r2.target is not None
    await service.set_enabled(r2.target.id, enabled=False)

    assert r3.target is not None
    await service.remove(r3.target.id)

    candidates = await service.candidates(profile_id=p.id)
    cand_by_id = {c.group.external_id: c.target_status for c in candidates}

    assert cand_by_id["50001"] == "ENABLED"
    assert cand_by_id["50002"] == "DISABLED"
    assert cand_by_id["50003"] == "REMOVED"
    assert cand_by_id["50004"] == "NOT_SELECTED"


@pytest.mark.asyncio
async def test_server_first_commit_then_local_routing_partial_recovery(
    local_repo: LocalRepository,
) -> None:
    """If local routing fails after server commit, rerun fixes routing without duplicate target."""
    target_repo = InMemoryTargetRepository()

    # Mock local_repo to fail on first save_target_routing call
    original_save = local_repo.save_target_routing
    call_count = 0

    async def _flaky_save(
        database_id: uuid.UUID,
        external_group_id: str,
        profile_id: uuid.UUID,
        enabled: bool = True,
        priority: int = 100,
        access_status: str = "UNKNOWN",
    ) -> None:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise RuntimeError("Simulated SQLite disk error")
        await original_save(
            database_id=database_id,
            external_group_id=external_group_id,
            profile_id=profile_id,
            enabled=enabled,
            priority=priority,
            access_status=access_status,
        )

    local_repo.save_target_routing = _flaky_save  # type: ignore[assignment]
    service = TargetService(local=local_repo, target_repo=target_repo)
    p = await local_repo.create_profile("Prof", "prof")
    group = GroupInfo(external_id="60001", name="Resilient Group")

    # First attempt: server succeeds, local fails
    results = await service.add([group], profile_id=p.id)
    assert len(results) == 1
    assert results[0].target is not None
    assert results[0].routing_saved is False
    assert results[0].error_code == "LOCAL_ROUTING_FAILED"

    # Server target was committed
    assert len(await target_repo.list()) == 1

    # Second attempt: rerun fixes routing without duplicate target
    results2 = await service.add([group], profile_id=p.id)
    assert len(results2) == 1
    assert results2[0].target is not None
    assert results2[0].routing_saved is True
    assert results2[0].error_code is None

    # Server target is still exactly one
    assert len(await target_repo.list()) == 1
    assert results2[0].target.id == results[0].target.id

    # Local routing now exists
    routings = await local_repo.list_target_routings(target_repo.database_id, "60001")
    assert len(routings) == 1
    assert routings[0].profile_id == p.id


@pytest.mark.asyncio
async def test_env_switch_database_id_isolation(local_repo: LocalRepository) -> None:
    """Local routing isolated by database_id across different environments."""
    db1 = uuid.uuid4()
    db2 = uuid.uuid4()
    p = await local_repo.create_profile("Prof", "prof")

    await local_repo.save_target_routing(db1, "70001", p.id)
    await local_repo.save_target_routing(db2, "70002", p.id)

    routings_db1 = await local_repo.list_target_routings(db1)
    routings_db2 = await local_repo.list_target_routings(db2)

    assert len(routings_db1) == 1
    assert routings_db1[0].external_group_id == "70001"

    assert len(routings_db2) == 1
    assert routings_db2[0].external_group_id == "70002"


def test_no_selection_no_tty_rejects_rather_than_all(tmp_path: Path, monkeypatch) -> None:
    """In non-interactive mode without --select or --all, group add must reject rather than all."""
    runner = CliRunner()
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)

    scan_id = str(uuid.uuid4())
    result = runner.invoke(
        app,
        ["group", "add", "--from-scan", scan_id],
    )
    # Must fail with non-zero exit code
    assert result.exit_code != 0
    assert (
        isinstance(result.exception, CommandError)
        or "No groups selected" in result.output
        or "selection" in result.output.lower()
    )


def test_snapshot_selection_ids_must_belong_to_scan(tmp_path: Path) -> None:
    """Selected group IDs must exist in the specified scan snapshot."""
    env_file = tmp_path / ".env"
    env_file.write_text("FBCLI_DATABASE_URL=\n")
    paths = Paths.create(tmp_path / ".local")
    migrate_local(paths)
    factory = open_local(paths)
    repo = LocalRepository(factory)

    runner = CliRunner()
    import asyncio

    async def _setup() -> tuple[str, str]:
        p = await repo.create_profile("Prof", "prof")
        s_id = await repo.start_scan(p.id)
        await repo.append_scan(s_id, [GroupInfo(external_id="80001", name="In Scan")])
        await repo.finish_scan(s_id, ScanEvidence(outcome="COMPLETED"))
        return str(s_id), str(p.id)

    scan_id_str, _ = asyncio.run(_setup())

    # Try to select a group ID NOT in scan
    result = runner.invoke(
        app,
        [
            "--env-file",
            str(env_file),
            "group",
            "add",
            "--from-scan",
            scan_id_str,
            "--select",
            "99999",  # Not in scan
        ],
    )
    assert result.exit_code != 0
    assert (
        isinstance(result.exception, CommandError)
        or "not in scan" in result.output.lower()
        or "invalid_selection" in result.output.lower()
    )
