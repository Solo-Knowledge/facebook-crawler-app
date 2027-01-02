"""Settings, where the data lives and the browser to use."""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import replace
from datetime import UTC, datetime

from fastapi import APIRouter, Response
from sqlalchemy.engine import make_url

from fbcrawler.api.operations import OperationBusyError, Outcome
from fbcrawler.api.routes.deps import Svc
from fbcrawler.api.schemas import (
    ApiError,
    BrowserOut,
    BrowsersOut,
    BrowserTestBody,
    DatabaseMoveBody,
    DiskOut,
    Operation,
    OperationStatus,
    SystemOut,
    SystemUpdate,
)
from fbcrawler.api.services import Services
from fbcrawler.core.adapters.browser.installed import find_browsers, supported_version, try_browser
from fbcrawler.core.adapters.database.location import (
    DatabaseExistsError,
    LocationError,
    database_file,
    database_size,
    plan_move,
)
from fbcrawler.core.adapters.disk import free_bytes, open_folder, total_bytes, used_bytes
from fbcrawler.core.adapters.worker_process import WorkerStartError
from fbcrawler.core.application.worker import BROWSER_FAILED
from fbcrawler.core.config.logs import prune_logs
from fbcrawler.core.config.settings import AppSettings

router = APIRouter()

BROWSER_TEST = "browser-test"


def _system_out(services: Services, settings: AppSettings) -> SystemOut:
    url = make_url(settings.database_url)
    return SystemOut(
        browser_path=settings.browser_path,
        headed_crawl=settings.headed_crawl,
        log_days=settings.log_days,
        max_browsers=settings.max_browsers,
        data_dir=str(services.paths.base),
        database_kind=url.get_backend_name(),
        database_path=url.database,
        next_database_path=settings.next_database,
        database_problem=services.database_problem,
    )


async def _forget_logins(services: Services) -> None:
    """Get ready for another browser. Raises ApiError while the current one is in use."""
    # Groups that only wait do not block: a worker halted by a bad browser needs this change.
    crawling = bool((await services.work.snapshot(datetime.now(UTC))).running)
    if crawling or services.operations.busy_keys() - {BROWSER_TEST}:
        raise ApiError(
            409,
            "BROWSER_IN_USE",
            "Đang crawl hoặc đang dùng session; hãy chờ xong hoặc dừng rồi mới đổi trình duyệt",
        )
    # Another browser may not hold the logins: every session must be checked again. This
    # goes first, so that a failure never leaves READY next to a browser nobody checked.
    await services.accounts.reset_all()


async def _browser_changed(services: Services) -> None:
    """Another browser may work: groups held back by the old one go on without another press."""
    work = services.work
    problem = (await work.snapshot(datetime.now(UTC))).problem
    if problem is None or problem.code != BROWSER_FAILED:
        return
    await work.set_problem(None)
    if await work.needs_worker(datetime.now(UTC)):
        with contextlib.suppress(WorkerStartError):  # the watch tries again
            services.wake_worker()


@router.get("/system", response_model=SystemOut)
async def get_system(services: Svc) -> SystemOut:
    return _system_out(services, services.settings.load())


@router.put("/system", response_model=SystemOut)
async def put_system(body: SystemUpdate, services: Svc) -> SystemOut:
    current = services.settings.load()
    browser = (body.browser_path or "").strip() or None
    changed = browser != current.browser_path
    if changed:
        await _forget_logins(services)
    # Read again: a browser test may have ended, and saved its path, during the reset.
    current = services.settings.load()
    updated = replace(
        current,
        browser_path=browser,
        headed_crawl=body.headed_crawl,
        log_days=body.log_days if body.log_days is not None else current.log_days,
        max_browsers=body.max_browsers if body.max_browsers is not None else current.max_browsers,
    )
    services.settings.save(updated)
    if changed and browser is not None:
        await _browser_changed(services)
    prune_logs(services.paths.logs, updated.log_days, datetime.now().astimezone())
    return _system_out(services, updated)


@router.put("/system/database", response_model=SystemOut)
async def put_database(body: DatabaseMoveBody, services: Svc) -> SystemOut:
    """Plan the move of the data file; the next start does it."""
    try:
        target = await asyncio.to_thread(
            plan_move, services.paths, services.settings.load(), body.folder, body.use_existing
        )
    except DatabaseExistsError as error:
        raise ApiError(409, "DATABASE_EXISTS", str(error)) from None
    except LocationError as error:
        raise ApiError(409, "BAD_DATA_FOLDER", str(error)) from None
    updated = replace(
        services.settings.load(),
        next_database=str(target),
        next_database_exists=body.use_existing,
    )
    services.settings.save(updated)
    services.database_problem = None
    return _system_out(services, updated)


@router.delete("/system/database", response_model=SystemOut)
async def cancel_database_move(services: Svc) -> SystemOut:
    updated = replace(services.settings.load(), next_database=None, next_database_exists=False)
    services.settings.save(updated)
    return _system_out(services, updated)


@router.get("/system/disk", response_model=DiskOut)
async def get_disk(services: Svc) -> DiskOut:
    base = services.paths.base
    used = await asyncio.to_thread(used_bytes, base)
    file = database_file(services.settings.load().database_url)
    if file is not None and not file.is_relative_to(base):
        used += await asyncio.to_thread(database_size, file)
    return DiskOut(
        free_bytes=await asyncio.to_thread(free_bytes, base),
        total_bytes=await asyncio.to_thread(total_bytes, base),
        used_bytes=used,
    )


@router.post("/system/open-logs", status_code=204)
async def open_logs(services: Svc) -> Response:
    folder = services.paths.logs
    try:
        folder.mkdir(parents=True, exist_ok=True)
        open_folder(folder)
    except OSError:
        raise ApiError(409, "OPEN_FAILED", "Không mở được thư mục nhật ký") from None
    return Response(status_code=204)


@router.get("/browsers", response_model=BrowsersOut)
async def list_browsers() -> BrowsersOut:
    found = await asyncio.to_thread(find_browsers)
    return BrowsersOut(
        supported_version=supported_version(),
        browsers=[BrowserOut(name=b.name, path=b.path, version=b.version) for b in found],
    )


@router.post("/browsers/test", response_model=Operation)
async def test_browser(body: BrowserTestBody, services: Svc) -> Operation:
    async def work() -> Outcome:
        note = await try_browser(body.path)
        # A browser that works is also the one to use: no second step to forget.
        if services.settings.load().browser_path != body.path:
            try:
                await _forget_logins(services)
            except ApiError as error:
                return Outcome(OperationStatus.FAILED, f"{note}, nhưng chưa lưu: {error.message}")
        # Setup counts the browser as checked only for the path that opened.
        before = services.settings.load().browser_path
        services.settings.save(
            replace(services.settings.load(), browser_path=body.path, tested_browser=body.path)
        )
        if before != body.path:
            await _browser_changed(services)
        return Outcome(OperationStatus.DONE, note)

    try:
        return services.operations.start("browser-test", BROWSER_TEST, None, work)
    except OperationBusyError:
        raise ApiError(409, "BROWSER_TEST_BUSY", "Đang mở thử một trình duyệt khác") from None
