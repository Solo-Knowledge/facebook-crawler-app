"""Tests for Paths resolution and special characters."""

from __future__ import annotations

from pathlib import Path

from fbcli.config.paths import resolve_paths


def test_paths_relative_to_env_file(tmp_path: Path) -> None:
    env_dir = tmp_path / "env folder with spaces"
    env_dir.mkdir()
    env_file = env_dir / ".env"
    env_file.write_text("")

    paths = resolve_paths(
        env_file=env_file,
        executable=Path("/opt/app/fbcli"),
        source_root=None,
    )

    assert paths.base == env_dir / ".local"
    assert paths.state_db == env_dir / ".local" / "state.sqlite"
    assert paths.profiles == env_dir / ".local" / "profiles"
    assert paths.staging == env_dir / ".local" / "staging"
    assert paths.logs == env_dir / ".local" / "logs"
    assert paths.artifacts == env_dir / ".local" / "artifacts"


def test_paths_unicode_and_spaces(tmp_path: Path) -> None:
    unicode_dir = tmp_path / "Thư mục kiểm thử có dấu"
    unicode_dir.mkdir()
    env_file = unicode_dir / ".env"
    env_file.touch()

    paths = resolve_paths(
        env_file=env_file,
        executable=Path("/opt/app/fbcli"),
        source_root=None,
    )

    assert paths.base.exists() is False  # resolving does NOT create directory
    assert "Thư mục kiểm thử có dấu" in str(paths.base)
