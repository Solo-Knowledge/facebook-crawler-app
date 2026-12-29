"""Tests for CLI entrypoint, options, and output guarantees."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from fbcli.cli.app import create_app, main

runner = CliRunner()


def test_cli_help_does_not_create_state_dir(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    app = create_app()
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert not (tmp_path / ".local").exists()


def test_cli_version_does_not_create_state_dir(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    app = create_app()
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert not (tmp_path / ".local").exists()
    assert "0.1.0" in result.stdout or "fbcli" in result.stdout


def test_cli_invalid_command_exits_code_2() -> None:
    app = create_app()
    result = runner.invoke(app, ["nonexistent-command-xyz"])
    assert result.exit_code == 2


def test_doctor_json_output_is_parseable(tmp_path: Path) -> None:
    app = create_app()
    env_file = tmp_path / ".env"
    env_file.write_text("FBCLI_DATABASE_URL=postgresql+psycopg://user:pass123@localhost/db\n")
    result = runner.invoke(app, ["--env-file", str(env_file), "doctor", "--json"])
    assert result.exit_code in (0, 1)
    data = json.loads(result.stdout)
    assert "checks" in data
    assert "pass123" not in result.stdout  # redacted


def test_main_function_returns_exit_code() -> None:
    code = main(["--help"])
    assert code == 0


def test_cli_file_status_and_prune_commands(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    app = create_app()

    # file status JSON
    result = runner.invoke(app, ["file", "status", "--json"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert "total" in data
    assert "staging_path" in data

    # file prune JSON
    result_prune = runner.invoke(app, ["file", "prune", "--json"])
    assert result_prune.exit_code == 0
    prune_data = json.loads(result_prune.stdout)
    assert "cleaned_files" in prune_data


def test_doctor_browser_check_and_install_option(tmp_path: Path) -> None:
    from unittest.mock import patch

    app = create_app()
    env_file = tmp_path / ".env"
    env_file.write_text("")

    # 1. Without browser, verify MISSING reported in checks
    with patch("fbcli.adapters.browser.system_browsers.find_system_browser", return_value=None):
        result = runner.invoke(app, ["--env-file", str(env_file), "doctor", "--json"])
        assert result.exit_code in (0, 1)
        data = json.loads(result.stdout)
        browser_check = next(c for c in data["checks"] if c["name"] == "browser")
        assert browser_check["status"] == "MISSING"

    # 2. With install_browser flag and successful install
    with (
        patch(
            "fbcli.adapters.browser.system_browsers.find_system_browser",
            side_effect=[None, "/path/to/installed/chrome"],
        ),
        patch("fbcli.adapters.browser.system_browsers.install_local_chromium", return_value=True),
    ):
        result = runner.invoke(
            app, ["--env-file", str(env_file), "doctor", "--install-browser", "--json"]
        )
        assert result.exit_code in (0, 1)
        data = json.loads(result.stdout)
        browser_check = next(c for c in data["checks"] if c["name"] == "browser")
        assert browser_check["status"] == "PASS"
        assert browser_check["detail"] == "/path/to/installed/chrome"
