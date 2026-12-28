"""Unit tests for target routing synchronization and doctor routing checks."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from typer.testing import CliRunner

from fbcli.adapters.database.engines import open_local
from fbcli.adapters.database.local.repositories import LocalRepository
from fbcli.adapters.database.migration import migrate_local
from fbcli.adapters.database.server.models import AppMetadata, ServerBase
from fbcli.cli.app import create_app
from fbcli.config.paths import Paths

runner = CliRunner()


@pytest.mark.asyncio
async def test_sync_target_routings_rebinding(tmp_path: Path) -> None:
    """LocalRepository.sync_target_routings rebinds orphan routings to the new database_id."""
    paths = Paths.create(tmp_path)
    migrate_local(paths)
    factory = open_local(paths)
    repo = LocalRepository(factory)

    profile = await repo.create_profile("test_profile", "profiles/p1")

    legacy_db_1 = uuid4()
    legacy_db_2 = uuid4()
    target_db = uuid4()

    await repo.save_target_routing(legacy_db_1, "grp_1", profile.id)
    await repo.save_target_routing(legacy_db_1, "grp_2", profile.id)
    await repo.save_target_routing(legacy_db_2, "grp_1", profile.id)
    await repo.save_target_routing(legacy_db_2, "grp_3", profile.id)

    updated = await repo.sync_target_routings(target_db)
    assert updated >= 3

    synced = await repo.list_target_routings(target_db)
    synced_group_ids = {r.external_group_id for r in synced}
    assert synced_group_ids == {"grp_1", "grp_2", "grp_3"}


def test_cli_group_sync_routing_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """CLI fbcli group sync-routing synchronizes local routings to server database."""
    monkeypatch.chdir(tmp_path)
    server_db_path = tmp_path / "server.sqlite"
    server_engine = create_engine(f"sqlite:///{server_db_path}")
    ServerBase.metadata.create_all(server_engine)

    db_id = uuid4()
    now = datetime.now(UTC)
    with server_engine.begin() as conn:
        conn.execute(AppMetadata.__table__.insert().values(database_id=db_id, created_at=now))
    server_engine.dispose()

    env_file = tmp_path / ".env"
    env_file.write_text(f"FBCLI_DATABASE_URL=sqlite:///{server_db_path}\n")

    app = create_app()

    paths = Paths.create(tmp_path)
    migrate_local(paths)
    factory = open_local(paths)
    repo = LocalRepository(factory)
    profile = asyncio.run(repo.create_profile("sync_prof", "profiles/sp"))
    old_db_id = uuid4()
    asyncio.run(repo.save_target_routing(old_db_id, "grp_123", profile.id))

    result = runner.invoke(app, ["--env-file", str(env_file), "group", "sync-routing", "--json"])
    assert result.exit_code == 0
    assert str(db_id) in result.stdout

    doc_result = runner.invoke(app, ["--env-file", str(env_file), "doctor", "--json"])
    assert doc_result.exit_code == 0
    assert "target_routing" in doc_result.stdout
