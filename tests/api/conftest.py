"""API fixtures: real services on a throwaway SQLite file and a crawler that never opens a browser."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI

from fbcrawler.api.app import create_app
from fbcrawler.api.security import cookie_name
from fbcrawler.api.services import Services, build_services
from fbcrawler.core.application.crawl import CrawlProgress
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.config.settings import AppSettings, CrawlLimits, SettingsStore
from tests.support.task import FakeTask
from tests.support.worker import InProcessStarter

PORT = 8123
BASE = f"http://127.0.0.1:{PORT}"
TOKEN = "test-token-0123456789abcdef"
PROGRESS = CrawlProgress("FEED", 3, 50, 2, 1, 0, 0, 0, 0)


class FakeCrawler:
    def __init__(self) -> None:
        self.started: list[UUID] = []
        self.cancels = 0
        self.gates: dict[UUID, asyncio.Event] = {}
        self.failures: list[Exception] = []  # raised by the next crawls, one each

    def hold(self, target_id: UUID) -> asyncio.Event:
        return self.gates.setdefault(target_id, asyncio.Event())

    async def crawl(
        self,
        target_id: UUID,
        limits: CrawlLimits,
        headed: bool,
        on_progress: Callable[[UUID, CrawlProgress], None],
    ) -> UUID:
        self.started.append(target_id)
        if self.failures:
            raise self.failures.pop(0)
        run_id = uuid4()
        on_progress(run_id, PROGRESS)
        if target_id in self.gates:
            try:
                await self.gates[target_id].wait()
            except asyncio.CancelledError:
                self.cancels += 1
                raise
        return run_id


async def until(condition: Callable[[], Awaitable[bool]], timeout: float = 5) -> None:
    """Wait for the in-process worker to get somewhere."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not await condition():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not reached")
        await asyncio.sleep(0.01)


@dataclass
class Env:
    services: Services
    crawler: FakeCrawler
    client: httpx.AsyncClient  # signed in
    anonymous: httpx.AsyncClient  # without the cookie
    app: FastAPI
    starter: InProcessStarter

    async def queue(self) -> dict[str, Any]:
        body: dict[str, Any] = (await self.client.get("/api/queue")).json()
        return body

    async def until_running(self, target_id: UUID) -> None:
        """Wait until the group runs and its first progress is written."""

        async def running() -> bool:
            return any(
                r["target_id"] == str(target_id) and r["progress"] is not None
                for r in (await self.queue())["running"]
            )

        await until(running)

    async def until_idle(self) -> None:
        async def idle() -> bool:
            queue = await self.queue()
            return not queue["running"] and not queue["waiting"]

        await until(idle)

    def set_max_browsers(self, count: int) -> None:
        settings = self.services.settings.load()
        self.services.settings.save(AppSettings(**{**settings.__dict__, "max_browsers": count}))

    def set_browser(self, path: str | None) -> None:
        settings = self.services.settings.load()
        self.services.settings.save(AppSettings(**{**settings.__dict__, "browser_path": path}))

    def set_tested(self, path: str | None) -> None:
        settings = self.services.settings.load()
        self.services.settings.save(AppSettings(**{**settings.__dict__, "tested_browser": path}))

    def make_session(self, account_id: str = "100") -> UUID:
        folder = self.services.paths.staging / str(uuid4())
        folder.mkdir(parents=True)
        return self.services.store.adopt(account_id, folder).id


@pytest.fixture
def web_dir() -> Path | None:
    """The folder the app serves at `/`; a test module may replace this fixture."""
    return None


@pytest.fixture
async def env(tmp_path: Path, web_dir: Path | None) -> AsyncIterator[Env]:
    crawler = FakeCrawler()
    starter = InProcessStarter(crawler)
    services = build_services(Paths.create(tmp_path / "data"), starter)
    starter.attach(services)
    services.task = FakeTask()
    services.watch_seconds = 0.05  # a test that needs the watch sets `restart_seconds`
    SettingsStore(services.paths).save(
        AppSettings(services.settings.load().database_url, browser_path="/opt/browser/chrome")
    )
    app = create_app(services, TOKEN, web_dir)
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=transport, base_url=BASE, cookies={cookie_name(PORT): TOKEN}
        ) as client,
        httpx.AsyncClient(transport=transport, base_url=BASE) as anonymous,
    ):
        yield Env(services, crawler, client, anonymous, app, starter)
