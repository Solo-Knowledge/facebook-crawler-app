"""Crawling one group against a fake Facebook and a real SQLite file."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import func, select

from fbcrawler.core.adapters.browser.installed import BrowserLaunchError
from fbcrawler.core.adapters.browser.profile_lock import ProfileLock, SessionBusyError
from fbcrawler.core.adapters.browser.runtime import BrowserRuntime
from fbcrawler.core.adapters.database.content import ContentRepository
from fbcrawler.core.adapters.database.models import Comment, Post
from fbcrawler.core.adapters.database.runs import RunRepository, RunView, StepView
from fbcrawler.core.adapters.database.targets import Target
from fbcrawler.core.adapters.database.unit import write_guard
from fbcrawler.core.adapters.database.work import HoldLostError
from fbcrawler.core.application import crawl as crawl_module
from fbcrawler.core.application.crawl import CrawlProgress, GroupCrawler
from fbcrawler.core.config.settings import CrawlLimits
from fbcrawler.core.domain.groups import GroupInfo
from fbcrawler.core.domain.profiles import BrowserRef
from fbcrawler.core.domain.results import RunResult
from tests.browser.test_session_service import ACCOUNT_ID, Env, build, signs_in
from tests.support import comments, feed
from tests.support.site import FIRST, HOME, Site

LIMITS = CrawlLimits()
# Only tells a run that ends from one that hangs; a Windows CI machine can need over 20 seconds.
ENDS_WITHIN = 90


@dataclass
class World:
    env: Env
    crawler: GroupCrawler
    content: ContentRepository
    runs: RunRepository
    target: Target
    session_id: UUID
    progress: list[CrawlProgress] = field(default_factory=list)

    async def crawl(self, limits: CrawlLimits = LIMITS) -> RunView:
        run_id = await self.crawler.crawl(
            self.target.id, limits, False, lambda _run, step: self.progress.append(step)
        )
        view = await self.runs.get(run_id)
        assert view is not None
        return view

    async def mark(self) -> datetime | None:
        target = await self.env.targets.get(self.target.id)
        assert target is not None
        return target.mark

    def count(self, model: type) -> int:
        with self.env.database() as session:
            return session.scalar(select(func.count()).select_from(model)) or 0


def outline(view: RunView) -> list[tuple[str, RunResult | None, str]]:
    return [(step.kind, step.result, step.reason) for step in view.steps]


def step(view: RunView, kind: str) -> StepView:
    (found,) = (item for item in view.steps if item.kind == kind)
    return found


@pytest.fixture
async def world(
    tmp_path: Path, site: Site, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[World]:
    from fbcrawler.core.application import sessions as sessions_module

    env = build(tmp_path)
    await env.service.start()
    monkeypatch.setattr(sessions_module, "interactive_login", signs_in(ACCOUNT_ID))
    outcome = await env.service.login()
    assert outcome.session_id is not None
    await env.targets.add([GroupInfo("123", "Nhóm giả", FIRST)], outcome.session_id)
    (target,) = await env.targets.list()
    content, runs = ContentRepository(env.database), RunRepository(env.database)
    crawler = GroupCrawler(env.runtime, env.service, env.targets, content, runs, end_wait_ms=300)
    site.opened.clear()
    yield World(env, crawler, content, runs, target, outcome.session_id)


def assert_profile_free(world: World) -> None:
    lock = ProfileLock(world.env.paths, world.session_id)
    lock.acquire()
    lock.release()


async def status_of(world: World) -> str:
    (view,) = await world.env.service.list()
    return view.status


def spy_on_scan(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Collect the config of every feed scan."""
    configs: list[Any] = []
    real_scan = BrowserRuntime.scan_feed

    async def scan(
        self: BrowserRuntime, ref: BrowserRef, config: Any, *args: Any, **kw: Any
    ) -> Any:
        configs.append(config)
        return await real_scan(self, ref, config, *args, **kw)

    monkeypatch.setattr(BrowserRuntime, "scan_feed", scan)
    return configs


