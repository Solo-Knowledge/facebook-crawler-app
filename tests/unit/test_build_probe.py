"""The checks of the probe build, and the browser the packaged program uses."""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from types import ModuleType

import pytest

from fbcrawler.probe.__main__ import use_bundled_browser

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "build_probe.py"
BROWSERS = Path("_internal", "playwright", "driver", "package", ".local-browsers")


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("build_probe", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_probe = _load()


def _touch(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")


def _dist(folder: Path, program: str, chrome: str) -> Path:
    _touch(folder / program)
    _touch(folder / BROWSERS / "chromium-1200" / "chrome-x" / chrome)
    (folder / BROWSERS / "ffmpeg-1011").mkdir()
    (folder / BROWSERS / ".links").mkdir()
    return folder


@pytest.mark.parametrize(
    ("windows", "program", "chrome"),
    [(True, "fbcrawler-probe.exe", "chrome.exe"), (False, "fbcrawler-probe", "chrome")],
)
def test_complete_dist_passes(tmp_path: Path, windows: bool, program: str, chrome: str) -> None:
    assert build_probe.check_dist(_dist(tmp_path, program, chrome), "1200", windows) == []


def test_dist_without_chrome_or_program_fails(tmp_path: Path) -> None:
    dist = _dist(tmp_path, "fbcrawler-probe", "chrome")
    problems = "\n".join(build_probe.check_dist(dist, "1200", windows=True))
    assert "fbcrawler-probe.exe" in problems
    assert "chrome.exe" in problems


def test_dist_without_browsers_fails(tmp_path: Path) -> None:
    _touch(tmp_path / "fbcrawler-probe.exe")
    assert build_probe.check_dist(tmp_path, "1200", windows=True)


@pytest.mark.parametrize(
    "extra", ["chromium_headless_shell-1200", "chromium-1100", "firefox-1500"]
)
def test_leftover_browser_fails(tmp_path: Path, extra: str) -> None:
    dist = _dist(tmp_path, "fbcrawler-probe", "chrome")
    (dist / BROWSERS / extra).mkdir()
    problems = build_probe.check_dist(dist, "1200", windows=False)
    assert any(extra in problem for problem in problems)


def test_headless_shell_anywhere_in_dist_fails(tmp_path: Path) -> None:
    dist = _dist(tmp_path, "fbcrawler-probe", "chrome")
    (dist / "_internal" / "chromium_headless_shell-1").mkdir()
    assert build_probe.check_dist(dist, "1200", windows=False)


def test_revision_of_the_installed_playwright_is_read() -> None:
    assert build_probe.chromium_revision(build_probe.playwright_folder()).isdigit()


@pytest.mark.parametrize("before", [None, "C:\\ms-playwright"])
def test_packaged_program_always_uses_its_own_browser(
    monkeypatch: pytest.MonkeyPatch, before: str | None
) -> None:
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", before or "")
    if before is None:
        del os.environ["PLAYWRIGHT_BROWSERS_PATH"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    use_bundled_browser()
    assert os.environ["PLAYWRIGHT_BROWSERS_PATH"] == "0"


def test_unpackaged_program_keeps_the_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", "somewhere")
    use_bundled_browser()
    assert os.environ["PLAYWRIGHT_BROWSERS_PATH"] == "somewhere"
