"""Integration tests for TargetRepository with PostgreSQL and SQLite databases."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from typer.testing import CliRunner

from fbcli.adapters.database.engines import open_local
from fbcli.adapters.database.local.repositories import LocalRepository
from fbcli.adapters.database.migration import migrate_local, migrate_server
from fbcli.adapters.database.server.models import (
    CrawlTarget as CrawlTargetModel,
)
from fbcli.adapters.database.server.models import (
    Group as GroupModel,
)
from fbcli.adapters.database.server.models import (
    Post as PostModel,
)
from fbcli.adapters.database.server.repositories import TargetRepository
from fbcli.application.groups import TargetService
from fbcli.cli.app import app
from fbcli.config.paths import Paths
from fbcli.domain.groups import GroupInfo
from tests.integration.conftest import DOCKER_AVAILABLE


@pytest.fixture(scope="module")
def postgres_engine():
    if not DOCKER_AVAILABLE:
        pytest.skip("Docker not available")
    from scripts.fixture_services import start_fixture_services, stop_fixture_services

    run_id = "test-pg-targets"
    manifest = start_fixture_services(run_id=run_id, services=["postgres"])
    pg_url = manifest["endpoints"]["postgres"]
    sa_url = pg_url.replace("postgresql://", "postgresql+psycopg://")
    engine = create_engine(sa_url)

    # Apply server migrations
    migrate_server(sa_url)

    yield engine

    engine.dispose()
    stop_fixture_services(run_id=run_id)


@pytest.mark.skipif(not DOCKER_AVAILABLE, reason="Docker is not available")
@pytest.mark.asyncio
async def test_server_target_repository_lifecycle(postgres_engine) -> None:
    """TargetRepository add, idempotent preservation, set_enabled, and remove on PostgreSQL."""
    session_factory = sessionmaker(bind=postgres_engine)
    repo = TargetRepository(session_factory)

    group = GroupInfo(
        external_id=f"grp_{uuid.uuid4().hex[:8]}",
        name="Target Test Group",
        canonical_url="https://facebook.com/groups/test",
    )

    # Add target
    targets = await repo.add([group])
    assert len(targets) == 1
    t = targets[0]
    assert t.external_group_id == group.external_id
    assert t.enabled is True
    assert t.removed_at is None
    assert t.priority == 100

    # Custom update directly on database row to simulate crawler config
    with session_factory() as session:
        row = session.scalars(select(CrawlTargetModel).where(CrawlTargetModel.id == t.id)).first()
        assert row is not None
        row.priority = 50
        row.config = {"max_scrolls": 100}
        row.enabled = False
        session.commit()

    # Re-adding the target must NOT overwrite priority, config, or enabled status
    targets2 = await repo.add([group])
    assert len(targets2) == 1
    t2 = targets2[0]
    assert t2.id == t.id
    assert t2.priority == 50
    assert t2.config == {"max_scrolls": 100}
    assert t2.enabled is False

    # Remove target soft-deletes
    removed = await repo.remove(t.id)
    assert removed.enabled is False
    assert removed.removed_at is not None

    # Re-add still preserves removed status
    targets3 = await repo.add([group])
    assert targets3[0].removed_at is not None
    assert targets3[0].enabled is False

    # Explicit enable restores target and clears removed_at
    restored = await repo.set_enabled(t.id, enabled=True)
    assert restored.enabled is True
    assert restored.removed_at is None


@pytest.mark.skipif(not DOCKER_AVAILABLE, reason="Docker is not available")
@pytest.mark.asyncio
async def test_remove_leaves_posts_and_groups_unchanged(postgres_engine) -> None:
    """Removing a target must leave groups and posts intact in server database."""
    session_factory = sessionmaker(bind=postgres_engine)
    repo = TargetRepository(session_factory)

    ext_id = f"grp_{uuid.uuid4().hex[:8]}"
    group = GroupInfo(external_id=ext_id, name="Active Group")
    (target,) = await repo.add([group])

    # Insert a dummy post under this group
    post_id = uuid.uuid4()
    now = datetime.now(UTC)
    with session_factory() as session:
        post_row = PostModel(
            id=post_id,
            group_id=target.group_id,
            external_post_id=f"post_{uuid.uuid4().hex[:8]}",
            permalink=f"https://facebook.com/groups/{target.external_group_id}/posts/{post_id}",
            content="Sample post text",
            time_confidence="EXACT",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(post_row)
        session.commit()

    # Remove target
    await repo.remove(target.id)

    # Verify group and post rows still exist
    with session_factory() as session:
        group_row = session.scalars(
            select(GroupModel).where(GroupModel.id == target.group_id)
        ).first()
        assert group_row is not None
        assert group_row.external_group_id == ext_id

        post_found = session.scalars(select(PostModel).where(PostModel.id == post_id)).first()
        assert post_found is not None
        assert post_found.content == "Sample post text"


@pytest.mark.skipif(not DOCKER_AVAILABLE, reason="Docker is not available")
@pytest.mark.asyncio
async def test_two_profiles_one_target_postgres_sqlite(postgres_engine, tmp_path: Path) -> None:
    """Two profiles routing to one PostgreSQL target with local SQLite routing."""
    server_factory = sessionmaker(bind=postgres_engine)
    server_repo = TargetRepository(server_factory)

    paths = Paths.create(tmp_path)
    migrate_local(paths)
    local_factory = open_local(paths)
    local_repo = LocalRepository(local_factory)

    p1 = await local_repo.create_profile("P1", "p1")
    p2 = await local_repo.create_profile("P2", "p2")

    group = GroupInfo(
        external_id=str(int(uuid.uuid4().int % 10000000000)),
        name="Shared Group",
        canonical_url="https://facebook.com/groups/shared",
    )

    service = TargetService(local=local_repo, target_repo=server_repo)
    res1 = await service.add([group], profile_id=p1.id)
    res2 = await service.add([group], profile_id=p2.id)

    assert res1[0].target is not None
    assert res2[0].target is not None
    assert res1[0].target.id == res2[0].target.id

    db_id = await server_repo.get_database_id()
    routings = await local_repo.list_target_routings(db_id, group.external_id)
    assert len(routings) == 2
    assert {r.profile_id for r in routings} == {p1.id, p2.id}


@pytest.mark.skipif(not DOCKER_AVAILABLE, reason="Docker is not available")
def test_cli_group_crud_json_workflow(postgres_engine, tmp_path: Path) -> None:
    """CLI group add, list, disable, enable, and remove never prompt and output valid JSON."""
    # Build env file pointing to postgres engine and tmp_path
    sa_url = postgres_engine.url.render_as_string(hide_password=False)
    env_file = tmp_path / ".env"
    env_file.write_text(f"FBCLI_DATABASE_URL={sa_url}\n")

    paths = Paths.create(tmp_path / ".local")
    migrate_local(paths)
    local_factory = open_local(paths)
    local_repo = LocalRepository(local_factory)

    prof = asyncio.run(local_repo.create_profile("CLIProf", "cliprof"))

    runner = CliRunner()
    target_ext_id = str(int(uuid.uuid4().int % 10000000000))

    # 1. group add --json
    res_add = runner.invoke(
        app,
        [
            "--env-file",
            str(env_file),
            "group",
            "add",
            target_ext_id,
            "--profile",
            prof.name,
            "--json",
        ],
    )
    assert res_add.exit_code == 0
    data_add = json.loads(res_add.output)
    assert isinstance(data_add, list)
    assert data_add[0]["external_id"] == target_ext_id
    assert data_add[0]["status"] == "ADDED"
    assert data_add[0]["routing_saved"] is True

    # 2. group list --json
    res_list = runner.invoke(
        app,
        ["--env-file", str(env_file), "group", "list", "--json"],
    )
    assert res_list.exit_code == 0
    data_list = json.loads(res_list.output)
    assert isinstance(data_list, list)
    matching = [t for t in data_list if t["external_group_id"] == target_ext_id]
    assert len(matching) == 1
    assert matching[0]["enabled"] is True
    assert matching[0]["removed_at"] is None

    # 3. group disable --json
    res_disable = runner.invoke(
        app,
        ["--env-file", str(env_file), "group", "disable", target_ext_id, "--json"],
    )
    assert res_disable.exit_code == 0
    data_disable = json.loads(res_disable.output)
    assert data_disable["enabled"] is False

    # 4. group enable --json
    res_enable = runner.invoke(
        app,
        ["--env-file", str(env_file), "group", "enable", target_ext_id, "--json"],
    )
    assert res_enable.exit_code == 0
    data_enable = json.loads(res_enable.output)
    assert data_enable["enabled"] is True
    assert data_enable["removed_at"] is None

    # 5. group remove --json
    res_remove = runner.invoke(
        app,
        ["--env-file", str(env_file), "group", "remove", target_ext_id, "--json"],
    )
    assert res_remove.exit_code == 0
    data_remove = json.loads(res_remove.output)
    assert data_remove["enabled"] is False
    assert data_remove["removed_at"] is not None
