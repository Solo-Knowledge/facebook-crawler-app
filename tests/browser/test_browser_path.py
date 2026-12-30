"""Opening the browser at a configured path, and ending it from outside."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from playwright.async_api import BrowserType, async_playwright

from fbcrawler.core.adapters.browser import installed
from fbcrawler.core.adapters.browser.installed import (
    BrowserLaunchError,
    find_browsers,
    try_browser,
)
from fbcrawler.core.adapters.browser.process import kill_browsers
from fbcrawler.core.adapters.browser.profile_lock import SessionBusyError
from fbcrawler.core.adapters.browser.runtime import BrowserRuntime
from fbcrawler.core.config.paths import Paths
from tests.browser.test_runtime import assert_lock_free, make_profile, real_launch

needs_display = pytest.mark.skipif(
    sys.platform == "linux" and not os.environ.get("DISPLAY"), reason="no display for a window"
)


@pytest.fixture
async def chromium_path() -> str:
    async with async_playwright() as p:
        return p.chromium.executable_path


@pytest.fixture
def launched_with(monkeypatch: pytest.MonkeyPatch) -> Callable[[], dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def launch(self: BrowserType, **kwargs: Any) -> Any:
        calls.append(kwargs)
        return await real_launch(self, **kwargs)

    monkeypatch.setattr(BrowserType, "launch_persistent_context", launch)
    return lambda: calls[-1]


@pytest.mark.parametrize(
    "headed", [False, pytest.param(True, marks=needs_display)], ids=["headless", "headed"]
)
async def test_opens_the_configured_browser_in_both_modes(
    tmp_path: Path,
    chromium_path: str,
    launched_with: Callable[[], dict[str, Any]],
    headed: bool,
) -> None:
    runtime = BrowserRuntime(Paths.create(tmp_path), lambda: chromium_path)
    ref = await runtime.open(make_profile(), headed)
    assert launched_with()["executable_path"] == chromium_path
    assert "channel" not in launched_with()
    assert launched_with()["headless"] is (not headed)
    await runtime.close(ref)


async def test_path_is_read_again_on_every_open(tmp_path: Path, chromium_path: str) -> None:
    chosen: list[str | None] = [None]
    runtime = BrowserRuntime(Paths.create(tmp_path), lambda: chosen[0])
    profile = make_profile()
    with pytest.raises(BrowserLaunchError):
        await runtime.open(profile)
    chosen[0] = chromium_path
    await runtime.close(await runtime.open(profile))


@pytest.mark.parametrize("path", [None, "/khong/co/chrome"])
async def test_bad_path_is_a_browser_error_and_frees_the_profile(
    tmp_path: Path, path: str | None
) -> None:
    runtime = BrowserRuntime(Paths.create(tmp_path), lambda: path)
    profile = make_profile()
    with pytest.raises(BrowserLaunchError) as caught:
        await runtime.open(profile)
    assert caught.value.path == path
    assert_lock_free(tmp_path, profile)


async def test_a_program_that_is_not_a_browser_is_a_browser_error(tmp_path: Path) -> None:
    runtime = BrowserRuntime(Paths.create(tmp_path), lambda: sys.executable)
    profile = make_profile()
    with pytest.raises(BrowserLaunchError) as caught:
        await runtime.open(profile)
    assert caught.value.path == sys.executable
    assert_lock_free(tmp_path, profile)


async def test_busy_profile_is_still_session_busy(tmp_path: Path, chromium_path: str) -> None:
    runtime = BrowserRuntime(Paths.create(tmp_path), lambda: chromium_path)
    profile = make_profile()
    ref = await runtime.open(profile)
    with pytest.raises(SessionBusyError):
        await runtime.open(profile)
    await runtime.close(ref)


async def test_kill_browsers_ends_only_that_profile(tmp_path: Path, chromium_path: str) -> None:
    runtime = BrowserRuntime(Paths.create(tmp_path), lambda: chromium_path)
    first, second = make_profile("a"), make_profile("b")
    ref_a, ref_b = await runtime.open(first), await runtime.open(second)
    page_b = await runtime.get_context(ref_b).new_page()
    assert kill_browsers(tmp_path / "profiles" / "a") > 0
    assert kill_browsers(tmp_path / "profiles" / "a") == 0
    assert await page_b.evaluate("1 + 1") == 2
    await runtime.close(ref_a)
    await runtime.close(ref_b)


async def test_closing_after_a_kill_frees_the_lock(tmp_path: Path, chromium_path: str) -> None:
    runtime = BrowserRuntime(Paths.create(tmp_path), lambda: chromium_path)
    profile = make_profile()
    ref = await runtime.open(profile)
    kill_browsers(tmp_path / "profiles" / profile.relative_path)
    await runtime.close(ref)
    assert_lock_free(tmp_path, profile)


async def test_try_browser_accepts_a_real_browser(chromium_path: str) -> None:
    note = await try_browser(chromium_path)
    assert "ẩn" in note


async def test_another_version_that_works_is_accepted_and_named(
    chromium_path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Playwright's own Chromium has no version folder to read on Windows.
    monkeypatch.setattr(installed, "browser_version", lambda path: "159.0.1.2")
    monkeypatch.setattr(installed, "supported_version", lambda: "999.0.0.0")
    assert "khác 999.0.0.0 của app nhưng vẫn dùng được" in await try_browser(chromium_path)


async def test_try_browser_names_the_mode_that_failed(
    chromium_path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DISPLAY", ":99")  # headed is attempted
    from playwright.async_api import BrowserType

    real = BrowserType.launch_persistent_context
    calls: list[int] = []  # the first call is headed (run headless here: no display)

    async def launch(self: BrowserType, **kwargs: object) -> object:
        if kwargs["headless"] and calls:
            raise RuntimeError("no")
        calls.append(1)
        return await real(self, **{**kwargs, "headless": True})  # type: ignore[arg-type]

    monkeypatch.setattr(BrowserType, "launch_persistent_context", launch)
    with pytest.raises(BrowserLaunchError, match="chế độ ẩn"):
        await try_browser(chromium_path)


@pytest.mark.parametrize("path", ["/khong/co/chrome", sys.executable])
async def test_try_browser_rejects_what_is_not_a_browser(path: str) -> None:
    with pytest.raises(BrowserLaunchError):
        await try_browser(path)


async def test_bundled_chromium_is_found_from_inside_a_running_loop(chromium_path: str) -> None:
    assert chromium_path in [browser.path for browser in find_browsers()]
