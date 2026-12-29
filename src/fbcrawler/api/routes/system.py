"""Settings, where the data lives and the browser to use."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime

from fastapi import APIRouter, Response
from sqlalchemy.engine import make_url

from fbcrawler.api.operations import OperationBusyError, Outcome
from fbcrawler.api.routes.deps import Svc
from fbcrawler.api.schemas import (
    ApiError,
    BrowserOut,
    BrowsersOut,
    BrowserTestBody,
    DiskOut,
    Operation,
    OperationStatus,
    SystemOut,
    SystemUpdate,
)
from fbcrawler.api.services import Services
from fbcrawler.core.adapters.browser.installed import find_browsers, supported_version, try_browser
from fbcrawler.core.adapters.disk import free_bytes, open_folder, total_bytes, used_bytes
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
        data_dir=str(services.paths.base),
        database_kind=url.get_backend_name(),
        database_path=url.database,
    )


@router.get("/system", response_model=SystemOut)
async def get_system(services: Svc) -> SystemOut:
    return _system_out(services, services.settings.load())


@router.put("/system", response_model=SystemOut)
async def put_system(body: SystemUpdate, services: Svc) -> SystemOut:
    current = services.settings.load()
    browser = (body.browser_path or "").strip() or None
    if browser != current.browser_path:
        # Groups that only wait do not block: a queue halted by a bad browser needs this change.
        crawling = services.queue.snapshot().current is not None
        if crawling or services.operations.busy_keys() - {BROWSER_TEST}:
            raise ApiError(
                409,
                "BROWSER_IN_USE",
                "Đang crawl hoặc đang dùng session; hãy chờ xong hoặc dừng rồi mới đổi trình duyệt",
            )
        # Another browser may not hold the logins: every session must be checked again. This
        # goes first, so that a failure never leaves READY next to a browser nobody checked.
        await services.accounts.reset_all()
    # Read again: a browser test may have ended, and saved its path, during the reset.
    current = services.settings.load()
    updated = replace(
        current,
        browser_path=browser,
        headed_crawl=body.headed_crawl,
        log_days=body.log_days if body.log_days is not None else current.log_days,
    )
    services.settings.save(updated)
    prune_logs(services.paths.logs, updated.log_days, datetime.now().astimezone())
    return _system_out(services, updated)


@router.get("/system/disk", response_model=DiskOut)
async def get_disk(services: Svc) -> DiskOut:
    base = services.paths.base
    return DiskOut(
        free_bytes=await asyncio.to_thread(free_bytes, base),
        total_bytes=await asyncio.to_thread(total_bytes, base),
        used_bytes=await asyncio.to_thread(used_bytes, base),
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
        # Setup counts the browser as checked only for the path that opened.
        services.settings.save(replace(services.settings.load(), tested_browser=body.path))
        return Outcome(OperationStatus.DONE, note)

    try:
        return services.operations.start("browser-test", BROWSER_TEST, None, work)
    except OperationBusyError:
        raise ApiError(409, "BROWSER_TEST_BUSY", "Đang mở thử một trình duyệt khác") from None
