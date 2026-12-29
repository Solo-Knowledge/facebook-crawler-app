"""Settings, where the data lives and the browser to use."""

from __future__ import annotations

import asyncio
from dataclasses import replace

from fastapi import APIRouter
from sqlalchemy.engine import make_url

from fbcrawler.api.operations import OperationBusyError, Outcome
from fbcrawler.api.routes.deps import Svc
from fbcrawler.api.schemas import (
    ApiError,
    BrowserOut,
    BrowsersOut,
    BrowserTestBody,
    LimitsBody,
    Operation,
    OperationStatus,
    SystemOut,
    SystemUpdate,
)
from fbcrawler.api.services import Services
from fbcrawler.core.adapters.browser.installed import find_browsers, supported_version, try_browser
from fbcrawler.core.config.settings import AppSettings, CrawlLimits

router = APIRouter()

BROWSER_TEST = "browser-test"


def _system_out(services: Services, settings: AppSettings) -> SystemOut:
    url = make_url(settings.database_url)
    return SystemOut(
        browser_path=settings.browser_path,
        headed_crawl=settings.headed_crawl,
        limits=LimitsBody(**vars(settings.limits)),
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
    updated = replace(
        current,
        browser_path=browser,
        headed_crawl=body.headed_crawl,
        limits=CrawlLimits(**body.limits.model_dump()),
    )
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
    services.settings.save(updated)
    return _system_out(services, updated)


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
        return Outcome(OperationStatus.DONE, await try_browser(body.path))

    try:
        return services.operations.start("browser-test", BROWSER_TEST, None, work)
    except OperationBusyError:
        raise ApiError(409, "BROWSER_TEST_BUSY", "Đang mở thử một trình duyệt khác") from None
