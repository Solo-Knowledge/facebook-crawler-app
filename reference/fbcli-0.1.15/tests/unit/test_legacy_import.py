"""Tests for legacy SQLite database migration to server stateless schema."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from typer.testing import CliRunner

from fbcli.adapters.database.server.models import (
    CrawlTarget,
    Group,
    GroupAccessGrantModel,
    ProfileAccountModel,
    ServerBase,
)
from fbcli.application.migration_import import import_legacy_sqlite
from fbcli.cli.app import create_app

runner = CliRunner()


@pytest.fixture
def server_session_factory() -> Generator[sessionmaker[Session], None, None]:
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


def test_import_legacy_sqlite(
    tmp_path: Path,
    server_session_factory: sessionmaker[Session],
) -> None:
    local_dir = tmp_path / ".local"
    local_dir.mkdir(parents=True)
    legacy_db_path = local_dir / "state.sqlite"

    conn = sqlite3.connect(str(legacy_db_path))
    conn.execute(
        "CREATE TABLE profiles (id TEXT PRIMARY KEY, name TEXT, facebook_account_id TEXT)"
    )
    conn.execute(
        "CREATE TABLE discovered_groups (id TEXT PRIMARY KEY, external_group_id TEXT, name TEXT, canonical_url TEXT)"
    )
    conn.execute(
        "CREATE TABLE target_profiles (database_id TEXT, external_group_id TEXT, profile_id TEXT, enabled BOOLEAN, priority INTEGER, access_status TEXT)"
    )

    conn.execute("INSERT INTO profiles VALUES ('p-1', 'Test Profile', '100000000000009')")
    conn.execute(
        "INSERT INTO discovered_groups VALUES ('g-1', '123456789', 'Test Group', 'https://fb.com/groups/123456789')"
    )
    conn.execute(
        "INSERT INTO target_profiles VALUES ('db-1', '123456789', 'p-1', 1, 100, 'MEMBER')"
    )
    conn.commit()
    conn.close()

    assert legacy_db_path.exists()

    result = import_legacy_sqlite(local_dir, server_session_factory)
    assert result.migrated is True
    assert result.profiles_imported == 1
    assert result.groups_imported == 1
    assert result.targets_imported == 1
    assert result.grants_imported == 1

    assert not legacy_db_path.exists()
    migrated_path = local_dir / "state.sqlite.migrated"
    assert migrated_path.exists()

    session = server_session_factory()
    try:
        account = session.scalars(
            select(ProfileAccountModel).where(
                ProfileAccountModel.facebook_account_id == "100000000000009"
            )
        ).first()
        assert account is not None
        assert account.display_name == "Test Profile"

        group = session.scalars(
            select(Group).where(Group.external_group_id == "123456789")
        ).first()
        assert group is not None
        assert group.name == "Test Group"

        target = session.scalars(
            select(CrawlTarget).where(CrawlTarget.group_id == group.id)
        ).first()
        assert target is not None
        assert target.enabled is True
        assert target.priority == 100

        grant = session.scalars(
            select(GroupAccessGrantModel).where(
                GroupAccessGrantModel.account_id == account.id,
                GroupAccessGrantModel.group_id == group.id,
            )
        ).first()
        assert grant is not None
        assert grant.access_status == "MEMBER"
    finally:
        session.close()


def test_import_legacy_sqlite_no_file(
    tmp_path: Path,
    server_session_factory: sessionmaker[Session],
) -> None:
    result = import_legacy_sqlite(tmp_path, server_session_factory)
    assert result.migrated is False
    assert result.profiles_imported == 0


def test_import_legacy_sqlite_recovers_account_from_profile_json(
    tmp_path: Path,
    server_session_factory: sessionmaker[Session],
) -> None:
    local_dir = tmp_path / ".local"
    local_dir.mkdir(parents=True)
    legacy_db_path = local_dir / "state.sqlite"

    conn = sqlite3.connect(str(legacy_db_path))
    conn.execute(
        "CREATE TABLE profiles (id TEXT PRIMARY KEY, name TEXT, facebook_account_id TEXT)"
    )
    conn.execute(
        "CREATE TABLE discovered_groups (id TEXT PRIMARY KEY, external_group_id TEXT, name TEXT, canonical_url TEXT)"
    )
    conn.execute(
        "CREATE TABLE target_profiles (database_id TEXT, external_group_id TEXT, profile_id TEXT, enabled BOOLEAN, priority INTEGER, access_status TEXT)"
    )
    # facebook_account_id is NULL in sqlite row
    conn.execute("INSERT INTO profiles VALUES ('prof-uuid-1', 'Recovered Profile', NULL)")
    conn.execute(
        "INSERT INTO discovered_groups VALUES ('g-2', '987654321', 'Group 2', 'https://fb.com/groups/987654321')"
    )
    conn.execute(
        "INSERT INTO target_profiles VALUES ('db-1', '987654321', 'prof-uuid-1', 1, 50, 'ADMIN')"
    )
    conn.commit()
    conn.close()

    # Create local profile folder with profile.json containing facebook_account_id
    prof_dir = local_dir / "profiles" / "prof-uuid-1"
    prof_dir.mkdir(parents=True)
    (prof_dir / "profile.json").write_text(
        json.dumps(
            {
                "profile_id": "prof-uuid-1",
                "name": "Recovered Profile",
                "facebook_account_id": "200030004000",
            }
        ),
        encoding="utf-8",
    )

    result = import_legacy_sqlite(local_dir, server_session_factory)
    assert result.migrated is True
    assert result.profiles_imported == 1

    session = server_session_factory()
    try:
        account = session.scalars(
            select(ProfileAccountModel).where(
                ProfileAccountModel.facebook_account_id == "200030004000"
            )
        ).first()
        assert account is not None
        assert account.display_name == "Recovered Profile"

        group = session.scalars(
            select(Group).where(Group.external_group_id == "987654321")
        ).first()
        assert group is not None

        grant = session.scalars(
            select(GroupAccessGrantModel).where(
                GroupAccessGrantModel.account_id == account.id,
                GroupAccessGrantModel.group_id == group.id,
            )
        ).first()
        assert grant is not None
        assert grant.access_status == "ADMIN"
    finally:
        session.close()


def test_import_legacy_sqlite_collapses_duplicate_targets(
    tmp_path: Path,
    server_session_factory: sessionmaker[Session],
) -> None:
    local_dir = tmp_path / ".local"
    local_dir.mkdir(parents=True)
    legacy_db_path = local_dir / "state.sqlite"

    conn = sqlite3.connect(str(legacy_db_path))
    conn.execute(
        "CREATE TABLE profiles (id TEXT PRIMARY KEY, name TEXT, facebook_account_id TEXT)"
    )
    conn.execute(
        "CREATE TABLE discovered_groups (id TEXT PRIMARY KEY, external_group_id TEXT, name TEXT, canonical_url TEXT)"
    )
    conn.execute(
        "CREATE TABLE target_profiles (database_id TEXT, external_group_id TEXT, profile_id TEXT, enabled BOOLEAN, priority INTEGER, access_status TEXT)"
    )
    conn.execute("INSERT INTO profiles VALUES ('p-1', 'Profile 1', '1001')")
    conn.execute("INSERT INTO profiles VALUES ('p-2', 'Profile 2', '1002')")
    conn.execute(
        "INSERT INTO discovered_groups VALUES ('g-1', 'shared-group', 'Shared Group', 'https://fb.com/groups/shared-group')"
    )
    # Two target_profiles rows for the same external group
    conn.execute(
        "INSERT INTO target_profiles VALUES ('db-1', 'shared-group', 'p-1', 1, 100, 'MEMBER')"
    )
    conn.execute(
        "INSERT INTO target_profiles VALUES ('db-1', 'shared-group', 'p-2', 1, 100, 'ADMIN')"
    )
    conn.commit()
    conn.close()

    result = import_legacy_sqlite(local_dir, server_session_factory)
    assert result.migrated is True
    assert result.profiles_imported == 2
    assert result.groups_imported == 1
    assert result.targets_imported == 1
    assert result.grants_imported == 2

    session = server_session_factory()
    try:
        group = session.scalars(
            select(Group).where(Group.external_group_id == "shared-group")
        ).first()
        assert group is not None

        # Verify exactly one CrawlTarget exists
        targets = list(
            session.scalars(select(CrawlTarget).where(CrawlTarget.group_id == group.id)).all()
        )
        assert len(targets) == 1

        # Verify two distinct grants exist
        grants = list(
            session.scalars(
                select(GroupAccessGrantModel).where(GroupAccessGrantModel.group_id == group.id)
            ).all()
        )
        assert len(grants) == 2
    finally:
        session.close()


def test_cli_import_legacy_local_missing_db_url(tmp_path: Path) -> None:
    app = create_app()
    env_file = tmp_path / ".env"
    env_file.touch()

    result = runner.invoke(app, ["--env-file", str(env_file), "db", "import-legacy-local"])
    assert result.exit_code == 1
    assert "MISSING_DATABASE_CONFIG" in result.stdout or "not configured" in result.stdout.lower()


def test_cli_import_legacy_local_skipped_when_no_state_db(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = create_app()
    server_db = tmp_path / "server.sqlite"
    # Create tables on server db
    engine = create_engine(f"sqlite:///{server_db}")
    ServerBase.metadata.create_all(engine)
    engine.dispose()

    env_file = tmp_path / ".env"
    env_file.write_text(f"FBCLI_DATABASE_URL=sqlite:///{server_db}\n", encoding="utf-8")

    result = runner.invoke(
        app,
        ["--env-file", str(env_file), "db", "import-legacy-local", "--json"],
    )
    assert result.exit_code == 0
    data: dict[str, Any] = json.loads(result.stdout)
    assert data["status"] == "SKIPPED"


def test_cli_import_legacy_local_success(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = create_app()
    server_db = tmp_path / "server.sqlite"
    engine = create_engine(f"sqlite:///{server_db}")
    ServerBase.metadata.create_all(engine)
    engine.dispose()

    env_file = tmp_path / ".env"
    env_file.write_text(f"FBCLI_DATABASE_URL=sqlite:///{server_db}\n", encoding="utf-8")

    # Resolve paths uses .local next to env_file
    local_dir = tmp_path / ".local"
    local_dir.mkdir(parents=True, exist_ok=True)
    legacy_db_path = local_dir / "state.sqlite"

    conn = sqlite3.connect(str(legacy_db_path))
    conn.execute(
        "CREATE TABLE profiles (id TEXT PRIMARY KEY, name TEXT, facebook_account_id TEXT)"
    )
    conn.execute(
        "CREATE TABLE discovered_groups (id TEXT PRIMARY KEY, external_group_id TEXT, name TEXT, canonical_url TEXT)"
    )
    conn.execute(
        "CREATE TABLE target_profiles (database_id TEXT, external_group_id TEXT, profile_id TEXT, enabled BOOLEAN, priority INTEGER, access_status TEXT)"
    )
    conn.execute("INSERT INTO profiles VALUES ('p-1', 'CLI Profile', '999888777')")
    conn.execute(
        "INSERT INTO discovered_groups VALUES ('g-1', 'cli-group', 'CLI Group', 'https://fb.com/groups/cli-group')"
    )
    conn.execute(
        "INSERT INTO target_profiles VALUES ('db-1', 'cli-group', 'p-1', 1, 100, 'MEMBER')"
    )
    conn.commit()
    conn.close()

    result = runner.invoke(
        app,
        ["--env-file", str(env_file), "db", "import-legacy-local", "--json"],
    )
    assert result.exit_code == 0
    data: dict[str, Any] = json.loads(result.stdout)
    assert data["status"] == "MIGRATED"
    assert data["profiles_imported"] == 1
    assert data["groups_imported"] == 1
    assert data["targets_imported"] == 1
    assert data["grants_imported"] == 1
    assert not legacy_db_path.exists()
    assert (local_dir / "state.sqlite.migrated").exists()