async def test_first_run_saves_posts_and_comments(world: World) -> None:
    view = await world.crawl()
    assert outline(view) == [
        ("DISCOVER", RunResult.FIRST, "EXHAUSTED"),
        ("COMMENTS", RunResult.COMPLETE, "EXHAUSTED"),
    ]
    assert step(view, "DISCOVER").counts["new"] == 3
    assert step(view, "COMMENTS").counts["comments"] == 3
    assert (world.count(Post), world.count(Comment)) == (3, 3)
    assert view.finished_at is not None
    assert await world.mark() == view.started_at
    last = world.progress[-1]
    assert (last.posts_seen, last.new, last.comment_posts_done, last.comment_posts_total) == (
        3,
        3,
        3,
        3,
    )
    assert_profile_free(world)


async def test_second_run_adds_nothing(world: World) -> None:
    await world.crawl()
    view = await world.crawl()
    assert outline(view) == [("DISCOVER", RunResult.COMPLETE, "EXHAUSTED")]
    assert step(view, "DISCOVER").counts["new"] == 0
    assert (world.count(Post), world.count(Comment)) == (3, 3)


async def test_second_run_stops_thirty_minutes_before_the_mark(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    configs = spy_on_scan(monkeypatch)
    first = await world.crawl()
    await world.crawl()
    assert configs[0].lower is None
    assert (configs[1].mode, configs[1].lower) == (
        "discover",
        first.started_at - timedelta(minutes=30),
    )


async def test_partial_run_keeps_the_mark(world: World, site: Site) -> None:
    site.pages[FIRST] = feed.feed_page([feed.post(1)], header="")  # sort cannot be verified
    view = await world.crawl()
    assert step(view, "DISCOVER").result is RunResult.PARTIAL
    assert await world.mark() is None
    old = datetime(2026, 1, 1, tzinfo=UTC)
    await world.env.targets.set_mark(world.target.id, old)
    view = await world.crawl()
    assert step(view, "DISCOVER").result is RunResult.PARTIAL
    assert await world.mark() == old


async def test_dead_session_opens_no_group_page(
    world: World, site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    configs = spy_on_scan(monkeypatch)
    site.logged_in = False
    view = await world.crawl()
    assert outline(view) == [("DISCOVER", RunResult.FAILED, "LOGIN_REQUIRED")]
    assert configs == []
    assert await status_of(world) == "LOGIN_REQUIRED"
    assert_profile_free(world)


@pytest.mark.parametrize("status", ["CHALLENGED", "LOGIN_REQUIRED"])
async def test_known_bad_session_opens_no_browser(world: World, site: Site, status: str) -> None:
    await world.env.accounts.set_status(world.session_id, status, datetime.now(UTC))
    view = await world.crawl()
    assert outline(view) == [("DISCOVER", RunResult.FAILED, status)]
    assert site.opened == []
    assert view.finished_at is not None


async def test_session_lost_during_the_feed_keeps_saved_posts(world: World, site: Site) -> None:
    gone = feed.on_first_scroll(f"document.body.innerHTML = {feed.js(feed.LOGIN_FORM)}")
    site.pages[FIRST] = feed.feed_page([feed.post(1), feed.post(2)], script=gone)
    view = await world.crawl()
    assert outline(view) == [("DISCOVER", RunResult.FAILED, "LOGIN_REQUIRED")]
    assert world.count(Post) == 2
    assert await world.mark() is None
    assert await status_of(world) == "LOGIN_REQUIRED"


async def test_network_failure_keeps_the_session_status(world: World, site: Site) -> None:
    del site.pages[HOME]
    view = await world.crawl()
    assert outline(view) == [("DISCOVER", RunResult.FAILED, "UNREACHABLE")]
    assert await status_of(world) == "READY"


async def test_busy_session_raises_and_leaves_no_run(world: World) -> None:
    lock = ProfileLock(world.env.paths, world.session_id)
    lock.acquire()
    try:
        with pytest.raises(SessionBusyError):
            await world.crawl()
    finally:
        lock.release()
    assert await world.runs.list() == []
    assert await status_of(world) == "READY"
    assert (await world.crawl()).steps[0].result is RunResult.FIRST


async def test_run_id_is_known_before_the_browser_opens(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[UUID] = []

    async def fail(self: BrowserRuntime, *args: Any, **kwargs: Any) -> BrowserRef:
        assert seen  # reported before the launch
        raise BrowserLaunchError(None, None, "1", "Không khởi động được trình duyệt")

    monkeypatch.setattr(BrowserRuntime, "open", fail)
    with pytest.raises(BrowserLaunchError):
        await world.crawler.crawl(
            world.target.id, LIMITS, False, lambda run_id, _step: seen.append(run_id)
        )
    (view,) = await world.runs.list()
    assert seen == [view.id]
    assert world.progress == []


def refuse_after(counter: Any, limit: int) -> Any:
    """A write guard that lets `limit` posts or comment snapshots be saved, then refuses."""

    def check(session: Any) -> None:
        if counter() >= limit:
            raise HoldLostError

    return check


async def test_losing_the_hold_stops_writes_and_closes_the_browser(world: World) -> None:
    with write_guard(refuse_after(lambda: world.count(Post), 1)), pytest.raises(HoldLostError):
        await world.crawl()
    assert world.count(Post) == 1
    assert await world.mark() is None
    assert_profile_free(world)
    (view,) = await world.runs.list()
    assert view.finished_at is None
    assert outline(view)[0][1] is None  # no failure was written


async def test_losing_the_hold_during_comments_opens_no_further_post(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[str] = []
    real_refresh = BrowserRuntime.refresh_comments

    async def refresh(
        self: BrowserRuntime, ref: BrowserRef, permalink: str, *args: Any, **kwargs: Any
    ) -> Any:
        opened.append(permalink)
        return await real_refresh(self, ref, permalink, *args, **kwargs)

    monkeypatch.setattr(BrowserRuntime, "refresh_comments", refresh)
    with write_guard(refuse_after(lambda: world.count(Comment), 1)), pytest.raises(HoldLostError):
        await world.crawl()
    assert len(opened) == 1  # the hold is checked before the second post is opened
    assert world.count(Comment) == 1
    assert_profile_free(world)


async def test_browser_failure_is_recorded_and_raised(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(self: BrowserRuntime, *args: Any, **kwargs: Any) -> BrowserRef:
        raise BrowserLaunchError(None, None, "1", "Không khởi động được trình duyệt")

    monkeypatch.setattr(BrowserRuntime, "open", fail)
    with pytest.raises(BrowserLaunchError):
        await world.crawl()
    (view,) = await world.runs.list()
    assert outline(view) == [("DISCOVER", RunResult.FAILED, "BROWSER_FAILED")]
    assert view.finished_at is not None
    assert await status_of(world) == "READY"


async def test_session_without_a_folder_is_a_failed_run(world: World) -> None:
    await world.env.service.delete(world.session_id)
    await world.env.targets.assign([world.target.id], world.session_id)
    view = await world.crawl()
    assert outline(view) == [("DISCOVER", RunResult.FAILED, "SESSION_MISSING")]


async def test_cancel_records_stopped_and_frees_the_profile(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = asyncio.Event()

    async def hang(*args: Any, **kwargs: Any) -> Any:
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(BrowserRuntime, "scan_feed", hang)
    task = asyncio.create_task(world.crawl())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    (view,) = await world.runs.list()
    assert outline(view) == [("DISCOVER", RunResult.STOPPED, "STOPPED_BY_USER")]
    assert view.finished_at is not None
    assert_profile_free(world)


@pytest.mark.parametrize("saved", [True, False])
async def test_step_timeout_is_partial_when_posts_were_saved(
    world: World, monkeypatch: pytest.MonkeyPatch, saved: bool
) -> None:
    real_scan = BrowserRuntime.scan_feed

    async def scan(
        self: BrowserRuntime, ref: BrowserRef, config: Any, on_post: Any, *args: Any, **kw: Any
    ) -> Any:
        async def stall_after_one(post: Any, observation: Any) -> None:
            await on_post(post, observation)
            await asyncio.Event().wait()

        if not saved:
            await asyncio.Event().wait()
        return await real_scan(self, ref, config, stall_after_one, *args, **kw)

    monkeypatch.setattr(BrowserRuntime, "scan_feed", scan)
    view = await world.crawl(CrawlLimits(step_seconds=1))
    discover = step(view, "DISCOVER")
    assert (discover.result, discover.reason) == (
        RunResult.PARTIAL if saved else RunResult.FAILED,
        "STEP_TIMEOUT",
    )
    assert world.count(Post) == (1 if saved else 0)
    assert await world.mark() is None
    assert_profile_free(world)


async def test_one_broken_post_does_not_stop_the_comments(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_refresh = BrowserRuntime.refresh_comments

    async def refresh(
        self: BrowserRuntime, ref: BrowserRef, permalink: str, *args: Any, **kwargs: Any
    ) -> Any:
        if permalink == comments.permalink(1):
            raise RuntimeError("bí mật")
        return await real_refresh(self, ref, permalink, *args, **kwargs)

    monkeypatch.setattr(BrowserRuntime, "refresh_comments", refresh)
    view = await world.crawl()
    assert len(view.steps) == 2, outline(view)  # says why the feed step was the last
    discover, comments_step = view.steps
    assert discover.result is RunResult.FIRST
    assert comments_step.result is RunResult.PARTIAL
    assert comments_step.counts["comment_posts_done"] == 3
    assert comments_step.counts["comments"] == 2


async def test_comments_are_read_for_the_first_posts_only(world: World) -> None:
    view = await world.crawl(CrawlLimits(comment_posts=1))
    assert step(view, "COMMENTS").counts["comment_posts_total"] == 1
    assert world.count(Comment) == 1


async def test_no_comment_posts_means_no_comment_step(world: World) -> None:
    view = await world.crawl(CrawlLimits(comment_posts=0))
    assert [item.kind for item in view.steps] == ["DISCOVER"]


async def test_browser_that_never_closes_is_killed(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_open = BrowserRuntime.open

    async def open_and_hang_on_close(
        self: BrowserRuntime, *args: Any, **kwargs: Any
    ) -> BrowserRef:
        ref = await real_open(self, *args, **kwargs)
        context = self.get_context(ref)
        gone = asyncio.Event()
        context.on("close", lambda _: gone.set())

        async def never(**_: Any) -> None:
            await gone.wait()  # only the end of the browser process ends it

        context.close = never  # type: ignore[method-assign]
        return ref

    monkeypatch.setattr(BrowserRuntime, "open", open_and_hang_on_close)
    crawler = GroupCrawler(
        world.env.runtime,
        world.env.service,
        world.env.targets,
        world.content,
        world.runs,
        end_wait_ms=300,
        close_seconds=0.5,
    )
    run_id = await asyncio.wait_for(
        crawler.crawl(world.target.id, LIMITS, False, lambda *_: None), timeout=ENDS_WITHIN
    )
    view = await world.runs.get(run_id)
    assert view is not None and view.finished_at is not None
    assert step(view, "DISCOVER").result is RunResult.FIRST
    assert_profile_free(world)


@pytest.mark.parametrize("kill_fails", [False, True])
async def test_close_that_cannot_be_ended_still_finishes_the_run(
    world: World, monkeypatch: pytest.MonkeyPatch, kill_fails: bool
) -> None:
    async def never_closes(self: BrowserRuntime, ref: BrowserRef) -> None:
        await asyncio.Event().wait()

    def kill(profile_dir: Path) -> int:
        if kill_fails:
            raise OSError("bí mật")
        return 0

    monkeypatch.setattr(BrowserRuntime, "close", never_closes)
    monkeypatch.setattr(crawl_module, "kill_browsers", kill)
    crawler = GroupCrawler(
        world.env.runtime,
        world.env.service,
        world.env.targets,
        world.content,
        world.runs,
        end_wait_ms=300,
        close_seconds=0.3,
    )
    run_id = await asyncio.wait_for(
        crawler.crawl(world.target.id, LIMITS, False, lambda *_: None), timeout=ENDS_WITHIN
    )
    view = await world.runs.get(run_id)
    assert view is not None and view.finished_at is not None
    assert step(view, "DISCOVER").result is RunResult.FIRST


async def test_errors_carry_no_page_content(
    world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def crash(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("bí mật")

    monkeypatch.setattr(BrowserRuntime, "scan_feed", crash)
    caplog.set_level(logging.DEBUG)
    view = await world.crawl()
    assert outline(view) == [("DISCOVER", RunResult.FAILED, "UNEXPECTED_ERROR")]
    assert "bí mật" not in caplog.text
    stored = b"".join(p.read_bytes() for p in world.env.paths.base.glob("test.db*"))
    assert stored and "bí mật".encode() not in stored
    assert_profile_free(world)


async def test_losing_the_hold_while_stopping_still_raises_the_cancellation(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = asyncio.Event()

    async def hang(*args: Any, **kwargs: Any) -> Any:
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(BrowserRuntime, "scan_feed", hang)
    with write_guard(refuse_after(lambda: int(started.is_set()), 1)):
        task = asyncio.create_task(world.crawl())
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert_profile_free(world)
