"""Opening and closing profile browsers."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from playwright.async_api import BrowserType

from fbcrawler.core.adapters.browser import runtime as runtime_module
from fbcrawler.core.adapters.browser.process import kill_browsers
from fbcrawler.core.adapters.browser.profile_lock import ProfileLock, SessionBusyError
from fbcrawler.core.adapters.browser.runtime import BrowserRuntime
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.domain.profiles import BrowserRef, Profile

real_launch = BrowserType.launch_persistent_context


def make_profile(name: str = "one") -> Profile:
    return Profile(
        id=uuid4(), name=name, account_id=None, session_status="UNKNOWN", relative_path=name
    )


@pytest.fixture
async def runtime(tmp_path: Path) -> AsyncIterator[BrowserRuntime]:
    runtime = BrowserRuntime(Paths.create(tmp_path))
    opened: list[BrowserRef] = []
    real_open = runtime.open

    async def tracking_open(profile: Profile, headed: bool = False) -> BrowserRef:
        ref = await real_open(profile, headed)
        opened.append(ref)
        return ref

    runtime.open = tracking_open  # type: ignore[method-assign]
    yield runtime
    for ref in opened:
        await runtime.close(ref)


def assert_lock_free(tmp_path: Path, profile: Profile) -> None:
    lock = ProfileLock(Paths.create(tmp_path), profile.id)
    lock.acquire()
    lock.release()


def record_drivers(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Log every Playwright driver start and stop made by the runtime."""
    events: list[str] = []
    real_factory = runtime_module.async_playwright

    def factory() -> Any:
        manager = real_factory()
        real_start = manager.start

        async def start() -> Any:
            driver = await real_start()
            events.append("start")
            real_stop = driver.stop

            async def stop() -> None:
                events.append("stop")
                await real_stop()

            driver.stop = stop  # type: ignore[method-assign]
            return driver

        manager.start = start  # type: ignore[method-assign]
        return manager

    monkeypatch.setattr(runtime_module, "async_playwright", factory)
    return events


