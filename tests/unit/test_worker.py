"""The engine of the background worker, on a real SQLite file with a fake crawler."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from fbcrawler.core.adapters.browser.installed import BrowserLaunchError
from fbcrawler.core.adapters.browser.profile_lock import SessionBusyError
from fbcrawler.core.adapters.browser.usage import BrowserUsage
from fbcrawler.core.adapters.database.engine import SessionFactory, open_database
from fbcrawler.core.adapters.database.models import CrawlTarget, Group
from fbcrawler.core.adapters.database.runs import RunRepository
from fbcrawler.core.adapters.database.work import (
    HOLD,
    HoldLostError,
    Problem,
    WorkRepository,
    WorkSnapshot,
)
from fbcrawler.core.application import worker as worker_module
from fbcrawler.core.application.crawl import CrawlProgress
from fbcrawler.core.application.worker import BROWSER_FAILED, SETTINGS, Worker
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.config.settings import AppSettings, CrawlLimits, SettingsError, SettingsStore
from fbcrawler.core.domain.results import RunResult

PROGRESS = CrawlProgress("FEED", 1, 50, 1, 0, 0, 0, 0, 0)
T0 = datetime(2026, 12, 30, 8, 0, tzinfo=UTC)
NO_SESSION = UUID(int=0)


class Clock:
    def __init__(self) -> None:
        self.at = T0

    def __call__(self) -> datetime:
        return self.at


class FakeCrawler:
    """Writes its run like `GroupCrawler`: opened at once, closed at the end, guarded."""

    def __init__(self, runs: RunRepository) -> None:
        self.runs = runs
        self.started: list[UUID] = []
        self.limits: list[CrawlLimits] = []
        self.headed: list[bool] = []
        self.release: dict[UUID, asyncio.Event] = {}
        self.fail: dict[UUID, BaseException] = {}
        self.ignore_cancel = False
        self.running = 0
        self.most_at_once = 0
        self.together: list[frozenset[UUID]] = []
        self.progressed: list[UUID] = []  # run and first step written
        self._now: set[UUID] = set()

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
        self._now.add(target_id)
        self.together.append(frozenset(self._now))
        self.most_at_once = max(self.most_at_once, self.running)
        try:
            run_id = await self.runs.start(target_id, NO_SESSION, {}, session_name="s")
            step = await self.runs.start_step(run_id, "DISCOVER")
            on_progress(run_id, PROGRESS)
            self.progressed.append(target_id)
            try:
                failure = self.fail.get(target_id)
                if isinstance(failure, SessionBusyError):
                    await self.runs.discard(run_id)
                    raise failure
                if failure is not None:
                    await self.runs.finish_step(step, RunResult.FAILED, "X", {})
                    await self.runs.finish(run_id)
                    raise failure
                if target_id in self.release:
                    while True:
                        try:
                            await self.release[target_id].wait()
                            break
                        except asyncio.CancelledError:
                            if not self.ignore_cancel:
                                raise
            except asyncio.CancelledError:
                with contextlib.suppress(HoldLostError):
                    await self.runs.finish_step(step, RunResult.STOPPED, "STOPPED_BY_USER", {})
                    await self.runs.finish(run_id)
                raise
            await self.runs.finish_step(step, RunResult.COMPLETE, "", {})
            await self.runs.finish(run_id)
            return run_id
        finally:
            self.running -= 1
            self._now.discard(target_id)


class Bench:
    def __init__(self, tmp_path: Path) -> None:
        self.database: SessionFactory = open_database(f"sqlite:///{tmp_path / 'test.db'}")
        self.store = SettingsStore(Paths.create(tmp_path / "data"))
        self.work = WorkRepository(self.database)
        self.runs = RunRepository(self.database)
        self.crawler = FakeCrawler(self.runs)
        self.clock = Clock()
        self.busy: set[UUID] = set()
        self.leave = False
        self.asked: list[UUID] = []

    def group(self, session_id: UUID | None) -> UUID:
        group_id, target_id = uuid4(), uuid4()
        config = {} if session_id is None else {"session_id": str(session_id)}
        with self.database.begin() as session:
            session.add(
                Group(
                    id=group_id,
                    external_group_id=f"ext-{group_id}",
                    name="Nhóm thử",
                    canonical_url="https://example.invalid/groups/1",
                    first_seen_at=T0,
                    last_seen_at=T0,
                )
            )
            session.flush()
            session.add(CrawlTarget(id=target_id, group_id=group_id, config=config))
        return target_id

    def engine(
        self,
        *,
        limits_of: Callable[[UUID], Awaitable[CrawlLimits]] | None = None,
        stop_seconds: float = 1,
        usage: Callable[[Path], BrowserUsage] | None = None,
    ) -> Worker:
        async def same_limits(target_id: UUID) -> CrawlLimits:
            return CrawlLimits()

        async def profile_dir(target_id: UUID) -> Path | None:
            self.asked.append(target_id)
            return Path("/profile") / str(target_id)

        return Worker(
            self.work,
            self.runs,
            self.crawler,
            self.store,
            profile_dir,
            limits_of or same_limits,
            lambda session: session not in self.busy,
            lambda: self.leave,
            now=self.clock,
            tick=0.01,
            stop_seconds=stop_seconds,
            usage=usage,
            sample_seconds=0.01,
        )

    def settings(self, *, headed_crawl: bool = False, max_browsers: int = 2) -> None:
        self.store.save(
            AppSettings("sqlite:///x.db", headed_crawl=headed_crawl, max_browsers=max_browsers)
        )

    async def snapshot(self) -> WorkSnapshot:
        return await self.work.snapshot(self.clock())


@pytest.fixture
def bench(tmp_path: Path) -> Bench:
    return Bench(tmp_path)


PATIENCE = 30  # seconds; only a failing test waits this long, a slow Windows runner needs over 5


async def until(check: Callable[[], bool]) -> None:
    async with asyncio.timeout(PATIENCE):
        while not check():
            await asyncio.sleep(0.005)


async def finished(task: asyncio.Task[None]) -> None:
    async with asyncio.timeout(PATIENCE):
        await task


def start(engine: Worker) -> asyncio.Task[None]:
    return asyncio.ensure_future(engine.run())


async def results(bench: Bench) -> list[RunResult | None]:
    return [run.steps[0].result for run in reversed(await bench.runs.list())]


# -- ported from the in-memory queue ---------------------------------------------


async def test_each_group_gets_its_own_limits_read_when_its_turn_comes(bench: Bench) -> None:
    s = uuid4()
    a, b, c = bench.group(s), bench.group(s), bench.group(s)
    bench.crawler.gate(a)
    posts = {a: 5, b: 6, c: 7}

    async def limits_of(target_id: UUID) -> CrawlLimits:
        return CrawlLimits(max_posts=posts[target_id])

    await bench.work.request([a, b, c], T0)
    task = start(bench.engine(limits_of=limits_of))
    await until(lambda: bench.crawler.started == [a])
    posts[b] = 8  # changed while b waits
    bench.crawler.gate(a).set()
    await finished(task)
    assert [x.max_posts for x in bench.crawler.limits] == [5, 8, 7]


async def test_headed_is_read_from_the_settings_before_each_group(bench: Bench) -> None:
    s = uuid4()
    a, b = bench.group(s), bench.group(s)
    bench.crawler.gate(a)
    bench.settings(headed_crawl=True)
    await bench.work.request([a, b], T0)
    task = start(bench.engine())
    await until(lambda: bench.crawler.started == [a])
    bench.settings(headed_crawl=False)
    bench.crawler.gate(a).set()
    await finished(task)
    assert bench.crawler.headed == [True, False]


async def test_failing_limits_skip_only_that_group(
    bench: Bench, caplog: pytest.LogCaptureFixture
) -> None:
    a, b = bench.group(uuid4()), bench.group(uuid4())

    async def limits_of(target_id: UUID) -> CrawlLimits:
        if target_id == a:
            raise RuntimeError("secret post text")
        return CrawlLimits()

    await bench.work.request([a, b], T0)
    await finished(start(bench.engine(limits_of=limits_of)))
    assert bench.crawler.started == [b]
    snap = await bench.snapshot()
    assert snap.skipped == {a} and snap.waiting == () and snap.problem is None
    assert "secret post text" not in caplog.text


async def test_stuck_crawl_is_killed_after_the_grace_period(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench.crawler.ignore_cancel = True
    a = bench.group(uuid4())
    bench.crawler.gate(a)
    killed: list[Path] = []
    loop = asyncio.get_running_loop()

    def fake_kill(folder: Path) -> int:
        killed.append(folder)
        loop.call_soon_threadsafe(bench.crawler.gate(a).set)  # the browser is gone
        return 1

    monkeypatch.setattr(worker_module, "kill_browsers", fake_kill)
    await bench.work.request([a], T0)
    task = start(bench.engine(stop_seconds=0.1))
    await until(lambda: bench.crawler.progressed == [a])
    await bench.work.stop([a], T0)
    await finished(task)
    assert killed == [Path("/profile") / str(a)] and bench.asked == [a]
    snap = await bench.snapshot()
    assert snap.running == () and snap.waiting == ()


async def test_crawl_that_never_ends_is_given_back(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench.crawler.ignore_cancel = True
    a = bench.group(uuid4())
    bench.crawler.gate(a)
    monkeypatch.setattr(worker_module, "kill_browsers", lambda folder: 0)
    await bench.work.request([a], T0)
    task = start(bench.engine(stop_seconds=0.05))
    await until(lambda: bench.crawler.progressed == [a])
    await bench.work.stop([a], T0)
    await finished(task)
    snap = await bench.snapshot()
    assert snap.running == () and snap.waiting == ()
    assert await results(bench) == [RunResult.INTERRUPTED]
    bench.crawler.gate(a).set()
    await until(lambda: bench.crawler.running == 0)
    assert await results(bench) == [RunResult.INTERRUPTED]  # the late crawl wrote nothing


async def test_unexpected_error_goes_on(bench: Bench, caplog: pytest.LogCaptureFixture) -> None:
    s = uuid4()
    a, b = bench.group(s), bench.group(s)
    bench.crawler.fail[a] = RuntimeError("secret post text")
    await bench.work.request([a, b], T0)
    await finished(start(bench.engine()))
    assert bench.crawler.started == [a, b]
    snap = await bench.snapshot()
    assert snap.waiting == () and snap.problem is None
    assert "secret post text" not in caplog.text
    assert "RuntimeError" in caplog.text


async def test_unreadable_settings_halt_without_their_content(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> AppSettings:
        raise KeyError("secret connection string")

    monkeypatch.setattr(bench.store, "load", broken)
    a = bench.group(uuid4())
    await bench.work.request([a], T0)
    await finished(start(bench.engine()))
    snap = await bench.snapshot()
    assert snap.problem is not None and snap.problem.code == SETTINGS
    assert "secret" not in snap.problem.text
    assert bench.crawler.started == [] and [w.target_id for w in snap.waiting] == [a]


async def test_settings_error_is_kept_as_the_problem(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> AppSettings:
        raise SettingsError("Không đọc được settings.json")

    monkeypatch.setattr(bench.store, "load", broken)
    a = bench.group(uuid4())
    await bench.work.request([a], T0)
    await finished(start(bench.engine()))
    assert (await bench.snapshot()).problem == Problem(SETTINGS, "Không đọc được settings.json")


# -- new -------------------------------------------------------------------------


async def test_runs_two_at_once_and_never_two_on_one_session(bench: Bench) -> None:
    s1, s2 = uuid4(), uuid4()
    g1, g2, g3 = bench.group(s1), bench.group(s1), bench.group(s2)
    for g in (g1, g2, g3):
        bench.crawler.gate(g)
    await bench.work.request([g1, g2, g3], T0)
    task = start(bench.engine())
    await until(lambda: set(bench.crawler.started) == {g1, g3})
    await asyncio.sleep(0.05)
    assert g2 not in bench.crawler.started
    bench.crawler.gate(g1).set()
    await until(lambda: g2 in bench.crawler.started)
    assert bench.crawler.running == 2  # g3 still runs next to g2
    bench.crawler.gate(g2).set()
    bench.crawler.gate(g3).set()
    await finished(task)
    assert all(not ({g1, g2} <= together) for together in bench.crawler.together)


async def test_twenty_groups_of_one_session_run_in_order_without_failed_runs(
    bench: Bench,
) -> None:
    s = uuid4()
    groups = [bench.group(s) for _ in range(20)]
    asked_order = random.sample(groups, len(groups))
    await bench.work.request(asked_order, T0)
    await finished(start(bench.engine()))
    crawler = bench.crawler
    assert crawler.started == asked_order and crawler.most_at_once == 1
    assert await results(bench) == [RunResult.COMPLETE] * 20


async def test_max_browsers_change_applies_to_the_next_claim(bench: Bench) -> None:
    a, b, c = bench.group(uuid4()), bench.group(uuid4()), bench.group(uuid4())
    for g in (a, b, c):
        bench.crawler.gate(g)
    bench.settings(max_browsers=1)
    await bench.work.request([a, b, c], T0)
    task = start(bench.engine())
    await until(lambda: bench.crawler.started == [a])
    await asyncio.sleep(0.05)
    assert bench.crawler.started == [a]
    bench.settings(max_browsers=3)
    await until(lambda: bench.crawler.started == [a, b, c])
    for g in (a, b, c):
        bench.crawler.gate(g).set()
    await finished(task)


async def test_a_request_during_a_visit_is_picked_up_while_it_runs(bench: Bench) -> None:
    a, b = bench.group(uuid4()), bench.group(uuid4())
    bench.crawler.gate(a)
    await bench.work.request([a], T0)
    task = start(bench.engine())
    await until(lambda: bench.crawler.started == [a])
    await bench.work.request([b], T0)
    await until(lambda: bench.crawler.started == [a, b])
    assert bench.crawler.running >= 1 and not bench.crawler.gate(a).is_set()
    bench.crawler.gate(a).set()
    await finished(task)


async def test_stop_one_leaves_the_other_running(bench: Bench) -> None:
    a, b = bench.group(uuid4()), bench.group(uuid4())
    bench.crawler.gate(a)
    bench.crawler.gate(b)
    await bench.work.request([a, b], T0)
    task = start(bench.engine())
    await until(lambda: len(bench.crawler.progressed) == 2)
    await bench.work.stop([a], T0)
    async with asyncio.timeout(PATIENCE):
        while [r.target_id for r in (await bench.snapshot()).running] != [b]:
            await asyncio.sleep(0.005)
    assert bench.crawler.running == 1
    bench.crawler.gate(b).set()
    await finished(task)
    by_target = {run.target_id: run.steps[0].result for run in await bench.runs.list()}
    assert by_target == {a: RunResult.STOPPED, b: RunResult.COMPLETE}
    assert (await bench.snapshot()).waiting == ()


async def test_pause_finishes_the_running_visit_and_returns(bench: Bench) -> None:
    s = uuid4()
    a, b = bench.group(s), bench.group(s)
    bench.crawler.gate(a)
    await bench.work.request([a, b], T0)
    task = start(bench.engine())
    await until(lambda: bench.crawler.started == [a])
    await bench.work.set_paused(True)
    await asyncio.sleep(0.05)
    assert not task.done()  # the running visit is finished first
    bench.crawler.gate(a).set()
    await finished(task)
    assert bench.crawler.started == [a]
    assert await results(bench) == [RunResult.COMPLETE]
    assert [w.target_id for w in (await bench.snapshot()).waiting] == [b]


async def test_killed_engine_is_replaced_and_no_group_is_lost(bench: Bench) -> None:
    loop = asyncio.get_running_loop()
    threads = ThreadPoolExecutor()
    loop.set_default_executor(threads)
    a = bench.group(uuid4())
    bench.crawler.gate(a)
    await bench.work.request([a], T0)
    first = start(bench.engine())
    await until(lambda: bench.crawler.progressed == [a])
    # A real kill writes nothing; here the cancelled crawl may still record its run as
    # stopped. What matters is that the next engine finishes the group.
    first.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await first
    await until(lambda: bench.crawler.running == 0)
    # A killed process leaves no thread behind, but a cancelled task does: a late `expire`
    # with the old time would take the hold of the next engine.
    threads.shutdown(wait=True)
    loop.set_default_executor(ThreadPoolExecutor())
    bench.crawler.release.clear()
    bench.clock.at += HOLD + timedelta(seconds=1)
    await finished(start(bench.engine()))
    assert bench.crawler.started == [a, a]
    snap = await bench.snapshot()
    assert snap.running == () and snap.waiting == ()
    assert (await results(bench))[-1] is RunResult.COMPLETE


async def test_waking_after_sleep_writes_nothing_and_runs_the_group_once_more(
    bench: Bench,
) -> None:
    a = bench.group(uuid4())
    bench.crawler.gate(a)
    await bench.work.request([a], T0)
    task = start(bench.engine())
    await until(lambda: bench.crawler.progressed == [a])
    bench.crawler.release.clear()  # the second visit ends at once
    bench.clock.at += timedelta(hours=1)
    await finished(task)
    assert bench.crawler.started == [a, a]
    runs = list(reversed(await bench.runs.list()))
    assert [run.steps[0].result for run in runs] == [RunResult.INTERRUPTED, RunResult.COMPLETE]
    assert runs[0].steps[0].reason == "WORKER_LOST"  # not "stopped" by the old visit
    snap = await bench.snapshot()
    assert snap.running == () and snap.waiting == ()


async def test_bad_browser_leaves_one_failed_run_over_three_wakes(bench: Bench) -> None:
    a = bench.group(uuid4())
    bench.crawler.fail[a] = BrowserLaunchError("/x", "1.0", "2.0", "Không mở được trình duyệt")
    await bench.work.request([a], T0)
    for _ in range(3):
        await finished(start(bench.engine()))
    now = bench.clock
    assert len(bench.crawler.started) == 3
    assert len(await bench.runs.list()) == 1
    snap = await bench.work.snapshot(now())
    assert snap.problem is not None and snap.problem.code == "BROWSER_FAILED"
    assert [w.target_id for w in snap.waiting] == [a]


async def test_two_browser_failures_in_one_wake_leave_one_failed_run(bench: Bench) -> None:
    a, b = bench.group(uuid4()), bench.group(uuid4())
    error = BrowserLaunchError("/x", "1.0", "2.0", "Không mở được trình duyệt")
    bench.crawler.fail[a] = error
    bench.crawler.fail[b] = error
    await bench.work.request([a, b], T0)
    await finished(start(bench.engine()))
    assert sorted(map(str, bench.crawler.started)) == sorted(map(str, (a, b)))
    assert len(await bench.runs.list()) == 1
    snap = await bench.snapshot()
    assert snap.problem is not None and snap.problem.code == BROWSER_FAILED
    assert {w.target_id for w in snap.waiting} == {a, b}


async def test_a_working_browser_clears_the_problem(bench: Bench) -> None:
    a = bench.group(uuid4())
    await bench.work.request([a], T0)
    await bench.work.set_problem(Problem(BROWSER_FAILED, "Không mở được trình duyệt"))
    await finished(start(bench.engine()))
    assert bench.crawler.started == [a]
    assert (await bench.snapshot()).problem is None


async def test_busy_session_elsewhere_waits_and_creates_no_run(bench: Bench) -> None:
    s = uuid4()
    a = bench.group(s)
    bench.busy.add(s)
    await bench.work.request([a], T0)
    task = start(bench.engine())
    await asyncio.sleep(0.1)
    assert not task.done() and bench.crawler.started == []
    assert await bench.runs.list() == []
    bench.busy.clear()
    await finished(task)
    assert bench.crawler.started == [a]


async def test_session_taken_at_the_last_moment_gives_the_group_back(bench: Bench) -> None:
    a = bench.group(uuid4())
    bench.crawler.fail[a] = SessionBusyError()
    await bench.work.request([a], T0)
    task = start(bench.engine())
    await until(lambda: len(bench.crawler.started) >= 2)  # tried again: not lost
    del bench.crawler.fail[a]
    await finished(task)
    assert await results(bench) == [RunResult.COMPLETE]


async def test_group_given_back_while_the_queue_is_read_is_not_left_waiting(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = bench.group(uuid4())
    bench.crawler.fail[a] = SessionBusyError()
    await bench.work.request([a], T0)
    engine = bench.engine()
    read = asyncio.Event()
    snapshot, discard = bench.work.snapshot, bench.runs.discard

    async def late_snapshot(now: datetime) -> WorkSnapshot:
        snap = await snapshot(now)
        if snap.running and not read.is_set():
            # Read while the group is held; the engine gets it after the group is given back.
            del bench.crawler.fail[a]
            read.set()
            await until(lambda: not engine._visits)
        return snap

    async def discard_after_read(run_id: UUID) -> None:
        await read.wait()
        await discard(run_id)

    monkeypatch.setattr(bench.work, "snapshot", late_snapshot)
    monkeypatch.setattr(bench.runs, "discard", discard_after_read)
    await finished(start(engine))
    assert bench.crawler.started == [a, a]
    assert (await bench.snapshot()).waiting == ()


async def test_leaving_gives_the_group_back_as_interrupted(bench: Bench) -> None:
    a = bench.group(uuid4())
    bench.crawler.gate(a)
    await bench.work.request([a], T0)
    task = start(bench.engine())
    await until(lambda: bench.crawler.progressed == [a])
    bench.leave = True
    await finished(task)
    assert bench.crawler.running == 0
    run = (await bench.runs.list())[0]
    assert run.finished_at is not None
    assert run.steps[0].result is RunResult.INTERRUPTED
    snap = await bench.snapshot()
    assert snap.running == () and [w.target_id for w in snap.waiting] == [a]


async def test_nothing_to_do_returns_at_once(bench: Bench) -> None:
    async with asyncio.timeout(1):
        await bench.engine().run()
    assert bench.crawler.started == []
    assert (await bench.snapshot()).last_seen_at == T0


class FakeUsage(BrowserUsage):
    samples = 0

    def __init__(self, profile_dir: Path) -> None:
        super().__init__(profile_dir)
        self.peak_mb, self.cpu_seconds = 321, 7

    def sample(self) -> None:
        FakeUsage.samples += 1
        if FakeUsage.samples == 2:
            raise RuntimeError("secret post text")


async def test_one_line_per_visit_with_numbers_only(
    bench: Bench, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)  # from the start: the first visit may end before the second
    FakeUsage.samples = 0
    a, b = bench.group(uuid4()), bench.group(uuid4())
    bench.crawler.gate(a)
    await bench.work.request([a, b], T0)
    task = start(bench.engine(usage=FakeUsage))
    await until(lambda: set(bench.crawler.progressed) == {a, b} and FakeUsage.samples >= 3)
    bench.crawler.gate(a).set()
    await finished(task)
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Visit ended")]
    assert len(lines) == 2
    assert all(line.endswith("browser peak 321 MB, cpu 7 s") for line in lines)
    assert "Nhóm thử" not in caplog.text and "secret post text" not in caplog.text
    assert await results(bench) == [RunResult.COMPLETE, RunResult.COMPLETE]
