"""The queue: one group at a time, stops, halts and the grace period, with a fake crawler."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from fbcrawler.core.adapters.browser.installed import BrowserLaunchError
from fbcrawler.core.application import queue as queue_module
from fbcrawler.core.application.crawl import CrawlProgress
from fbcrawler.core.application.queue import CrawlQueue
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.config.settings import AppSettings, CrawlLimits, SettingsStore

PROGRESS = CrawlProgress("FEED", 1, 50, 1, 0, 0, 0, 0, 0)


class FakeCrawler:
    def __init__(self) -> None:
        self.started: list[UUID] = []
        self.limits: list[CrawlLimits] = []
        self.headed: list[bool] = []
        self.release: dict[UUID, asyncio.Event] = {}
        self.fail: dict[UUID, BaseException] = {}
        self.ignore_cancel = False
        self.cancels = 0
        self.running = 0
        self.max_running = 0
        self.run_ids: dict[UUID, UUID] = {}

    def gate(self, target_id: UUID) -> asyncio.Event:
        return self.release.setdefault(target_id, asyncio.Event())

    async def crawl(
        self,
        target_id: UUID,
        limits: CrawlLimits,
        headed: bool,
        on_progress: Callable[[UUID, CrawlProgress], None],
    ) -> UUID:
        self.started.append(target_id)
        self.limits.append(limits)
        self.headed.append(headed)
        self.running += 1
        self.max_running = max(self.max_running, self.running)
        run_id = self.run_ids.setdefault(target_id, uuid4())
        try:
            on_progress(run_id, PROGRESS)
            if target_id in self.fail:
                raise self.fail[target_id]
            if target_id in self.release:
                while True:
                    try:
                        await self.release[target_id].wait()
                        break
                    except asyncio.CancelledError:
                        self.cancels += 1
                        if not self.ignore_cancel:
                            raise
            return run_id
        finally:
            self.running -= 1


@pytest.fixture
def store(tmp_path: Path) -> SettingsStore:
    return SettingsStore(Paths.create(tmp_path))


def make(
    crawler: FakeCrawler,
    store: SettingsStore,
    stop_seconds: float = 1,
    limits_of: Callable[[UUID], Awaitable[CrawlLimits]] | None = None,
) -> tuple[CrawlQueue, list[UUID]]:
    asked: list[UUID] = []

    async def same_limits(target_id: UUID) -> CrawlLimits:
        return CrawlLimits()

    async def profile_dir(target_id: UUID) -> Path | None:
        asked.append(target_id)
        return Path("/profile") / str(target_id)

    return CrawlQueue(crawler, store, profile_dir, limits_of or same_limits, stop_seconds), asked


async def until(check: Callable[[], bool]) -> None:
    async with asyncio.timeout(3):
        while not check():
            await asyncio.sleep(0.005)


async def test_runs_one_group_at_a_time_in_order(store: SettingsStore) -> None:
    crawler = FakeCrawler()
    a, b, c = uuid4(), uuid4(), uuid4()
    for t in (a, b, c):
        crawler.gate(t)
    queue, _ = make(crawler, store)
    assert queue.add([a, b, c]) == 3
    await until(lambda: crawler.started == [a])
    snap = queue.snapshot()
    assert snap.current is not None and snap.current.target_id == a
    assert snap.current.progress == PROGRESS
    assert snap.current.run_id == crawler.run_ids[a]
    assert snap.waiting == (b, c)
    crawler.gate(a).set()
    await until(lambda: crawler.started == [a, b])
    crawler.gate(b).set()
    crawler.gate(c).set()
    await until(lambda: queue.snapshot().current is None and not queue.snapshot().waiting)
    assert crawler.started == [a, b, c]
    assert crawler.max_running == 1
    await queue.close()


async def test_group_already_waiting_or_running_is_not_added_again(store: SettingsStore) -> None:
    crawler = FakeCrawler()
    a, b = uuid4(), uuid4()
    crawler.gate(a)
    queue, _ = make(crawler, store)
    assert queue.add([a, b, b]) == 2
    await until(lambda: crawler.started == [a])
    assert queue.add([a, b]) == 0
    assert queue.snapshot().waiting == (b,)
    await queue.close()


async def test_stop_current_moves_on_to_the_next(store: SettingsStore) -> None:
    crawler = FakeCrawler()
    a, b = uuid4(), uuid4()
    crawler.gate(a)
    queue, _ = make(crawler, store)
    queue.add([a, b])
    await until(lambda: crawler.started == [a])
    await queue.stop_current()
    await until(lambda: crawler.started == [a, b])
    await until(lambda: queue.snapshot().current is None)
    assert queue.snapshot().halted_reason is None
    await queue.close()


async def test_stop_all_empties_the_queue(store: SettingsStore) -> None:
    crawler = FakeCrawler()
    a, b, c = uuid4(), uuid4(), uuid4()
    crawler.gate(a)
    queue, _ = make(crawler, store)
    queue.add([a, b, c])
    await until(lambda: crawler.started == [a])
    await queue.stop_all()
    await until(lambda: queue.snapshot().current is None)
    snap = queue.snapshot()
    assert snap.waiting == ()
    assert crawler.started == [a]
    assert queue.add([b]) == 1  # the queue still works afterwards
    await until(lambda: crawler.started == [a, b])
    await queue.close()


async def test_browser_failure_halts_the_queue_until_the_next_add(store: SettingsStore) -> None:
    crawler = FakeCrawler()
    a, b, c = uuid4(), uuid4(), uuid4()
    launch_error = BrowserLaunchError("/x", "1.0", "2.0", "Không mở được trình duyệt")
    crawler.fail[a] = launch_error
    queue, _ = make(crawler, store)
    queue.add([a, b])
    await until(lambda: queue.snapshot().halted_reason is not None)
    await asyncio.sleep(0.05)
    snap = queue.snapshot()
    assert snap.halted_reason == str(launch_error)
    assert snap.current is None
    assert crawler.started == [a]
    assert queue.add([c]) == 1
    await until(lambda: crawler.started == [a, b, c])
    assert queue.snapshot().halted_reason is None
    await queue.close()


async def test_unexpected_crawler_error_does_not_end_the_queue(
    store: SettingsStore, caplog: pytest.LogCaptureFixture
) -> None:
    crawler = FakeCrawler()
    a, b = uuid4(), uuid4()
    crawler.fail[a] = RuntimeError("secret post text")
    queue, _ = make(crawler, store)
    queue.add([a, b])
    await until(lambda: crawler.started == [a, b])
    await until(lambda: queue.snapshot().current is None)
    assert queue.snapshot().halted_reason is None
    assert "secret post text" not in caplog.text
    await queue.close()


async def test_each_group_gets_its_own_limits_read_when_its_turn_comes(
    store: SettingsStore,
) -> None:
    crawler = FakeCrawler()
    a, b, c = uuid4(), uuid4(), uuid4()
    crawler.gate(a)
    posts = {a: 5, b: 6, c: 7}

    async def limits_of(target_id: UUID) -> CrawlLimits:
        return CrawlLimits(max_posts=posts[target_id])

    queue, _ = make(crawler, store, limits_of=limits_of)
    queue.add([a, b, c])
    await until(lambda: crawler.started == [a])
    posts[b] = 8  # changed while b waits
    crawler.gate(a).set()
    await until(lambda: crawler.started == [a, b, c])
    assert [x.max_posts for x in crawler.limits] == [5, 8, 7]
    await queue.close()


async def test_headed_still_comes_from_the_settings_before_each_group(
    store: SettingsStore,
) -> None:
    crawler = FakeCrawler()
    a = uuid4()
    store.save(AppSettings("sqlite:///x.db", headed_crawl=True))
    queue, _ = make(crawler, store)
    queue.add([a])
    await until(lambda: crawler.started == [a])
    assert crawler.headed == [True]
    await queue.close()


async def test_failing_limits_skip_only_that_group_until_it_is_asked_for_again(
    store: SettingsStore, caplog: pytest.LogCaptureFixture
) -> None:
    crawler = FakeCrawler()
    a, b = uuid4(), uuid4()
    broken = {a}

    async def limits_of(target_id: UUID) -> CrawlLimits:
        if target_id in broken:
            raise RuntimeError("secret post text")
        return CrawlLimits()

    queue, _ = make(crawler, store, limits_of=limits_of)
    queue.add([a, b])
    await until(lambda: crawler.started == [b])
    await until(lambda: queue.snapshot().current is None)
    snap = queue.snapshot()
    assert snap.halted_reason is None
    assert snap.skipped == frozenset({a})
    assert "secret post text" not in caplog.text
    broken.clear()
    queue.add([a])
    assert queue.snapshot().skipped == frozenset()
    await until(lambda: crawler.started == [b, a])
    await queue.close()


async def test_stuck_crawl_is_killed_after_the_grace_period(
    store: SettingsStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    crawler = FakeCrawler()
    crawler.ignore_cancel = True
    a = uuid4()
    crawler.gate(a)
    queue, asked = make(crawler, store, stop_seconds=0.1)
    killed: list[Path] = []
    loop = asyncio.get_running_loop()

    def fake_kill(folder: Path) -> int:
        killed.append(folder)
        loop.call_soon_threadsafe(crawler.gate(a).set)  # the browser is gone, so the crawl ends
        return 1

    monkeypatch.setattr(queue_module, "kill_browsers", fake_kill)
    queue.add([a])
    await until(lambda: crawler.started == [a])
    await queue.stop_current()
    assert killed == [Path("/profile") / str(a)]
    assert asked == [a]
    await until(lambda: queue.snapshot().current is None)
    await queue.close()


async def test_add_of_only_waiting_groups_lifts_a_halt(store: SettingsStore) -> None:
    crawler = FakeCrawler()
    a, b = uuid4(), uuid4()
    crawler.fail[a] = BrowserLaunchError("/x", "1.0", "2.0", "Không mở được trình duyệt")
    queue, _ = make(crawler, store)
    queue.add([a, b])
    await until(lambda: queue.snapshot().halted_reason is not None)
    del crawler.fail[a]
    assert queue.add([b]) == 0  # b is already waiting, but the person asked again
    await until(lambda: crawler.started == [a, b])
    assert queue.snapshot().halted_reason is None
    await queue.close()


async def test_close_cancels_a_stuck_crawl(store: SettingsStore) -> None:
    crawler = FakeCrawler()
    crawler.ignore_cancel = True
    a = uuid4()
    crawler.gate(a)
    queue, _ = make(crawler, store, stop_seconds=0.05)
    queue.add([a])
    await until(lambda: crawler.started == [a])
    async with asyncio.timeout(3):
        await queue.close()
    assert crawler.cancels >= 2  # asked to stop, and again when the queue closed
    crawler.gate(a).set()
    await until(lambda: crawler.running == 0)


async def test_snapshot_shows_stopping_while_a_stop_is_pending(
    store: SettingsStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    crawler = FakeCrawler()
    crawler.ignore_cancel = True
    a = uuid4()
    crawler.gate(a)
    queue, _ = make(crawler, store, stop_seconds=0.2)
    monkeypatch.setattr(queue_module, "kill_browsers", lambda folder: 0)
    queue.add([a])
    await until(lambda: crawler.started == [a])
    stopping = asyncio.ensure_future(queue.stop_current())
    await until(lambda: queue.snapshot().current is not None and queue.snapshot().current.stopping)  # type: ignore[union-attr]
    crawler.gate(a).set()
    await stopping
    await queue.close()


async def test_add_after_close_adds_nothing(store: SettingsStore) -> None:
    crawler = FakeCrawler()
    queue, _ = make(crawler, store)
    await queue.close()
    assert queue.add([uuid4()]) == 0
    assert queue.snapshot().waiting == ()


async def test_unreadable_settings_halt_without_their_content(
    store: SettingsStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    crawler = FakeCrawler()

    def broken() -> AppSettings:
        raise KeyError("secret connection string")

    monkeypatch.setattr(store, "load", broken)
    queue, _ = make(crawler, store)
    queue.add([uuid4()])
    await until(lambda: queue.snapshot().halted_reason is not None)
    assert "secret" not in str(queue.snapshot().halted_reason)
    assert crawler.started == []
    await queue.close()


async def test_discard_removes_only_waiting_groups(store: SettingsStore) -> None:
    crawler = FakeCrawler()
    a, b, c = uuid4(), uuid4(), uuid4()
    crawler.gate(a)
    queue, _ = make(crawler, store)
    queue.add([a, b, c])
    await until(lambda: crawler.started == [a])
    assert queue.discard([a, b, uuid4()]) == 1  # a runs: untouched
    snap = queue.snapshot()
    assert snap.current is not None and snap.current.target_id == a
    assert snap.waiting == (c,)
    assert queue.discard([]) == 0
    crawler.gate(a).set()
    await until(lambda: crawler.started == [a, c])
    await queue.close()
