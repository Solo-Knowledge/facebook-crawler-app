"""Tests for local SQLite migrations, backup and concurrency."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from fbcli.adapters.database.engines import open_local
from fbcli.adapters.database.migration import backup_sqlite, local_status, migrate_local
from fbcli.config.paths import Paths, resolve_paths
from fbcli.domain.errors import CommandError


def test_migrate_local_creates_tables_and_version(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.touch()
    paths = resolve_paths(env_file=env_file, executable=Path("/bin/fbcli"), source_root=None)

    head = migrate_local(paths)
    assert head.startswith("l")

    status = local_status(paths)
    assert status.initialized is True
    assert status.compatible is True
    assert status.current == head


def test_populated_migration_keeps_metadata_and_snapshots(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.touch()
    paths = resolve_paths(env_file=env_file, executable=Path("/bin/fbcli"), source_root=None)

    migrate_local(paths)
    factory = open_local(paths)
    session = factory()
    try:
        row = session.execute(text("SELECT installation_id FROM local_metadata")).fetchone()
        assert row is not None
        inst_id = row[0]
        assert inst_id is not None
    finally:
        session.close()

    # Re-running migration preserves installation_id
    migrate_local(paths)
    session = factory()
    try:
        row2 = session.execute(text("SELECT installation_id FROM local_metadata")).fetchone()
        assert row2 is not None
        assert row2[0] == inst_id
    finally:
        session.close()


def test_schema_newer_than_code_is_rejected(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.touch()
    paths = resolve_paths(env_file=env_file, executable=Path("/bin/fbcli"), source_root=None)

    migrate_local(paths)
    factory = open_local(paths)
    session = factory()
    try:
        # Manually write future revision
        session.execute(text("UPDATE alembic_version SET version_num = 'l999_future'"))
        session.commit()
    finally:
        session.close()

    status = local_status(paths)
    assert status.compatible is False
    assert status.current == "l999_future"

    with pytest.raises(CommandError) as exc_info:
        migrate_local(paths)
    assert (
        "newer" in exc_info.value.message.lower() or "compatible" in exc_info.value.message.lower()
    )


def test_tc_mig_02_local_isolated_n_plus_one_upgrade_keeps_data(tmp_path: Path) -> None:
    """TC-MIG-02: Isolated N->N+1 upgrade preserves existing records and adds new columns."""
    fixture_dir = (
        Path(__file__).resolve().parents[1] / "fixtures" / "migrations" / "local_isolated"
    )
    db_path = tmp_path / "isolated.sqlite"
    cfg = Config()
    cfg.set_main_option("script_location", str(fixture_dir))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")

    # Upgrade to N (l001)
    command.upgrade(cfg, "l001")
    engine = create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        conn.execute(text("INSERT INTO items (id, name) VALUES (1, 'Preserved Item')"))
        conn.commit()

    # Upgrade to N+1 (l002)
    command.upgrade(cfg, "l002")

    # Assert old data preserved and new column exists
    with engine.connect() as conn:
        row = conn.execute(text("SELECT id, name, description FROM items WHERE id = 1")).fetchone()
        assert row is not None
        assert row[0] == 1
        assert row[1] == "Preserved Item"
        assert row[2] is None
    engine.dispose()


def test_tc_mig_03_local_downgrade_disposable_revision(tmp_path: Path) -> None:
    """TC-MIG-03: Downgrade one supported disposable revision returns schema cleanly."""
    fixture_dir = (
        Path(__file__).resolve().parents[1] / "fixtures" / "migrations" / "local_isolated"
    )
    db_path = tmp_path / "downgrade.sqlite"
    cfg = Config()
    cfg.set_main_option("script_location", str(fixture_dir))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")

    # Upgrade to head (l002)
    command.upgrade(cfg, "head")
    engine = create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        insp = inspect(conn)
        cols_before = {col["name"] for col in insp.get_columns("items")}
        assert "description" in cols_before

    # Downgrade -1 (back to l001)
    command.downgrade(cfg, "-1")

    with engine.connect() as conn:
        insp = inspect(conn)
        cols_after = {col["name"] for col in insp.get_columns("items")}
        assert "description" not in cols_after
        res = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()
        assert res is not None
        assert res[0] == "l001"

    # Downgrade to base drops table
    command.downgrade(cfg, "base")
    with engine.connect() as conn:
        insp = inspect(conn)
        assert "items" not in insp.get_table_names()
    engine.dispose()


def test_tc_mig_04_local_broken_migration_does_not_advance_and_keeps_backup(
    tmp_path: Path,
) -> None:
    """TC-MIG-04: Failed migration halts without advancing revision and verifies backup restore."""
    fixture_dir = Path(__file__).resolve().parents[1] / "fixtures" / "migrations" / "local_broken"
    db_path = tmp_path / "broken.sqlite"
    cfg = Config()
    cfg.set_main_option("script_location", str(fixture_dir))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")

    # Upgrade to valid baseline l001
    command.upgrade(cfg, "l001")
    engine = create_engine(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        conn.execute(text("INSERT INTO items (id, name) VALUES (42, 'Safe Item')"))
        conn.commit()

    from dataclasses import replace

    base_paths = Paths.create(tmp_path)
    paths = replace(base_paths, state_db=db_path)
    backup_file = backup_sqlite(paths)
    assert backup_file is not None
    assert backup_file.exists()

    # Attempt broken migration l002_broken
    with pytest.raises((SQLAlchemyError, DBAPIError)):
        command.upgrade(cfg, "head")

    # Revision must NEVER have advanced to l002_broken
    with engine.connect() as conn:
        res = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()
        assert res is not None
        assert res[0] == "l001"

    # Verify backup retains intact state
    backup_engine = create_engine(f"sqlite:///{backup_file}")
    with backup_engine.connect() as conn:
        row = conn.execute(text("SELECT id, name FROM items WHERE id = 42")).fetchone()
        assert row is not None
        assert row[0] == 42
        assert row[1] == "Safe Item"
    backup_engine.dispose()
    engine.dispose()
