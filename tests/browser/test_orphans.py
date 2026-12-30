"""A browser left by a dead worker is closed; one of a live session is not."""

from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

import psutil
from playwright.async_api import Playwright, async_playwright

from fbcrawler.core.adapters.browser.process import kill_browsers, kill_orphans
from fbcrawler.core.adapters.browser.profile_lock import ProfileLock
from fbcrawler.core.config.paths import Paths


async def _browser(paths: Paths, session: str) -> tuple[Playwright, psutil.Process]:
    folder = paths.profiles / session
    folder.mkdir(parents=True)
    pw = await async_playwright().start()
    await pw.chromium.launch_persistent_context(str(folder), headless=True, channel="chromium")
    flag = f"--user-data-dir={folder}"
    for process in psutil.process_iter():
        try:
            if process.pid != os.getpid() and flag in process.cmdline():
                return pw, process
        except psutil.Error:
            continue
    raise AssertionError("browser process not found")


def _alive(process: psutil.Process) -> bool:
    return process.is_running() and process.status() != psutil.STATUS_ZOMBIE


async def test_orphan_browser_of_a_free_session_is_killed(tmp_path: Path) -> None:
    paths = Paths.create(tmp_path)
    session = str(uuid4())
    pw, process = await _browser(paths, session)
    try:
        assert kill_orphans(paths) >= 1
        assert not _alive(process)
    finally:
        kill_browsers(paths.profiles / session)
        await pw.stop()


async def test_browser_of_a_locked_session_is_left_alone(tmp_path: Path) -> None:
    paths = Paths.create(tmp_path)
    session = uuid4()
    pw, process = await _browser(paths, str(session))
    lock = ProfileLock(paths, session)
    lock.acquire()
    try:
        assert kill_orphans(paths) == 0
        assert _alive(process)
    finally:
        lock.release()
        kill_browsers(paths.profiles / str(session))
        await pw.stop()
