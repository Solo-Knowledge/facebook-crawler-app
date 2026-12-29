"""Integration tests for CLI failure modes, exit codes, and secret redaction."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine
from typer.testing import CliRunner

from fbcli.adapters.database.server.models import ServerBase
from fbcli.cli.app import create_app

runner = CliRunner()


def test_cli_comments_zero_cap_exit_code_2(tmp_path: Path, monkeypatch) -> None:
    """crawl comments with 0 comment cap is rejected with exit code 2."""
    monkeypatch.chdir(tmp_path)
    app = create_app()

    result = runner.invoke(app, ["crawl", "comments", "--max-comments-per-post", "0"])
    assert result.exit_code == 2


def test_doctor_invalid_manifest_refused(tmp_path: Path, monkeypatch) -> None:
    """doctor --self-test with missing manifest path is refused."""
    monkeypatch.chdir(tmp_path)
    app = create_app()

    manifest_path = tmp_path / "nonexistent_manifest.json"
    result = runner.invoke(
        app, ["doctor", "--self-test", "--test-manifest", str(manifest_path), "--json"]
    )
    assert result.exit_code in (1, 2)
    assert "INVALID_MANIFEST" in result.stdout or "does not exist" in result.stdout


def test_doctor_non_loopback_manifest_refused(tmp_path: Path, monkeypatch) -> None:
    """doctor --self-test with non-loopback production URL in manifest is refused."""
    monkeypatch.chdir(tmp_path)
    app = create_app()

    manifest_path = tmp_path / "prod_manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "endpoints": {
                    "postgres": "postgresql://user:pass@production-db.internal:5432/live",
                }
            }
        )
    )

    result = runner.invoke(
        app, ["doctor", "--self-test", "--test-manifest", str(manifest_path), "--json"]
    )
    assert result.exit_code in (1, 2)
    assert "INVALID_MANIFEST" in result.stdout or "rejected" in result.stdout


def test_file_show_nonexistent_version_fails(tmp_path: Path, monkeypatch) -> None:
    """file show with nonexistent version ID fails with exit code 1."""
    monkeypatch.chdir(tmp_path)
    app = create_app()

    db_path = tmp_path / "server.sqlite"
    engine = create_engine(f"sqlite:///{db_path}")
    ServerBase.metadata.create_all(engine)
    engine.dispose()

    env_file = tmp_path / ".env"
    env_file.write_text(
        f"FBCLI_DATABASE_URL=sqlite:///{db_path}\nFBCLI_MINIO_ENDPOINT=127.0.0.1:9000\n"
    )

    result = runner.invoke(
        app, ["--env-file", str(env_file), "file", "show", str(uuid4()), "--json"]
    )
    assert result.exit_code == 1
    assert "VERSION_NOT_FOUND" in result.stdout


def test_file_url_nonexistent_file_fails(tmp_path: Path, monkeypatch) -> None:
    """file url with nonexistent file ID fails with exit code 1."""
    monkeypatch.chdir(tmp_path)
    app = create_app()

    db_path = tmp_path / "server.sqlite"
    engine = create_engine(f"sqlite:///{db_path}")
    ServerBase.metadata.create_all(engine)
    engine.dispose()

    env_file = tmp_path / ".env"
    env_file.write_text(
        f"FBCLI_DATABASE_URL=sqlite:///{db_path}\nFBCLI_MINIO_ENDPOINT=127.0.0.1:9000\n"
    )

    result = runner.invoke(
        app, ["--env-file", str(env_file), "file", "url", str(uuid4()), "--json"]
    )
    assert result.exit_code == 1
    assert "FILE_NOT_FOUND" in result.stdout


def test_missing_database_url_reports_config_error(tmp_path: Path, monkeypatch) -> None:
    """crawl discover without configured database URL reports CONFIG_ERROR."""
    monkeypatch.chdir(tmp_path)
    app = create_app()

    env_file = tmp_path / ".env"
    env_file.write_text("# empty env\n")

    result = runner.invoke(app, ["--env-file", str(env_file), "crawl", "discover", "--json"])
    assert result.exit_code == 3
    assert "CONFIG_ERROR" in result.stdout


def test_database_password_redacted_on_error(tmp_path: Path, monkeypatch) -> None:
    """Database password is redacted from output when connection error occurs."""
    monkeypatch.chdir(tmp_path)
    app = create_app()

    secret_pass = "SuperSecretDbPassword123"
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"FBCLI_DATABASE_URL=postgresql+psycopg://user:{secret_pass}@127.0.0.1:54329/nonexistent\n"
    )

    result = runner.invoke(app, ["--env-file", str(env_file), "db", "status", "--server"])
    assert secret_pass not in result.stdout
