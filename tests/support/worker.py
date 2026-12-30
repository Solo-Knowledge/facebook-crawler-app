"""A worker starter for tests: the real engine, in the app's own event loop, with a fake crawler.

The real app starts a separate process; here `ensure` runs a `Worker` as a task of the loop
that calls it, so the fake crawlers of the API and UI tests keep working.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from fbcrawler.core.application.crawl import CrawlProgress
from fbcrawler.core.application.worker import Crawler, Worker
from fbcrawler.core.config.settings import CrawlLimits

if TYPE_CHECKING:
    from fbcrawler.api.services import Services


class _Tracked:
    """The crawler, with the tasks of the crawls that have not ended yet."""

    def __init__(self, crawler: Crawler) -> None:
        self._crawler = crawler
        self.active: set[asyncio.Task[object]] = set()

    async def crawl(
        self,
        target_id: UUID,
        limits: CrawlLimits,
        headed: bool,
        on_progress: Callable[[UUID, CrawlProgress], None],
    ) -> UUID:
        task = asyncio.current_task()
        if task is not None:
            self.active.add(task)
        try:
            return await self._crawler.crawl(target_id, limits, headed, on_progress)
        finally:
            if task is not None:
                self.active.discard(task)


class InProcessStarter:
    def __init__(self, crawler: Crawler, tick: float = 0.02) -> None:
        self._crawler = _Tracked(crawler)
        self._tick = tick
        self._services: Services | None = None
        self._task: asyncio.Task[None] | None = None
        self._again = False
        self.starts = 0  # how many times a worker was started
        self.failure: Exception | None = None  # raised by `ensure` while set

    def attach(self, services: Services) -> None:
        self._services = services

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def ensure(self) -> None:
        if self.failure is not None:
            raise self.failure
        if self.running:
            self._again = True  # it may be about to leave: make it look once more
            return
        self.starts += 1
        self._task = asyncio.get_running_loop().create_task(self._serve())

    async def kill(self) -> None:
        """End the worker as a killed process would: no cleanup in the database."""
        await self._end()

    async def close(self) -> None:
        await self._end()

    async def _end(self) -> None:
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        active = set(self._crawler.active)
        if active:
            await asyncio.wait(active, timeout=5)

    async def _serve(self) -> None:
        services = self._services
        assert services is not None, "call attach(services) first"
        store, targets = services.store, services.targets

        async def profile_dir(target_id: UUID) -> Path | None:
            target = await targets.get(target_id)
            if target is None or target.session_id is None:
                return None
            stored = store.get(target.session_id)
            return None if stored is None else store.folder(stored.id) / stored.browser_dir

        worker = Worker(
            services.work,
            services.runs,
            self._crawler,
            services.settings,
            profile_dir,
            services.profiles.limits_of,
            lambda _session_id: True,
            tick=self._tick,
        )
        while True:
            self._again = False
            await worker.run()
            if not self._again and not await services.work.needs_worker(datetime.now(UTC)):
                return
            await asyncio.sleep(self._tick)
