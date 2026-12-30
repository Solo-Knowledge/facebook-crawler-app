"""The queue of groups to crawl: one at a time, in memory, in one background task.

It knows the crawler only through `Crawler` and nothing about the API. A failed run is never
retried. Logs and messages name the kind of an error, never what it says.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections import deque
from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol
from uuid import UUID

from fbcrawler.core.adapters.browser.installed import BrowserLaunchError
from fbcrawler.core.adapters.browser.process import kill_browsers
from fbcrawler.core.application.crawl import CrawlProgress
from fbcrawler.core.config.settings import CrawlLimits, SettingsError, SettingsStore

log = logging.getLogger(__name__)


class Crawler(Protocol):
    async def crawl(
        self,
        target_id: UUID,
        limits: CrawlLimits,
        headed: bool,
        on_progress: Callable[[UUID, CrawlProgress], None],
    ) -> UUID: ...


@dataclass(frozen=True)
class CurrentRun:
    target_id: UUID
    run_id: UUID | None  # known once the crawler has opened the run
    started_at: datetime
    progress: CrawlProgress | None
    stopping: bool


@dataclass(frozen=True)
class QueueSnapshot:
    current: CurrentRun | None
    waiting: tuple[UUID, ...]
    halted_reason: str | None
    halted_by_browser: bool  # whether the browser is what stopped the queue
    skipped: frozenset[UUID]  # groups whose limits could not be read, until asked for again


class CrawlQueue:
    def __init__(
        self,
        crawler: Crawler,
        settings: SettingsStore,
        profile_dir: Callable[[UUID], Awaitable[Path | None]],
        limits_of: Callable[[UUID], Awaitable[CrawlLimits]],
        stop_seconds: float = 15,
    ) -> None:
        self._crawler = crawler
        self._settings = settings
        self._profile_dir = profile_dir
        self._limits_of = limits_of
        self._stop_seconds = stop_seconds
        self._waiting: deque[UUID] = deque()
        self._current: CurrentRun | None = None
        self._crawl: asyncio.Task[UUID] | None = None
        self._worker: asyncio.Task[None] | None = None
        self._halted: str | None = None
        self._halted_by_browser = False
        self._skipped: set[UUID] = set()
        self._closed = False

    # -- reading ----------------------------------------------------------------

    def snapshot(self) -> QueueSnapshot:
        return QueueSnapshot(
            self._current,
            tuple(self._waiting),
            self._halted,
            self._halted is not None and self._halted_by_browser,
            frozenset(self._skipped),
        )

    # -- changing ---------------------------------------------------------------

    def add(self, target_ids: Sequence[UUID]) -> int:
        """Queue the groups that are not already waiting or running; return how many."""
        if self._closed:
            return 0
        self._skipped.difference_update(target_ids)
        added = 0
        for target_id in target_ids:
            busy = self._current is not None and self._current.target_id == target_id
            if busy or target_id in self._waiting:
                continue
            self._waiting.append(target_id)
            added += 1
        if target_ids:
            # Any request is the person's go-ahead after a halt, even for groups already waiting.
            self._halted = None
        if self._waiting and (self._worker is None or self._worker.done()):
            self._worker = asyncio.get_running_loop().create_task(self._work())
        return added

    def discard(self, target_ids: Collection[UUID]) -> int:
        """Take groups out of the waiting list; the group that runs is never touched."""
        wanted = set(target_ids)
        kept = [t for t in self._waiting if t not in wanted]
        removed = len(self._waiting) - len(kept)
        self._waiting = deque(kept)
        return removed

    async def stop_current(self) -> None:
        """Stop the group that runs; the queue then moves on to the next one."""
        current, crawl = self._current, self._crawl
        if current is None:
            return
        self._current = replace(current, stopping=True)
        if crawl is None or crawl.done():
            return
        crawl.cancel()
        done, _ = await asyncio.wait({crawl}, timeout=self._stop_seconds)
        if done:
            return
        # The crawl did not end in time: the browser is probably hung, so kill it.
        try:
            folder = await self._profile_dir(current.target_id)
            if folder is not None:
                await asyncio.to_thread(kill_browsers, folder)
        except Exception as error:  # noqa: BLE001
            log.warning("Browser kill failed: %s", type(error).__name__)
        done, _ = await asyncio.wait({crawl}, timeout=self._stop_seconds)
        if not done:
            log.warning("Crawl did not end after the browser was killed")

    async def stop_all(self) -> None:
        self._waiting.clear()
        await self.stop_current()

    async def close(self) -> None:
        """Stop everything and end the background task."""
        self._closed = True
        await self.stop_all()
        if self._crawl is not None and not self._crawl.done():
            self._crawl.cancel()  # no crawl may go on writing after the queue is closed
        worker = self._worker
        if worker is not None and not worker.done():
            worker.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await worker

    # -- the background task ----------------------------------------------------

    async def _work(self) -> None:
        while self._waiting and self._halted is None:
            target_id = self._waiting.popleft()
            self._current = CurrentRun(target_id, None, datetime.now(UTC), None, False)
            try:
                await self._run_one(target_id)
            finally:
                self._current = None
                self._crawl = None

    def _halt(self, reason: str, *, by_browser: bool = False) -> None:
        self._halted = reason
        self._halted_by_browser = by_browser

    async def _run_one(self, target_id: UUID) -> None:
        try:
            settings = self._settings.load()  # fresh for every group
        except SettingsError as error:
            self._halt(str(error))  # a Vietnamese message without the file content
            return
        except Exception as error:  # noqa: BLE001 - the queue must not die with its task
            log.error("Settings failed: %s", type(error).__name__)
            self._halt(f"Không đọc được cấu hình ({type(error).__name__})")
            return
        try:
            limits = await self._limits_of(target_id)  # fresh as well
        except Exception as error:  # noqa: BLE001 - only this group is affected
            # Never crawl with other limits than the chosen ones: skip the group and say so.
            log.error("Limits failed: %s", type(error).__name__)
            self._skipped.add(target_id)
            return

        def on_progress(run_id: UUID, progress: CrawlProgress) -> None:
            current = self._current
            if current is not None and current.target_id == target_id:
                self._current = replace(current, run_id=run_id, progress=progress)

        crawl = asyncio.ensure_future(
            self._crawler.crawl(target_id, limits, settings.headed_crawl, on_progress)
        )
        self._crawl = crawl
        try:
            await asyncio.wait({crawl})
        except asyncio.CancelledError:
            crawl.cancel()  # the queue is closing: do not leave the crawl behind
            raise
        if crawl.cancelled():
            # Stopped by the person. The crawler records the stop once its run exists; a
            # cancel before that leaves no run at all.
            return
        failure = crawl.exception()
        if isinstance(failure, BrowserLaunchError):
            self._halt(str(failure), by_browser=True)
        elif failure is not None:
            log.error("Crawl failed: %s", type(failure).__name__)