async def test_open_uses_bundled_chromium_in_both_modes(
    runtime: BrowserRuntime, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []

    async def launch(self: BrowserType, **kwargs: Any) -> Any:
        calls.append(kwargs)
        return await real_launch(self, **{**kwargs, "headless": True})

    monkeypatch.setattr(BrowserType, "launch_persistent_context", launch)
    for headed, name in ((False, "a"), (True, "b")):
        await runtime.open(make_profile(name), headed=headed)

    assert [call["headless"] for call in calls] == [True, False]
    for call, name in zip(calls, ("a", "b"), strict=True):
        assert call["channel"] == "chromium"
        assert "executable_path" not in call
        assert Path(call["user_data_dir"]) == tmp_path / "profiles" / name


async def test_two_profiles_open_at_once_share_one_driver(
    runtime: BrowserRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    drivers = record_drivers(monkeypatch)
    first, second = await asyncio.gather(
        runtime.open(make_profile("a")), runtime.open(make_profile("b"))
    )
    assert runtime.get_context(first) is not runtime.get_context(second)
    await runtime.close(first)
    assert drivers == ["start"]
    page = await runtime.get_context(second).new_page()
    assert await page.evaluate("1 + 1") == 2
    await runtime.close(second)
    assert drivers == ["start", "stop"]


async def test_same_profile_cannot_be_opened_twice(
    runtime: BrowserRuntime, tmp_path: Path
) -> None:
    profile = make_profile()
    ref = await runtime.open(profile)
    with pytest.raises(SessionBusyError):
        await runtime.open(profile)
    with pytest.raises(SessionBusyError):
        await BrowserRuntime(Paths.create(tmp_path)).open(profile)
    assert await runtime.get_context(ref).new_page()


async def test_failed_launch_releases_lock(
    runtime: BrowserRuntime, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    drivers = record_drivers(monkeypatch)

    async def launch(self: BrowserType, **kwargs: Any) -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr(BrowserType, "launch_persistent_context", launch)
    profile = make_profile()
    with pytest.raises(RuntimeError, match="boom"):
        await runtime.open(profile)
    assert drivers == ["start", "stop"]
    assert_lock_free(tmp_path, profile)


async def test_cancelled_launch_leaves_nothing_behind(
    runtime: BrowserRuntime, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    drivers = record_drivers(monkeypatch)
    launching = asyncio.Event()
    closed: list[bool] = []

    async def launch(self: BrowserType, **kwargs: Any) -> Any:
        launching.set()
        context = await real_launch(self, **kwargs)
        context.on("close", lambda _: closed.append(True))
        return context

    monkeypatch.setattr(BrowserType, "launch_persistent_context", launch)
    profile = make_profile()
    task = asyncio.create_task(runtime.open(profile))
    await launching.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert closed == [True]
    assert drivers == ["start", "stop"]
    assert_lock_free(tmp_path, profile)


async def test_cancelled_driver_start_stops_the_driver(
    runtime: BrowserRuntime, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    drivers = record_drivers(monkeypatch)
    profile = make_profile()
    task = asyncio.create_task(runtime.open(profile))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert drivers == ["start", "stop"]
    assert_lock_free(tmp_path, profile)


@pytest.mark.parametrize("error", [RuntimeError("crashed"), None])
async def test_close_after_browser_is_gone(
    runtime: BrowserRuntime,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception | None,
) -> None:
    profile = make_profile()
    ref = await runtime.open(profile)
    context = runtime.get_context(ref)
    await context.close()
    if error is not None:

        async def broken_close() -> None:
            raise error

        monkeypatch.setattr(context, "close", broken_close)
    await runtime.close(ref)
    await runtime.close(ref)
    assert_lock_free(tmp_path, profile)


async def test_hung_browser_close_does_not_block_reuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = BrowserRuntime(Paths.create(tmp_path), close_timeout=0.3)
    profile = make_profile()
    ref = await runtime.open(profile)
    context = runtime.get_context(ref)

    async def hang() -> None:
        await asyncio.sleep(3600)

    monkeypatch.setattr(context, "close", hang)
    await asyncio.wait_for(runtime.close(ref), timeout=10)
    assert_lock_free(tmp_path, profile)
    monkeypatch.undo()
    again = await runtime.open(profile)
    await runtime.close(again)


async def test_hung_close_kills_only_that_profile_while_another_is_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = BrowserRuntime(Paths.create(tmp_path), close_timeout=0.3)
    hung, healthy = make_profile("hung"), make_profile("healthy")
    hung_ref = await runtime.open(hung)
    healthy_ref = await runtime.open(healthy)
    hung_context = runtime.get_context(hung_ref)

    async def hang() -> None:
        await asyncio.sleep(3600)

    monkeypatch.setattr(hung_context, "close", hang)
    await asyncio.wait_for(runtime.close(hung_ref), timeout=10)
    monkeypatch.undo()

    # The hung browser is really gone, the other one still answers.
    assert kill_browsers(tmp_path / "profiles" / hung.relative_path) == 0
    page = await runtime.get_context(healthy_ref).new_page()
    assert await page.evaluate("1 + 1") == 2
    again = await runtime.open(hung)
    await runtime.close(again)
    await runtime.close(healthy_ref)


async def test_hung_close_does_not_block_opening_another(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = BrowserRuntime(Paths.create(tmp_path), close_timeout=60)
    one = await runtime.open(make_profile("one"))
    release = asyncio.Event()
    closing_started = asyncio.Event()
    context = runtime.get_context(one)
    real_close = context.close

    async def hang() -> None:
        closing_started.set()
        await release.wait()
        await real_close()

    monkeypatch.setattr(context, "close", hang)
    closing = asyncio.create_task(runtime.close(one))
    try:
        await asyncio.wait_for(closing_started.wait(), 30)
        two = await asyncio.wait_for(runtime.open(make_profile("two")), 30)
        await asyncio.wait_for(runtime.close(two), 30)
        assert not closing.done()
    finally:
        release.set()
        await closing


async def test_hung_launch_does_not_block_closing_another(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = BrowserRuntime(Paths.create(tmp_path), close_timeout=60)
    two = await runtime.open(make_profile("two"))
    release = asyncio.Event()
    started = asyncio.Event()

    async def launch(self: BrowserType, **kwargs: Any) -> Any:
        started.set()
        await release.wait()
        return await real_launch(self, **kwargs)

    monkeypatch.setattr(BrowserType, "launch_persistent_context", launch)
    opening = asyncio.create_task(runtime.open(make_profile("one")))
    try:
        await asyncio.wait_for(started.wait(), 30)
        await asyncio.wait_for(runtime.close(two), 30)
        assert not opening.done()
    finally:
        release.set()
        monkeypatch.undo()
        await runtime.close(await opening)


async def test_open_while_the_last_browser_closes_gets_a_working_driver(
    runtime: BrowserRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    drivers = record_drivers(monkeypatch)
    one = await runtime.open(make_profile("one"))
    for _ in range(10):
        two = make_profile("two")
        _, ref = await asyncio.gather(runtime.close(one), runtime.open(two))
        page = await runtime.get_context(ref).new_page()
        assert await page.evaluate("1 + 1") == 2
        assert drivers.count("start") - drivers.count("stop") == 1
        await runtime.close(ref)
        one = await runtime.open(make_profile("one"))
    await runtime.close(one)
    assert drivers.count("start") == drivers.count("stop")


def test_unknown_ref_is_a_clear_error(tmp_path: Path) -> None:
    ref = BrowserRef(id=uuid4())
    with pytest.raises(LookupError, match=str(ref.id)):
        BrowserRuntime(Paths.create(tmp_path)).get_context(ref)


async def test_cookie_survives_reopen(runtime: BrowserRuntime) -> None:
    profile = make_profile()
    ref = await runtime.open(profile)
    await runtime.get_context(ref).add_cookies(
        [
            {
                "name": "kept",
                "value": "1",
                "domain": ".facebook.com",
                "path": "/",
                "expires": 4102444800,
            }
        ]
    )
    await runtime.close(ref)
    ref = await runtime.open(profile)
    cookies = await runtime.get_context(ref).cookies()
    assert [c.get("name") for c in cookies] == ["kept"]
