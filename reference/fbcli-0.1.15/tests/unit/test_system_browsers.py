"""Unit tests for system browser discovery."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from fbcli.adapters.browser.system_browsers import find_system_browser


def test_env_fbcli_browser_path_found(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake_exe = tmp_path / "browser.exe"
    fake_exe.touch()
    monkeypatch.setenv("FBCLI_BROWSER_PATH", str(fake_exe))
    monkeypatch.delenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", raising=False)

    assert find_system_browser() == str(fake_exe)


def test_env_playwright_executable_path_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_exe = tmp_path / "custom-chrome"
    fake_exe.touch()
    monkeypatch.delenv("FBCLI_BROWSER_PATH", raising=False)
    monkeypatch.setenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", str(fake_exe))

    assert find_system_browser() == str(fake_exe)


def test_env_var_nonexistent_path_skipped(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("FBCLI_BROWSER_PATH", str(tmp_path / "nonexistent"))
    monkeypatch.delenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", raising=False)

    # When candidates don't exist either
    with patch.object(Path, "exists", return_value=False):
        assert find_system_browser() is None


def test_platform_windows_candidate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FBCLI_BROWSER_PATH", raising=False)
    monkeypatch.delenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", raising=False)
    monkeypatch.setenv("PROGRAMFILES", "C:\\Program Files")
    monkeypatch.setenv("PROGRAMFILES(X86)", "C:\\Program Files (x86)")
    monkeypatch.setenv("LOCALAPPDATA", "C:\\Users\\test\\AppData\\Local")

    target = str(Path("C:\\Program Files") / "Google" / "Chrome" / "Application" / "chrome.exe")

    def fake_exists(path_obj: Path) -> bool:
        return str(path_obj) == target

    with (
        patch("sys.platform", "win32"),
        patch.object(Path, "exists", fake_exists),
    ):
        assert find_system_browser() == target


def test_platform_darwin_candidate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FBCLI_BROWSER_PATH", raising=False)
    monkeypatch.delenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", raising=False)

    target = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

    def fake_exists(path_obj: Path) -> bool:
        return str(path_obj) == target

    with (
        patch("sys.platform", "darwin"),
        patch.object(Path, "exists", fake_exists),
    ):
        assert find_system_browser() == target


def test_platform_linux_candidate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FBCLI_BROWSER_PATH", raising=False)
    monkeypatch.delenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", raising=False)

    target = "/usr/bin/google-chrome"

    def fake_exists(path_obj: Path) -> bool:
        return str(path_obj) == target

    with (
        patch("sys.platform", "linux"),
        patch.object(Path, "exists", fake_exists),
    ):
        assert find_system_browser() == target


def test_no_browser_found(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FBCLI_BROWSER_PATH", raising=False)
    monkeypatch.delenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", raising=False)

    with patch.object(Path, "exists", return_value=False):
        assert find_system_browser() is None


def test_local_browsers_path_discovery(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from fbcli.config.paths import Paths

    monkeypatch.delenv("FBCLI_BROWSER_PATH", raising=False)
    monkeypatch.delenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH", raising=False)
    monkeypatch.delenv("PLAYWRIGHT_BROWSERS_PATH", raising=False)

    paths = Paths.create(tmp_path)
    browser_bin = paths.base / "browsers" / "chromium-1234" / "chrome-linux" / "chrome"
    browser_bin.parent.mkdir(parents=True, exist_ok=True)
    browser_bin.touch()

    assert find_system_browser(paths) == str(browser_bin)


def test_install_local_chromium_helper(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import subprocess

    from fbcli.adapters.browser.system_browsers import install_local_chromium
    from fbcli.config.paths import Paths

    paths = Paths.create(tmp_path)

    with patch("subprocess.run") as mock_run:
        mock_run.return_value = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="installed"
        )
        success = install_local_chromium(paths)
        assert success is True
        assert mock_run.called
