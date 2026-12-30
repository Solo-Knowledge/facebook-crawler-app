"""The services of one running app, built once from the data folder."""

from __future__ import annotations

import platform
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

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
from fbcrawler.core.adapters.session_store import SessionStore
from fbcrawler.core.application.crawl import GroupCrawler
from fbcrawler.core.application.queue import CrawlQueue
from fbcrawler.core.application.sessions import SessionService
from fbcrawler.core.application.worker import Crawler
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.config.settings import SettingsStore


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
    queue: CrawlQueue
    operations: OperationManager
    database_problem: str | None = None  # why a planned move of the data did not happen

    async def start(self) -> None:
        """Close what a crash left open, then bring the sessions in line with the disk.

        Only the process that holds `app.lock` may call this: it ends every unfinished run.
        """
        await self.profiles.ensure_default(self.settings.load().limits)
        await self.runs.interrupt_unfinished()
        await self.sessions.start()

    async def close(self) -> None:
        await self.operations.cancel_all()
        await self.queue.close()
        bind = self.database.kw.get("bind")
        if bind is not None:
            bind.dispose()


def build_services(paths: Paths, crawler: Crawler | None = None) -> Services:
    """Open the database and make the services; `crawler` is replaced only by tests.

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

    async def profile_dir(target_id: UUID) -> Path | None:
        target = await targets.get(target_id)
        if target is None or target.session_id is None:
            return None
        stored = store.get(target.session_id)
        return None if stored is None else store.folder(stored.id) / stored.browser_dir

    queue = CrawlQueue(
        crawler or GroupCrawler(runtime, sessions, targets, content, runs),
        settings,
        profile_dir,
        profiles.limits_of,
    )
    return Services(
        paths, settings, database, store, accounts, targets, profiles, runs, content, reports,
        runtime, sessions, queue, OperationManager(), database_problem,
    )  # fmt: skip
