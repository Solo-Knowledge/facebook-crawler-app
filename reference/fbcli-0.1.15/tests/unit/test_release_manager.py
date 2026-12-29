"""Unit tests for release management utility."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.release_manager import (
    bump_version,
    get_current_version,
    update_version_files,
)


def test_bump_version_patch() -> None:
    assert bump_version("0.1.0", "patch", None) == "0.1.1"
    assert bump_version("1.2.3", "patch", None) == "1.2.4"


def test_bump_version_minor() -> None:
    assert bump_version("0.1.0", "minor", None) == "0.2.0"
    assert bump_version("1.2.3", "minor", None) == "1.3.0"


def test_bump_version_major() -> None:
    assert bump_version("0.1.0", "major", None) == "1.0.0"
    assert bump_version("1.2.3", "major", None) == "2.0.0"


def test_bump_version_custom() -> None:
    assert bump_version("0.1.0", "patch", "v0.5.0") == "0.5.0"
    assert bump_version("0.1.0", "patch", "2.0.0-rc.1") == "2.0.0-rc.1"


def test_bump_version_invalid_format() -> None:
    with pytest.raises(ValueError, match="Invalid custom version format"):
        bump_version("0.1.0", "patch", "not-a-version")

    with pytest.raises(ValueError, match="Expected semantic version"):
        bump_version("0.1", "patch", None)


def test_update_and_read_version_files(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[project]\nname = "fbcli"\nversion = "0.1.0"\n', encoding="utf-8")

    src_dir = tmp_path / "src" / "fbcli"
    src_dir.mkdir(parents=True)
    init_file = src_dir / "__init__.py"
    init_file.write_text('__version__ = "0.1.0"\n', encoding="utf-8")

    assert get_current_version(root=tmp_path) == "0.1.0"

    update_version_files("0.2.0", root=tmp_path)

    assert get_current_version(root=tmp_path) == "0.2.0"
    assert '__version__ = "0.2.0"' in init_file.read_text(encoding="utf-8")
