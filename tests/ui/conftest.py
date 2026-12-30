"""UI fixtures: the real app on a real port in a thread, a crawler that never opens Facebook,
and a headless Chromium pointed at it."""

from __future__ import annotations

import asyncio
import socket
import threading
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import uvicorn
from playwright.async_api import Page, async_playwright

from fbcrawler.api.app import create_app
from fbcrawler.api.services import Services, build_services
from fbcrawler.api.web_build import ensure_web_built
from fbcrawler.core.adapters.windows_task import TaskState
from fbcrawler.core.application.crawl import CrawlProgress
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.config.settings import AppSettings, CrawlLimits
from fbcrawler.core.domain.groups import GroupInfo
from fbcrawler.core.domain.observations import (
    ActorDraft,
    AttachmentDraft,
    CommentDraft,
    Observation,
    PostDraft,
)
from fbcrawler.core.domain.results import RunResult
from tests.support.task import FakeTask
from tests.support.worker import InProcessStarter

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "ui-test-token-0123456789abcdef"
XSS = "<img src=x onerror=window.hacked=1>"
WHEN = datetime(2026, 12, 29, 6, 40, tzinfo=UTC)


class DrivenCrawler:
    """Reports progress, then holds until the test releases the group or the crawl is stopped."""

    def __init__(self) -> None:
        self.started: list[UUID] = []
        self.cancels = 0
        self._released: set[UUID] = set()
        self.progress = CrawlProgress("FEED", 32, 50, 30, 2, 0, 0, 0, 0)

    def release(self, target_id: UUID) -> None:
        self._released.add(target_id)

    async def crawl(
        self,
        target_id: UUID,
        limits: CrawlLimits,
        headed: bool,
        on_progress: Callable[[UUID, CrawlProgress], None],
    ) -> UUID:
        self.started.append(target_id)
        run_id = uuid4()
        on_progress(run_id, self.progress)
        try:
            while target_id not in self._released:
                await asyncio.sleep(0.02)
        except asyncio.CancelledError:
            self.cancels += 1
            raise
        return run_id


