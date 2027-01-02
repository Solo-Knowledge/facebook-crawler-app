"""The engine of the background worker: which group next, holding it, stopping and leaving.

It talks to the app only through the database (`WorkRepository`). Each visit runs in its own
task under a write guard, so a visit whose hold is gone can write nothing more. Logs name
the kind of an error, never what it says.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol
from uuid import UUID, uuid4

from fbcrawler.core.adapters.browser.installed import BrowserLaunchError
from fbcrawler.core.adapters.browser.process import kill_browsers
from fbcrawler.core.adapters.browser.profile_lock import SessionBusyError
from fbcrawler.core.adapters.browser.usage import BrowserUsage
from fbcrawler.core.adapters.database.runs import RunRepository
from fbcrawler.core.adapters.database.unit import write_guard
from fbcrawler.core.adapters.database.work import (
    HoldLostError,
    Problem,
    Waiting,
    WorkRepository,
)
from fbcrawler.core.application.crawl import CrawlProgress
from fbcrawler.core.config.settings import AppSettings, CrawlLimits, SettingsError, SettingsStore

log = logging.getLogger(__name__)

BROWSER_FAILED = "BROWSER_FAILED"
SETTINGS = "SETTINGS"


def utc_now() -> datetime:
    return datetime.now(UTC)


class Crawler(Protocol):
    async def crawl(
        self,
        target_id: UUID,
        limits: CrawlLimits,
        headed: bool,
        on_progress: Callable[[UUID, CrawlProgress], None],
    ) -> UUID: ...


@dataclass
class _Visit:
    target_id: UUID
    session_id: UUID | None
    crawl: asyncio.Task[UUID]
    renewed_at: datetime
    run_id: UUID | None = None
    progress: dict[str, object] | None = None
    written: tuple[UUID | None, dict[str, object] | None] = (None, None)
    task: asyncio.Task[None] | None = field(default=None, repr=False)
    began: float = field(default_factory=time.monotonic)
    usage: BrowserUsage | None = None


class Worker:
    def __init__(
        self,
        work: WorkRepository,
        runs: RunRepository,
        crawler: Crawler,
        settings: SettingsStore,
        profile_dir: Callable[[UUID], Awaitable[Path | None]],
        limits_of: Callable[[UUID], Awaitable[CrawlLimits]],
        session_free: Callable[[UUID], bool],
        must_leave: Callable[[], bool] = lambda: False,
        *,
        now: Callable[[], datetime] = utc_now,
        tick: float = 1.0,
        renew_seconds: float = 10,
        stop_seconds: float = 10,
        usage: Callable[[Path], BrowserUsage] | None = None,
        sample_seconds: float = 10,
    ) -> None:
        self._work = work
        self._runs = runs
        self._crawler = crawler
        self._settings = settings
        self._profile_dir = profile_dir
        self._limits_of = limits_of
        self._session_free = session_free
        self._must_leave = must_leave
        self._now = now
        self._tick = tick
        self._renew = timedelta(seconds=renew_seconds)
        self._stop_seconds = stop_seconds
        self._usage = usage
        self._sample_seconds = sample_seconds
        self._holder = uuid4()
        self._visits: dict[UUID, _Visit] = {}
        self._stuck: set[asyncio.Task[UUID]] = set()  # crawls that never ended, kept referenced
        self._halted = False
        self._leaving = False
        self._problem: Problem | None = None
        self._browser_failed_before = False

    async def run(self) -> None:
        """Work until nothing can be done now: nothing runs and nothing waits, or paused,
        halted or leaving."""
        self._halted = False
        self._leaving = False
        start = await self._work.snapshot(self._now())
        # A remembered problem is ignored: every wake tries again.
        self._problem = start.problem
        self._browser_failed_before = start.problem is not None and (
            start.problem.code == BROWSER_FAILED
        )
        seen_at: datetime | None = None
        try:
            while True:
                now = self._now()
                if seen_at is None or not now - self._renew < seen_at <= now:
                    await self._work.seen(now)
                    seen_at = now
                await self._work.expire(now)
                if self._must_leave():
                    await self._leave()
                    return
                # A visit that ends during the read may give its group back too late to be
                # in the snapshot, so only a snapshot read with no visit can say "nothing left".
                idle = not self._visits
                snapshot = await self._work.snapshot(now)
                if not (snapshot.paused or self._halted):
                    await self._fill(snapshot.waiting)
                nothing_to_do = self._halted or snapshot.paused or not snapshot.waiting
                if idle and not self._visits and nothing_to_do:
                    return
                await asyncio.sleep(self._tick)
        except asyncio.CancelledError:
            # Killed: no cleanup in the database, only stop beating and close the browsers.
            for visit in self._visits.values():
                if visit.task is not None:
                    visit.task.cancel()
                visit.crawl.cancel()
            raise

    # -- choosing and starting ---------------------------------------------------

    def _next(self, waiting: list[Waiting]) -> Waiting | None:
        used = {v.session_id for v in self._visits.values() if v.session_id is not None}
        for candidate in waiting:
            if candidate.target_id in self._visits:
                continue
            session = candidate.session_id
            if session is None:
                return candidate  # the crawler records why it cannot run
            if session in used or not self._session_free(session):
                continue
            return candidate
        return None

    def _load_settings(self) -> AppSettings | None:
        try:
            return self._settings.load()
        except SettingsError as error:
            text = str(error)  # a Vietnamese message without the file content
        except Exception as error:  # noqa: BLE001 - the engine must not die with its task
            log.error("Settings failed: %s", type(error).__name__)
            text = f"Không đọc được cấu hình ({type(error).__name__})"
        self._problem = Problem(SETTINGS, text)
        self._halted = True
        return None

    async def _fill(self, snapshot_waiting: tuple[Waiting, ...]) -> None:
        waiting = list(snapshot_waiting)
        while not self._halted:
            candidate = self._next(waiting)
            if candidate is None:
                return
            waiting.remove(candidate)
            settings = self._load_settings()
            if settings is None:
                assert self._problem is not None
                await self._work.set_problem(self._problem)
                return
            if len(self._visits) >= settings.max_browsers:
                return
            target_id = candidate.target_id
            now = self._now()
            if not await self._work.claim(self._holder, target_id, now):
                continue
            try:
                limits = await self._limits_of(target_id)
            except Exception as error:  # noqa: BLE001 - only this group is affected
                # Never crawl with other limits than the chosen ones.
                log.error("Limits failed: %s", type(error).__name__)
                await self._work.skip(self._holder, target_id)
                continue
            self._start(candidate, limits, settings.headed_crawl, now)

    def _start(self, candidate: Waiting, limits: CrawlLimits, headed: bool, now: datetime) -> None:
        target_id = candidate.target_id
        visit: _Visit | None = None

        def on_progress(run_id: UUID, progress: CrawlProgress) -> None:
            if visit is not None:
                visit.run_id = run_id
                visit.progress = asdict(progress)

        guard = self._work.guard(self._holder, target_id, self._now)
        with write_guard(guard):
            # The task copies the context here, so every write of the crawl is checked.
            crawl = asyncio.ensure_future(
                self._crawler.crawl(target_id, limits, headed, on_progress)
            )
        visit = _Visit(target_id, candidate.session_id, crawl, renewed_at=now)
        self._visits[target_id] = visit
        visit.task = asyncio.ensure_future(self._watch(visit))

    # -- one visit ---------------------------------------------------------------

    async def _measure(self, visit: _Visit) -> None:
        """Sample the browser of the visit now and then; a failure here never touches the visit."""
        while True:
            try:
                if visit.usage is None and self._usage is not None:
                    folder = await self._profile_dir(visit.target_id)
                    if folder is not None:
                        visit.usage = self._usage(folder)
                if visit.usage is not None:
                    await asyncio.to_thread(visit.usage.sample)
            except Exception as error:  # noqa: BLE001
                log.warning("Usage failed: %s", type(error).__name__)
            await asyncio.sleep(self._sample_seconds)

    async def _watch(self, visit: _Visit) -> None:
        meter = asyncio.ensure_future(self._measure(visit))
        try:
            await self._follow(visit)
        except Exception as error:  # noqa: BLE001 - a database hiccup must not end the engine
            log.error("Visit failed: %s", type(error).__name__)
            # Nobody watches the crawl any more: end it; its hold runs out and it waits again.
            with contextlib.suppress(Exception):
                await self._stop(visit)
        finally:
            meter.cancel()
            self._visits.pop(visit.target_id, None)
            # Numbers only: no group name, no address.
            usage = visit.usage
            log.info(
                "Visit ended: %d s, browser peak %d MB, cpu %d s",
                round(time.monotonic() - visit.began),
                0 if usage is None else usage.peak_mb,
                0 if usage is None else usage.cpu_seconds,
            )

    async def _follow(self, visit: _Visit) -> None:
        crawl = visit.crawl
        while not crawl.done():
            await asyncio.wait({crawl}, timeout=self._tick)
            if self._leaving:
                return
            if crawl.done():
                break
            now = self._now()
            renew = not now - self._renew < visit.renewed_at <= now
            current = (visit.run_id, visit.progress)
            changed = current != visit.written
            beat = await self._work.beat(
                self._holder,
                visit.target_id,
                now,
                run_id=visit.run_id if changed else None,
                progress=visit.progress if changed else None,
                renew=renew,
            )
            if self._leaving:
                return
            if not beat.held:
                # Another worker may have the group now: write nothing more.
                await self._stop(visit)
                await self._work.expire(self._now())
                return
            visit.written = current
            if renew:
                visit.renewed_at = now
            if beat.stop:
                if not await self._stop(visit):
                    if not self._leaving:
                        await self._work.give_back(self._holder, visit.target_id, self._now())
                    return
                break
        if self._leaving:
            return
        await self._ended(visit)

    async def _stop(self, visit: _Visit) -> bool:
        """Cancel the crawl; kill its browser when it does not end. Return whether it ended."""
        crawl = visit.crawl
        crawl.cancel()
        done, _ = await asyncio.wait({crawl}, timeout=self._stop_seconds)
        if done:
            return True
        try:
            folder = await self._profile_dir(visit.target_id)
            if folder is not None:
                await asyncio.to_thread(kill_browsers, folder)
        except Exception as error:  # noqa: BLE001
            log.warning("Browser kill failed: %s", type(error).__name__)
        done, _ = await asyncio.wait({crawl}, timeout=self._stop_seconds)
        if done:
            return True
        log.warning("Crawl did not end after the browser was killed")
        self._stuck.add(crawl)
        crawl.add_done_callback(self._stuck.discard)
        return False

    async def _ended(self, visit: _Visit) -> None:
        crawl, target_id = visit.crawl, visit.target_id
        failure = None if crawl.cancelled() else crawl.exception()
        if isinstance(failure, BrowserLaunchError):
            await self._work.give_back(self._holder, target_id, self._now())
            if self._browser_failed_before and visit.run_id is not None:
                # One failed run is enough until the browser works again.
                await self._runs.discard(visit.run_id)
            self._browser_failed_before = True  # a failure of another visit adds no run
            self._problem = Problem(BROWSER_FAILED, str(failure))
            self._halted = True
            await self._work.set_problem(self._problem)
            return
        if isinstance(failure, SessionBusyError):
            await self._work.give_back(self._holder, target_id, self._now())
            return
        if isinstance(failure, HoldLostError):
            return
        if failure is not None:
            log.error("Crawl failed: %s", type(failure).__name__)
        await self._work.finish(self._holder, target_id)
        if self._problem is not None and not self._halted:
            self._problem = None
            await self._work.set_problem(None)

    # -- leaving -----------------------------------------------------------------

    async def _leave(self) -> None:
        self._leaving = True  # the visits stop beating and record nothing more
        visits = list(self._visits.values())
        now = self._now()
        for visit in visits:
            # Before the cancel, so that nothing the crawl writes while it ends counts.
            await self._work.give_back(self._holder, visit.target_id, now)
        await asyncio.gather(*(self._stop(visit) for visit in visits))
        tasks = [v.task for v in visits if v.task is not None]
        if tasks:
            await asyncio.wait(tasks)
