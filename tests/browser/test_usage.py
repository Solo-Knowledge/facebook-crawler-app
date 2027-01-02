"""What a real headless browser costs, and that a missing one is no error."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from playwright.async_api import async_playwright

from fbcrawler.core.adapters.browser.process import kill_browsers
from fbcrawler.core.adapters.browser.usage import BrowserUsage


async def test_a_running_browser_has_memory_and_a_peak_that_stays(tmp_path: Path) -> None:
    folder = tmp_path / str(uuid4())
    folder.mkdir()
    pw = await async_playwright().start()
    try:
        await pw.chromium.launch_persistent_context(str(folder), headless=True, channel="chromium")
        usage = BrowserUsage(folder)
        usage.sample()
        assert usage.peak_mb > 0
        peak = usage.peak_mb
        kill_browsers(folder)
        usage.sample()  # gone now: nothing is raised and the peak stays
        assert usage.peak_mb == peak
    finally:
        kill_browsers(folder)
        await pw.stop()


def test_a_browser_that_never_was_raises_nothing(tmp_path: Path) -> None:
    usage = BrowserUsage(tmp_path / "none")
    usage.sample()
    usage.sample()
    assert (usage.peak_mb, usage.cpu_seconds) == (0, 0)
