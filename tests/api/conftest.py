"""API fixtures: real services on a throwaway SQLite file and a crawler that never opens a browser."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path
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

PORT = 8123
BASE = f"http://127.0.0.1:{PORT}"
TOKEN = "test-token-0123456789abcdef"
PROGRESS = CrawlProgress("FEED", 3, 50, 2, 1, 0, 0, 0, 0)


class FakeCrawler:
    def __init__(self) -> None:
        self.started: list[UUID] = []
        self.cancels = 0
        self.gates: dict[UUID, asyncio.Event] = {}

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
        run_id = uuid4()
        on_progress(run_id, PROGRESS)
        if target_id in self.gates:
            try:
                await self.gates[target_id].wait()
            except asyncio.CancelledError:
                self.cancels += 1
                raise
        return run_id


@dataclass
class Env:
    services: Services
    crawler: FakeCrawler
    client: httpx.AsyncClient  # signed in
    anonymous: httpx.AsyncClient  # without the cookie
    app: FastAPI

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
    services = build_services(Paths.create(tmp_path / "data"), crawler=crawler)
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
        yield Env(services, crawler, client, anonymous, app)
