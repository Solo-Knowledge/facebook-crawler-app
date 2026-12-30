"""Playwright browser contexts, one per locked profile."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from playwright.async_api import BrowserContext, Playwright, async_playwright

from fbcrawler.core.adapters.browser.facebook.comments import refresh_comments
from fbcrawler.core.adapters.browser.facebook.feed import scan_feed
from fbcrawler.core.adapters.browser.facebook.groups import scan_joined_groups
from fbcrawler.core.adapters.browser.installed import (
    BrowserLaunchError,
    browser_version,
    supported_version,
)
from fbcrawler.core.adapters.browser.process import kill_browsers
from fbcrawler.core.adapters.browser.profile_lock import ProfileLock
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.domain.crawl import CrawlConfig, ScanOutcome
from fbcrawler.core.domain.groups import GroupInfo, ScanEvidence
from fbcrawler.core.domain.observations import Observation, PostDraft
from fbcrawler.core.domain.profiles import BrowserRef, Profile
from fbcrawler.core.domain.time_range import PAGE_TIMEZONE


async def _uninterrupted[T](
    work: Coroutine[Any, Any, T], discard: Callable[[T], Awaitable[object]] | None = None
) -> T:
    """Let `work` finish even if the caller is cancelled, then discard its result.

    Cancelling a Playwright start or launch half way would orphan its process.
    """
    task = asyncio.create_task(work)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.wait([task])
        if task.exception() is None and discard is not None:
            await discard(task.result())
        raise


# A browser that does not close in this time is hung and its processes are killed.
CLOSE_TIMEOUT_SECONDS = 15.0


@dataclass
class _Session:
    context: BrowserContext
    lock: ProfileLock
    profile_dir: Path


class BrowserRuntime:
    """Manages Playwright async browser contexts per profile."""

    def __init__(
        self,
        paths: Paths,
        browser_path: Callable[[], str | None] | None = None,
        close_timeout: float = CLOSE_TIMEOUT_SECONDS,
    ) -> None:
        self._paths = paths
        self._close_timeout = close_timeout
        # None keeps Playwright's own Chromium; otherwise it is read again on every open.
        self._browser_path = browser_path
        self._driver: Playwright | None = None
        self._sessions: dict[UUID, _Session] = {}
        # Guards only the driver and the number of its users, never a launch or a close.
        self._guard = asyncio.Lock()
        self._users = 0

    async def open(self, profile: Profile, headed: bool = False) -> BrowserRef:
        """Lock the profile and launch its browser context.

        Raises SessionBusyError if the profile is already open anywhere, and
        BrowserLaunchError if the configured browser is missing or does not start.
        """
        lock = ProfileLock(self._paths, profile.id)
        lock.acquire()
        try:
            context = await self._launch(profile, headed)
            self._sessions[profile.id] = _Session(
                context, lock, self._paths.profiles / profile.relative_path
            )
        except BaseException:
            lock.release()
            raise
        return BrowserRef(id=profile.id)

    async def close(self, ref: BrowserRef) -> None:
        """Close the context and free the profile, even if the browser is already gone."""
        await _uninterrupted(self._close(ref))

    def get_context(self, ref: BrowserRef) -> BrowserContext:
        """Return the open context for the reference."""
        session = self._sessions.get(ref.id)
        if session is None:
            raise LookupError(f"Không có trình duyệt đang mở cho hồ sơ {ref.id}")
        return session.context

    def profile_dir(self, ref: BrowserRef) -> Path:
        """Return the folder of the open browser, so that its processes can be found."""
        session = self._sessions.get(ref.id)
        if session is None:
            raise LookupError(f"Không có trình duyệt đang mở cho hồ sơ {ref.id}")
        return session.profile_dir

    async def scan_feed(
        self,
        ref: BrowserRef,
        config: CrawlConfig,
        on_post: Callable[[PostDraft, Observation], Awaitable[None]],
        url: str,
        check_active: Callable[[], None] | None = None,
        end_wait_ms: int = 5000,
    ) -> ScanOutcome:
        """Scan a group feed in the open context of the reference."""
        return await scan_feed(
            self.get_context(ref), config, on_post, url, check_active, end_wait_ms
        )

    async def scan_joined_groups(
        self,
        ref: BrowserRef,
        on_batch: Callable[[Sequence[GroupInfo]], Awaitable[None]],
        max_scrolls: int = 100,
        end_wait_ms: int = 5000,
    ) -> ScanEvidence:
        """Discover the joined groups in the open context of the reference."""
        return await scan_joined_groups(
            self.get_context(ref), max_scrolls, on_batch, end_wait_ms=end_wait_ms
        )

    async def refresh_comments(
        self,
        ref: BrowserRef,
        permalink: str,
        config: CrawlConfig,
        on_snapshot: Callable[[PostDraft, Observation], Awaitable[None]],
        check_active: Callable[[], None] | None = None,
        end_wait_ms: int = 5000,
    ) -> ScanOutcome:
        """Read one post and its comments in the open context of the reference."""
        return await refresh_comments(
            self.get_context(ref), permalink, config, on_snapshot, check_active, end_wait_ms
        )

    async def _launch(self, profile: Profile, headed: bool) -> BrowserContext:
        profile_dir = self._paths.profiles / profile.relative_path
        profile_dir.mkdir(parents=True, exist_ok=True)
        options: dict[str, Any] = {"channel": "chromium"}
        path: str | None = None
        if self._browser_path is not None:
            path = self._browser_path()
            if path is None or not Path(path).is_file():
                raise BrowserLaunchError(
                    path,
                    None,
                    supported_version(),
                    "Chưa chọn trình duyệt" if path is None else "Không tìm thấy trình duyệt",
                )
            options = {"executable_path": path}
        driver = await self._acquire_driver()
        try:
            try:
                return await _uninterrupted(
                    driver.chromium.launch_persistent_context(
                        user_data_dir=str(profile_dir),
                        headless=not headed,
                        timezone_id=PAGE_TIMEZONE,
                        **options,
                    ),
                    lambda context: context.close(),
                )
            except Exception as error:
                if path is None:
                    raise
                raise BrowserLaunchError(
                    path,
                    await asyncio.to_thread(browser_version, Path(path)),
                    supported_version(),
                    "Không khởi động được trình duyệt",
                ) from error
        except BaseException:
            await _uninterrupted(self._release_driver())
            raise

    async def _close(self, ref: BrowserRef) -> None:
        session = self._sessions.pop(ref.id, None)
        if session is None:
            return
        try:
            hung = False
            try:
                await asyncio.wait_for(session.context.close(), self._close_timeout)
            except TimeoutError:
                hung = True
            except Exception:  # noqa: BLE001, S110
                # A crashed or user-closed browser has nothing left to close.
                pass
            if hung:
                # End this profile's processes so nothing keeps its folder.
                await asyncio.to_thread(kill_browsers, session.profile_dir)
            await self._release_driver()
        finally:
            session.lock.release()

    async def _acquire_driver(self) -> Playwright:
        """Start the driver if needed and count one more user of it."""
        async with self._guard:
            if self._driver is None:
                self._driver = await _uninterrupted(
                    async_playwright().start(), lambda driver: driver.stop()
                )
            self._users += 1
            return self._driver

    async def _release_driver(self) -> None:
        """Give one use back; the last user stops the driver, outside the guard."""
        async with self._guard:
            self._users -= 1
            driver = None
            if self._users == 0:
                driver, self._driver = self._driver, None
        if driver is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(driver.stop(), self._close_timeout)
