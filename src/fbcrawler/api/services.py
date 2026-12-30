"""The services of one running app, built once from the data folder.

The app no longer crawls: it writes requests into the database and makes sure a background
worker runs to serve them (`WorkerStarter`).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import platform
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

from fbcrawler.api.operations import OperationManager
from fbcrawler.core.adapters.browser.runtime import BrowserRuntime
from fbcrawler.core.adapters.database.accounts import AccountRepository
from fbcrawler.core.adapters.database.content import ContentRepository
from fbcrawler.core.adapters.database.engine import SessionFactory
from fbcrawler.core.adapters.database.location import open_configured
from fbcrawler.core.adapters.database.profiles import ProfileRepository
from fbcrawler.core.adapters.database.reports import ReportRepository
from fbcrawler.core.adapters.database.runs import RunRepository
from fbcrawler.core.adapters.database.targets import TargetRepository
from fbcrawler.core.adapters.database.work import WorkRepository
from fbcrawler.core.adapters.session_store import SessionStore
from fbcrawler.core.adapters.windows_task import Task, WindowsTask
from fbcrawler.core.adapters.worker_process import ProcessStarter, WorkerStarter
from fbcrawler.core.application.sessions import SessionService
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.config.settings import SettingsStore

log = logging.getLogger(__name__)

WATCH_SECONDS = 5.0  # how often the app looks for requests nobody serves
RESTART_SECONDS = 30.0  # the least time between two starts of the worker by the watch


@dataclass
class Services:
    paths: Paths
    settings: SettingsStore
    database: SessionFactory
    store: SessionStore
    accounts: AccountRepository
    targets: TargetRepository
    profiles: ProfileRepository
    runs: RunRepository
    content: ContentRepository
    reports: ReportRepository
    runtime: BrowserRuntime
    sessions: SessionService
    work: WorkRepository
    starter: WorkerStarter
    operations: OperationManager
    task: Task
    database_problem: str | None = None  # why a planned move of the data did not happen
    watch_seconds: float = WATCH_SECONDS
    restart_seconds: float = RESTART_SECONDS
    _watch: asyncio.Task[None] | None = field(default=None, repr=False)
    _started_at: float | None = field(default=None, repr=False)  # monotonic, last worker start

    async def start(self) -> None:
        """Close what a dead worker or an old app left open, then bring the sessions in line
        with the disk, and keep watching for requests nobody serves.

        Only the process that holds `app.lock` may call this. A visit whose hold is alive is
        left alone: it belongs to a worker that still runs.
        """
        await self.profiles.ensure_default(self.settings.load().limits)
        await self.work.expire(datetime.now(UTC))
        await self.sessions.start()
        if self._watch is None or self._watch.done():
            self._watch = asyncio.get_running_loop().create_task(self._watching())

    def wake_worker(self) -> None:
        """Make sure a worker runs now. Raises WorkerStartError; the requests stay."""
        self._started_at = time.monotonic()
        self.starter.ensure()

    async def _watching(self) -> None:
        while True:
            await asyncio.sleep(self.watch_seconds)
            try:
                if not await self.work.needs_worker(datetime.now(UTC)):
                    continue
                last = self._started_at
                if last is not None and time.monotonic() - last < self.restart_seconds:
                    continue
                self.wake_worker()
            except Exception as error:  # noqa: BLE001 - the watch must outlive one bad look
                log.warning("Worker watch failed: %s", type(error).__name__)

    async def close(self) -> None:
        """End what the app itself does; a visit of the worker goes on."""
        watch, self._watch = self._watch, None
        if watch is not None:
            watch.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watch
        await self.operations.cancel_all()
        await self.starter.close()
        bind = self.database.kw.get("bind")
        if bind is not None:
            bind.dispose()


def build_services(paths: Paths, starter: WorkerStarter | None = None) -> Services:
    """Open the database and make the services; `starter` is replaced only by tests.

    Raises SettingsError, DatabaseOpenError, UnsupportedDatabaseError, SchemaMismatchError or UpgradeError.
    """
    paths.base.mkdir(parents=True, exist_ok=True)
    settings = SettingsStore(paths)
    database, database_problem = open_configured(settings)
    store = SessionStore(paths)
    accounts = AccountRepository(database, platform.node() or "local")
    targets = TargetRepository(database)
    profiles = ProfileRepository(database)
    runs = RunRepository(database)
    content = ContentRepository(database)
    reports = ReportRepository(database)
    runtime = BrowserRuntime(paths, browser_path=lambda: settings.load().browser_path)
    sessions = SessionService(paths, runtime, store, accounts, targets)
    return Services(
        paths, settings, database, store, accounts, targets, profiles, runs, content, reports,
        runtime, sessions, WorkRepository(database), starter or ProcessStarter(paths),
        OperationManager(), WindowsTask(paths), database_problem,
    )  # fmt: skip
