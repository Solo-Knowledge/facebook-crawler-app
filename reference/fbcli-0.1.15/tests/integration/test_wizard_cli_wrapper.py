"""Integration tests for wizard CLI wrapper dispatcher."""

from __future__ import annotations

from pathlib import Path

from fbcli.cli.context import AppContext
from fbcli.cli.shell.wizard import _run_cli_json
from fbcli.config.resolver import load_settings


def test_run_cli_json_profile_list(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    env_file = tmp_path / ".env"
    env_file.write_text("FBCLI_DATABASE_URL=sqlite:///:memory:\n")

    settings, paths = load_settings(
        env_file=env_file,
        environ={},
        executable=Path("/usr/bin/python3"),
        source_root=tmp_path,
        overrides={},
    )
    app_ctx = AppContext(
        settings=settings,
        paths=paths,
        json_mode=True,
        env_file=env_file,
    )

    exit_code, data = _run_cli_json(app_ctx, ["profile", "list"])
    assert exit_code == 0
    assert isinstance(data, list)
