"""The `fbcrawler-worker` program: takes the worker lock, serves requests, leaves.

It has no console, so it prints nothing: the app learns what went wrong from
`worker-failure.txt` and from the database. It never upgrades or moves the database and never
calls `SessionService.start`; both belong to the app. Logs name the kind of an error only.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import platform
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import NoReturn, Protocol
from uuid import UUID

from fbcrawler.api import cli
from fbcrawler.core.adapters.browser.process import kill_orphans
from fbcrawler.core.adapters.browser.profile_lock import ProfileLock, SessionBusyError
from fbcrawler.core.adapters.browser.runtime import BrowserRuntime
from fbcrawler.core.adapters.browser.usage import BrowserUsage
from fbcrawler.core.adapters.database.accounts import AccountRepository
from fbcrawler.core.adapters.database.content import ContentRepository
from fbcrawler.core.adapters.database.engine import (
    DatabaseOpenError,
    SchemaMismatchError,
    SessionFactory,
    UnsupportedDatabaseError,
    open_current,
)
from fbcrawler.core.adapters.database.profiles import ProfileRepository
from fbcrawler.core.adapters.database.runs import RunRepository
from fbcrawler.core.adapters.database.targets import TargetRepository
from fbcrawler.core.adapters.database.work import WorkRepository
from fbcrawler.core.adapters.session_store import SessionStore
from fbcrawler.core.adapters.worker_process import (
    WorkerLock,
    clear_failure,
    must_leave,
    note_failure,
)
from fbcrawler.core.application.crawl import GroupCrawler
from fbcrawler.core.application.sessions import SessionService
from fbcrawler.core.application.worker import Worker
from fbcrawler.core.config.logs import WORKER_LOG, start_logging, stop_logging
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.config.settings import AppSettings, SettingsError, SettingsStore
from fbcrawler.desktop.app import check_data

log = logging.getLogger(__name__)

LOCK_WAIT_SECONDS = 2


class _ArgumentError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    """Errors become an exception: without a console argparse would exit silently."""

    def error(self, message: str) -> NoReturn:
        raise _ArgumentError(message)


def _parser() -> _Parser:
    parser = _Parser(prog="fbcrawler-worker", add_help=False)
    parser.add_argument("--data")
    parser.add_argument("--scheduled", action="store_true")
    return parser


class Engine(Protocol):
    async def run(self) -> None: ...


def _build_engine(
    paths: Paths, settings: SettingsStore, database: SessionFactory, leave: Callable[[], bool]
) -> Engine:
    """Make the engine with its repositories; tests replace this."""
    store = SessionStore(paths)
    accounts = AccountRepository(database, platform.node() or "local")
    targets = TargetRepository(database)
    profiles = ProfileRepository(database)
    runs = RunRepository(database)
    content = ContentRepository(database)
    runtime = BrowserRuntime(paths, browser_path=lambda: settings.load().browser_path)
    sessions = SessionService(paths, runtime, store, accounts, targets)  # never `start`ed here
    crawler = GroupCrawler(runtime, sessions, targets, content, runs)

    async def profile_dir(target_id: UUID) -> Path | None:
        target = await targets.get(target_id)
        if target is None or target.session_id is None:
            return None
        stored = store.get(target.session_id)
        return None if stored is None else store.folder(stored.id) / stored.browser_dir

    def session_free(session_id: UUID) -> bool:
        lock = ProfileLock(paths, session_id)
        try:
            lock.acquire()
        except SessionBusyError:
            return False
        lock.release()
        return True

    return Worker(
        WorkRepository(database),
        runs,
        crawler,
        settings,
        profile_dir,
        profiles.limits_of,
        session_free,
        leave,
        usage=BrowserUsage,
    )


def run(argv: Sequence[str]) -> int:
    """Serve requests until none is left; returns the exit code (0 also when nothing was done)."""
    try:
        args = _parser().parse_args(list(argv))
    except _ArgumentError:
        return 1
    data = cli.data_folder(args.data)
    try:
        check_data(data)
    except cli.StartError:
        return 1
    paths = Paths.create(data)
    if must_leave(paths, time.time()):
        return 0
    lock = WorkerLock(paths)
    if not lock.acquire(wait=LOCK_WAIT_SECONDS):
        return 0  # another worker serves this folder
    try:
        return _run_locked(paths, lock, args.scheduled)
    finally:
        lock.release()


def _run_locked(paths: Paths, lock: WorkerLock, by_task: bool) -> int:
    store = SettingsStore(paths)
    handler = start_logging(paths.logs, store.default().log_days, WORKER_LOG)
    try:
        try:
            settings = store.load()
            database = open_current(settings.database_url)
        except SchemaMismatchError:
            return 0  # another version: opening the app fixes it, so there is nothing to tell
        except (SettingsError, DatabaseOpenError, UnsupportedDatabaseError) as error:
            note_failure(paths, str(error))
            return 1
        except Exception as error:  # noqa: BLE001 - the kind is enough, the text may be long
            log.error("Open failed: %s", type(error).__name__)
            note_failure(
                paths, f"Tiến trình chạy ngầm không mở được dữ liệu ({type(error).__name__})"
            )
            return 1
        try:
            clear_failure(paths)
            return asyncio.run(_serve(paths, lock, settings, database, by_task))
        except KeyboardInterrupt:
            return 0
        except Exception as error:  # noqa: BLE001
            log.error("Worker failed: %s", type(error).__name__)
            note_failure(paths, f"Tiến trình chạy ngầm gặp lỗi ({type(error).__name__})")
            return 1
        finally:
            bind = database.kw.get("bind")
            if bind is not None:
                bind.dispose()
    finally:
        stop_logging(handler)


async def _serve(
    paths: Paths, lock: WorkerLock, settings: AppSettings, database: SessionFactory, by_task: bool
) -> int:
    del settings  # the engine reads the settings again at every use
    work = WorkRepository(database)
    await work.seen(datetime.now(UTC), by_task=by_task)
    await asyncio.to_thread(kill_orphans, paths)

    def leave() -> bool:
        return must_leave(paths, time.time())

    engine = _build_engine(paths, SettingsStore(paths), database, leave)
    return await _loop(engine, work, lock, leave)


async def _loop(
    engine: Engine, work: WorkRepository, lock: WorkerLock, leave: Callable[[], bool]
) -> int:
    """Serve; before leaving look again, so that a request made meanwhile is not lost."""
    while True:
        await engine.run()
        lock.release()  # from here the app may start another worker
        if leave() or not await work.needs_worker(datetime.now(UTC)):
            return 0
        if not lock.acquire():
            return 0  # another worker took over


def main() -> int:
    import sys

    return run(sys.argv[1:])
