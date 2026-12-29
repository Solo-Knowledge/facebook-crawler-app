"""Browser discovery and the launch error message."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

from fbcrawler.core.adapters.browser import installed
from fbcrawler.core.adapters.browser.installed import (
    BrowserLaunchError,
    InstalledBrowser,
    browser_version,
    find_browsers,
    supported_version,
)


def test_message_names_path_versions_and_possible_cause() -> None:
    text = str(
        BrowserLaunchError("/x/chrome", "120.0.1.2", "161.0.8219.4", "Không khởi động được")
    )
    assert all(part in text for part in ("/x/chrome", "120.0.1.2", "161.0.8219.4", "có thể"))


def test_message_without_path_or_version() -> None:
    error = BrowserLaunchError(None, None, "1.2.3.4", "Chưa chọn trình duyệt")
    assert error.path is None
    assert "1.2.3.4" in str(error)


def test_supported_version_comes_from_the_playwright_driver() -> None:
    assert re.fullmatch(r"\d+(\.\d+){2,3}", supported_version())


def test_find_browsers_lists_existing_files_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tmp_path / "chrome"
    real.write_text("")
    monkeypatch.setattr(
        installed,
        "_candidates",
        lambda: [("Google Chrome", str(real)), ("Chromium", str(tmp_path / "missing"))],
    )
    monkeypatch.setattr(installed, "_playwright_chromium", lambda: None)
    monkeypatch.setattr(installed, "browser_version", lambda path: "1.2.3.4")
    assert find_browsers() == [InstalledBrowser("Google Chrome", str(real), "1.2.3.4")]


@pytest.mark.skipif(sys.platform == "win32", reason="reads --version")
def test_browser_version_reads_the_version_flag(tmp_path: Path) -> None:
    script = tmp_path / "fake"
    script.write_text("#!/bin/sh\necho 'Chromium 150.0.1.2 built on x'\n")
    script.chmod(0o755)
    assert browser_version(script) == "150.0.1.2"
    assert browser_version(tmp_path / "none") is None


async def test_bundled_chromium_is_found_from_inside_a_running_loop() -> None:
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        expected = p.chromium.executable_path
    assert expected in [browser.path for browser in find_browsers()]