@dataclass
class LiveApp:
    page: Page
    services: Services
    crawler: DrivenCrawler
    base: str
    server: uvicorn.Server
    thread: threading.Thread
    errors: list[str] = field(default_factory=list)

    def set_browser(self, path: str | None) -> None:
        settings = self.services.settings.load()
        self.services.settings.save(AppSettings(**{**settings.__dict__, "browser_path": path}))

    def make_session(self, account_id: str = "100") -> UUID:
        folder = self.services.paths.staging / str(uuid4())
        folder.mkdir(parents=True)
        return self.services.store.adopt(account_id, folder).id

    async def add_group(
        self, session_id: UUID, external_id: str = "123", name: str = "Việc làm IT Hà Nội"
    ) -> UUID:
        url = f"https://www.facebook.com/groups/{external_id}/"
        await self.services.targets.add([GroupInfo(external_id, name, url)], session_id)
        return next(
            t.id for t in await self.services.targets.list() if t.external_id == external_id
        )

    async def seed_run(self, target_id: UUID, session_name: str = "session-01") -> UUID:
        """A finished run of three posts: one with a comment and its reply, one that holds
        markup, one cut short; plus a comment step that stopped at its limit."""
        target = await self.services.targets.get(target_id)
        assert target is not None
        runs, content = self.services.runs, self.services.content
        run_id = await runs.start(target_id, uuid4(), {}, session_name=session_name)
        feed = await runs.start_step(run_id, "DISCOVER")
        author = ActorDraft("name:Người A", name="Người A")
        reply = CommentDraft(
            "c2", "EXACT", "c1", ActorDraft("name:Người C", name="Người C"),
            content="Câu trả lời của người C", published_at=WHEN, published_at_raw="1 giờ",
        )  # fmt: skip
        root = CommentDraft(
            "c1", "EXACT", None, ActorDraft("name:Người B", name="Người B"),
            content="Bình luận gốc của người B", published_at=WHEN, published_at_raw="2 giờ",
            replies=(reply,),
        )  # fmt: skip
        photo = AttachmentDraft("photo:1", "EXACT", kind="photo")
        drafts = [
            ("p1", "Tuyển lập trình viên Python", (root,), (photo,), False),
            ("p2", XSS, (), (), False),
            ("p3", "Bài dài bị cắt", (), (), True),
        ]
        for external_id, text, comments, attachments, truncated in drafts:
            draft = PostDraft(
                external_id,
                f"https://www.facebook.com/groups/{target.external_id}/posts/{external_id}/",
                author,
                text,
                WHEN,
                "13:40 hôm nay",
                "EXACT",
                comments,
                attachments,
            )
            observation = Observation(
                "COMPLETE", "COMPLETE", None, None, {"is_truncated": True} if truncated else {}
            )
            await content.ingest_post(feed, target.group_id, draft, observation)
        counts = {
            "posts": 3, "new": 3, "changed": 0, "unchanged": 0,
            "unreadable_posts": 2, "truncated_posts": 1, "scrolls": 4,
        }  # fmt: skip
        await runs.finish_step(feed, RunResult.FIRST, "POST_BUDGET", counts)
        step = await runs.start_step(run_id, "COMMENTS")
        await runs.finish_step(
            step,
            RunResult.PARTIAL,
            "COMMENT_BUDGET",
            {"comment_posts_total": 1, "comment_posts_done": 1, "comments": 2, "capped_posts": 1},
        )
        await runs.finish(run_id)
        return run_id

    async def request(self, target_ids: list[UUID]) -> None:
        """Ask for groups as "Chạy ngay" does; the app's watch starts the worker."""
        await self.services.work.request(target_ids, datetime.now(UTC))

    def stop_server(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)

    async def open(self) -> None:
        await self.page.goto(f"{self.base}/open?token={TOKEN}")
        await self.page.wait_for_selector("nav")


@pytest.fixture(scope="session")
def web_dist() -> Path:
    """Build web/dist when it is missing or older than its sources."""
    return ensure_web_built(ROOT)


@pytest.fixture
async def app_page(tmp_path: Path, web_dist: Path) -> AsyncIterator[LiveApp]:
    crawler = DrivenCrawler()
    starter = InProcessStarter(crawler)
    services = build_services(Paths.create(tmp_path / "data"), starter)
    starter.attach(services)
    services.task = FakeTask(TaskState.UNSUPPORTED)  # a test that needs a task replaces it
    # Requests made by a test go straight to the database: the watch starts the worker soon.
    services.watch_seconds = 0.05
    services.restart_seconds = 0.5
    settings = services.settings.load()
    services.settings.save(
        AppSettings(**{**settings.__dict__, "browser_path": "/opt/browser/chrome"})
    )
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    config = uvicorn.Config(
        create_app(services, TOKEN, web_dist), log_config=None, access_log=False, lifespan="on"
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started and time.monotonic() < deadline:
        await asyncio.sleep(0.02)
    assert server.started, "the app server did not start"
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chromium", headless=True)
        try:
            page = await browser.new_page(viewport={"width": 1280, "height": 800})
            page.set_default_timeout(6000)
            live = LiveApp(page, services, crawler, f"http://127.0.0.1:{port}", server, thread)
            page.on(
                "console",
                lambda m: live.errors.append(m.text) if m.type == "error" else None,
            )
            page.on("pageerror", lambda e: live.errors.append(str(e)))
            await live.open()
            # Most tests start on the groups; the landing test opens the app again.
            await page.evaluate("location.hash = '#/nhom'")
            yield live
        finally:
            await browser.close()
            live_server_stop(server, thread)
            sock.close()


def live_server_stop(server: uvicorn.Server, thread: threading.Thread) -> None:
    server.should_exit = True
    thread.join(timeout=10)
