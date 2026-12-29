"""Unit tests for doctor diagnostics and fix command."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from fbcli.cli.app import app
from fbcli.cli.commands import doctor


def test_doctor_diagnostics_structure(tmp_path: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["--env-file", str(tmp_path / ".env"), "doctor", "--json"])
    assert result.exit_code in (0, 1, 3)


def test_doctor_diagnostics_checks_presence(tmp_path: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["--env-file", str(tmp_path / ".env"), "doctor", "--json"])
    data = json.loads(result.output)
    assert "checks" in data
    check_names = {c["name"] for c in data["checks"]}
    assert "local_db_status" in check_names
    assert "server_db_connection" in check_names
    assert "server_db_schema" in check_names
    assert "worker_registration" in check_names
    assert "minio_connection" in check_names
    assert "minio_bucket" in check_names


def test_doctor_fix_command(tmp_path: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(
        app, ["--env-file", str(tmp_path / ".env"), "doctor", "fix", "--yes", "--json"]
    )
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert "status" in data or "checks" in data


def test_doctor_fix_already_normalized(tmp_path: Path) -> None:
    runner = CliRunner()
    # First run to apply initial local fixes
    runner.invoke(app, ["--env-file", str(tmp_path / ".env"), "doctor", "fix", "--yes", "--json"])
    # Second run should report already normalized
    result = runner.invoke(
        app, ["--env-file", str(tmp_path / ".env"), "doctor", "fix", "--yes", "--json"]
    )
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert data["status"] == "ok"
    assert data["fixed"] == []
    assert "chuẩn hóa" in data["message"]


def test_doctor_fix_prompt_required_json(tmp_path: Path) -> None:
    runner = CliRunner()

    # Mock checks so that local_db_status is FAIL
    def mock_checks(
        app_ctx: object, install_browser: bool, is_json: bool
    ) -> list[dict[str, object]]:
        return [
            {"name": "local_db_status", "status": "FAIL", "detail": "missing tables"},
        ]

    from _pytest.monkeypatch import MonkeyPatch

    mp = MonkeyPatch()
    mp.setattr(doctor, "_run_doctor_checks", mock_checks)
    try:
        result = runner.invoke(
            app, ["--env-file", str(tmp_path / ".env"), "doctor", "fix", "--json"]
        )
        assert result.exit_code == 1
        data = json.loads(result.output)
        assert data["status"] == "prompt_required"
        assert "migrate_local" in data["actions_pending"]
    finally:
        mp.undo()


def test_doctor_fix_interactive_confirm_decline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = CliRunner()

    def mock_checks(
        app_ctx: object, install_browser: bool, is_json: bool
    ) -> list[dict[str, object]]:
        return [
            {"name": "local_db_status", "status": "FAIL", "detail": "missing tables"},
        ]

    monkeypatch.setattr(doctor, "_run_doctor_checks", mock_checks)
    result = runner.invoke(
        app, ["--env-file", str(tmp_path / ".env"), "doctor", "fix"], input="n\n"
    )
    assert result.exit_code == 0
    assert "Đã hủy" in result.output


def test_doctor_fix_interactive_confirm_accept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = CliRunner()
    migrated = False

    def mock_checks(
        app_ctx: object, install_browser: bool, is_json: bool
    ) -> list[dict[str, object]]:
        if not migrated:
            return [{"name": "local_db_status", "status": "FAIL", "detail": "missing tables"}]
        return [{"name": "local_db_status", "status": "PASS", "detail": "ok"}]

    def mock_migrate_local(paths: object) -> str:
        nonlocal migrated
        migrated = True
        return "head"

    from fbcli.adapters.database import migration

    monkeypatch.setattr(doctor, "_run_doctor_checks", mock_checks)
    monkeypatch.setattr(migration, "migrate_local", mock_migrate_local)

    result = runner.invoke(
        app, ["--env-file", str(tmp_path / ".env"), "doctor", "fix"], input="y\n"
    )
    assert result.exit_code == 0
    assert migrated is True
    assert "Tất cả các mục đã được sửa chữa" in result.output


def test_doctor_fix_minio_bucket(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    runner = CliRunner()
    env_file = tmp_path / ".env"
    env_file.write_text(
        "FBCLI_MINIO_ENDPOINT=localhost:9000\nFBCLI_MINIO_BUCKET=test-doctor-bucket\n"
    )

    created_buckets: list[str] = []

    class MockMinio:
        def __init__(self, **kwargs: object) -> None:
            pass

        def list_buckets(self) -> list[object]:
            return []

        def bucket_exists(self, bucket_name: str) -> bool:
            return bucket_name in created_buckets

        def make_bucket(self, bucket_name: str) -> None:
            created_buckets.append(bucket_name)

        def put_object(self, *args: object, **kwargs: object) -> None:
            pass

        def remove_object(self, *args: object, **kwargs: object) -> None:
            pass

    import minio

    monkeypatch.setattr(minio, "Minio", MockMinio)

    def mock_checks(
        app_ctx: object, install_browser: bool, is_json: bool
    ) -> list[dict[str, object]]:
        bucket_exists = "test-doctor-bucket" in created_buckets
        return [
            {"name": "local_db_status", "status": "PASS", "detail": "ok"},
            {"name": "minio_connection", "status": "PASS", "detail": "connected"},
            {
                "name": "minio_bucket",
                "status": "PASS" if bucket_exists else "MISSING",
                "detail": "ok" if bucket_exists else "bucket 'test-doctor-bucket' does not exist",
            },
        ]

    monkeypatch.setattr(doctor, "_run_doctor_checks", mock_checks)

    result = runner.invoke(app, ["--env-file", str(env_file), "doctor", "fix", "--yes", "--json"])
    assert result.exit_code == 0
    assert "test-doctor-bucket" in created_buckets
    data = json.loads(result.output)
    assert "create_minio_bucket" in data["fixed"]


def test_doctor_fix_server_migration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    runner = CliRunner()
    env_file = tmp_path / ".env"
    env_file.write_text("FBCLI_DATABASE_URL=sqlite:///:memory:\n")

    server_migrated = False

    def mock_migrate_server(db_url: str) -> str:
        nonlocal server_migrated
        server_migrated = True
        return "head_mock"

    from fbcli.adapters.database import migration

    monkeypatch.setattr(migration, "migrate_server", mock_migrate_server)

    def mock_run_checks(
        app_ctx: object, install_browser: bool, is_json: bool
    ) -> list[dict[str, object]]:
        if not server_migrated:
            return [
                {"name": "local_db_status", "status": "PASS", "detail": "ok"},
                {"name": "server_db_connection", "status": "PASS", "detail": "connected"},
                {"name": "server_db_schema", "status": "FAIL", "detail": "missing tables"},
                {"name": "minio_connection", "status": "OPTIONAL", "detail": "not configured"},
                {"name": "minio_bucket", "status": "OPTIONAL", "detail": "not configured"},
                {"name": "browser", "status": "PASS", "detail": "ok"},
            ]
        return [
            {"name": "local_db_status", "status": "PASS", "detail": "ok"},
            {"name": "server_db_connection", "status": "PASS", "detail": "connected"},
            {"name": "server_db_schema", "status": "PASS", "detail": "14/14 tables"},
            {"name": "minio_connection", "status": "OPTIONAL", "detail": "not configured"},
            {"name": "minio_bucket", "status": "OPTIONAL", "detail": "not configured"},
            {"name": "browser", "status": "PASS", "detail": "ok"},
        ]

    monkeypatch.setattr(doctor, "_run_doctor_checks", mock_run_checks)

    result = runner.invoke(app, ["--env-file", str(env_file), "doctor", "fix", "--yes", "--json"])
    assert result.exit_code == 0
    assert server_migrated is True
    data = json.loads(result.output)
    assert "migrate_server" in data["fixed"]
