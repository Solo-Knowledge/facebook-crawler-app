"""Tests for database status command and init idempotency."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from fbcli.adapters.database.migration import local_status
from fbcli.cli.app import create_app
from fbcli.config.paths import resolve_paths

runner = CliRunner()


def test_local_status_does_not_create_file(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.touch()
    paths = resolve_paths(env_file=env_file, executable=Path("/bin/fbcli"), source_root=None)

    status = local_status(paths)
    assert status.initialized is False
    assert status.current is None
    assert not paths.state_db.exists()


def test_cli_db_status_on_uninitialized_exits_cleanly(tmp_path: Path) -> None:
    app = create_app()
    env_file = tmp_path / ".env"
    env_file.touch()

    result = runner.invoke(app, ["--env-file", str(env_file), "db", "status", "--local"])
    assert result.exit_code == 0
    assert "not initialized" in result.stdout.lower() or "false" in result.stdout.lower()

    paths = resolve_paths(env_file=env_file, executable=Path("/bin/fbcli"), source_root=None)
    assert not paths.state_db.exists()


def test_cli_init_is_idempotent(tmp_path: Path) -> None:
    app = create_app()
    env_file = tmp_path / ".env"
    env_file.touch()

    # First init
    res1 = runner.invoke(app, ["--env-file", str(env_file), "init"])
    assert res1.exit_code == 0

    paths = resolve_paths(env_file=env_file, executable=Path("/bin/fbcli"), source_root=None)
    assert paths.state_db.exists()

    # Second init preserves state
    res2 = runner.invoke(app, ["--env-file", str(env_file), "init"])
    assert res2.exit_code == 0

    status = local_status(paths)
    assert status.initialized is True
    assert status.compatible is True


def test_tc_mig_05_status_emits_zero_sql_writes(tmp_path: Path) -> None:
    """TC-MIG-05: Status command is strictly read-only and emits zero writes on SQLite."""
    import hashlib

    app = create_app()
    env_file = tmp_path / ".env"
    env_file.touch()

    # Initialize database
    res = runner.invoke(app, ["--env-file", str(env_file), "init"])
    assert res.exit_code == 0

    paths = resolve_paths(env_file=env_file, executable=Path("/bin/fbcli"), source_root=None)
    assert paths.state_db.exists()

    hash_before = hashlib.sha256(paths.state_db.read_bytes()).hexdigest()

    # Call local_status API
    status = local_status(paths)
    assert status.initialized is True
    assert status.compatible is True

    # Call CLI db status
    cli_res = runner.invoke(app, ["--env-file", str(env_file), "db", "status", "--local"])
    assert cli_res.exit_code == 0

    hash_after = hashlib.sha256(paths.state_db.read_bytes()).hexdigest()
    assert hash_before == hash_after
