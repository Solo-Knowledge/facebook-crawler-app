"""Requests, holds and worker state kept in the database."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from fbcrawler.core.adapters.database.engine import SessionFactory, open_database
from fbcrawler.core.adapters.database.runs import RunRepository
from fbcrawler.core.adapters.database.work import (
    HOLD,
    MAX_INTERRUPTIONS,
    HoldLostError,
    Problem,
    WorkRepository,
)
from fbcrawler.core.domain.results import RunResult
from tests.database.conftest import make_attempt

T0 = datetime(2026, 12, 30, 8, 0, tzinfo=UTC)
A = uuid4()
B = uuid4()


def group(database: SessionFactory, name: str = "g") -> UUID:
    return make_attempt(database, name).target_id


async def test_two_holders_never_get_the_same_group(tmp_path: Path) -> None:
    path = f"sqlite:///{tmp_path / 'shared.db'}"
    first, second = open_database(path), open_database(path)
    groups = [group(first, f"g{i}") for i in range(20)]
    work_a, work_b = WorkRepository(first), WorkRepository(second)
    assert await work_a.request(groups, T0) == 20

    async def grab(work: WorkRepository, holder: UUID) -> list[UUID]:
        return [g for g in groups if await work.claim(holder, g, T0)]

    won_a, won_b = await asyncio.gather(grab(work_a, A), grab(work_b, B))
    assert len(won_a) + len(won_b) == 20 and not set(won_a) & set(won_b)


async def test_order_of_one_request_is_kept(database: SessionFactory) -> None:
    work = WorkRepository(database)
    g1, g2, g3 = (group(database, n) for n in "123")
    assert await work.request([g3, g1, g2], T0) == 3
    assert [w.target_id for w in (await work.snapshot(T0)).waiting] == [g3, g1, g2]
    assert await work.request([g1], T0) == 0


async def open_run(database: SessionFactory, target: UUID) -> UUID:
    runs = RunRepository(database)
    run_id = await runs.start(target, uuid4(), {}, session_name="s")
    await runs.start_step(run_id, "DISCOVER")
    return run_id


async def test_expired_hold_closes_the_run_and_waits_again(database: SessionFactory) -> None:
    work = WorkRepository(database)
    g = group(database)
    await work.request([g], T0)
    assert await work.claim(A, g, T0)
    run_id = await open_run(database, g)
    late = T0 + HOLD + timedelta(seconds=1)
    assert await work.expire(late) == 1
    run = await RunRepository(database).get(run_id)
    assert run is not None
    assert run.steps[0].result is RunResult.INTERRUPTED and run.steps[0].reason == "WORKER_LOST"
    assert [w.target_id for w in (await work.snapshot(late)).waiting] == [g]
    assert await work.claim(B, g, late)


async def test_third_interruption_in_a_row_gives_up(database: SessionFactory) -> None:
    work = WorkRepository(database)
    g = group(database)
    await work.request([g], T0)
    now = T0
    for _ in range(MAX_INTERRUPTIONS):
        assert await work.claim(A, g, now)
        now += HOLD + timedelta(seconds=1)
        await work.expire(now)
    snap = await work.snapshot(now)
    assert snap.waiting == () and snap.interrupted == {g}
    assert await work.request([g], now) == 1
    snap = await work.snapshot(now)
    assert [w.target_id for w in snap.waiting] == [g] and snap.interrupted == frozenset()


async def test_a_stop_asked_before_the_crash_is_not_undone_by_the_retry(
    database: SessionFactory,
) -> None:
    work = WorkRepository(database)
    g = group(database)
    await work.request([g], T0)
    await work.claim(A, g, T0)
    await work.stop([g], T0)
    assert (await work.snapshot(T0)).running[0].stopping
    late = T0 + HOLD + timedelta(seconds=1)
    await work.expire(late)
    assert (await work.snapshot(late)).waiting == ()


async def test_clock_set_back_does_not_block_the_group(database: SessionFactory) -> None:
    work = WorkRepository(database)
    g = group(database)
    await work.request([g], T0)
    await work.claim(A, g, T0)
    back = T0 - timedelta(hours=1)
    snap = await work.snapshot(back)
    assert snap.running == () and [w.target_id for w in snap.waiting] == [g]
    await work.expire(back)
    assert await work.claim(B, g, back)


async def test_paused_refuses_claims_and_keeps_requests(database: SessionFactory) -> None:
    work = WorkRepository(database)
    g = group(database)
    await work.request([g], T0)
    await work.set_paused(True)
    assert not await work.claim(A, g, T0)
    snap = await work.snapshot(T0)
    assert snap.paused and [w.target_id for w in snap.waiting] == [g]
    await work.set_paused(False)
    assert await work.claim(A, g, T0)


async def test_give_back_keeps_the_request_and_counts_no_interruption(
    database: SessionFactory,
) -> None:
    work = WorkRepository(database)
    g = group(database)
    await work.request([g], T0)
    await work.claim(A, g, T0)
    run_id = await open_run(database, g)
    await work.give_back(A, g, T0)
    snap = await work.snapshot(T0)
    assert [w.target_id for w in snap.waiting] == [g] and snap.interrupted == frozenset()
    run = await RunRepository(database).get(run_id)
    assert run is not None and run.finished_at is not None
    assert run.steps[0].result is RunResult.INTERRUPTED
    for _ in range(MAX_INTERRUPTIONS + 1):
        await work.claim(A, g, T0)
        await work.give_back(A, g, T0)
    assert [w.target_id for w in (await work.snapshot(T0)).waiting] == [g]


async def test_a_holder_that_lost_the_group_changes_nothing(database: SessionFactory) -> None:
    work = WorkRepository(database)
    g = group(database)
    await work.request([g], T0)
    await work.claim(A, g, T0)
    late = T0 + HOLD + timedelta(seconds=1)
    await work.expire(late)
    assert await work.claim(B, g, late)
    beat = await work.beat(A, g, late, run_id=None, progress=None, renew=True)
    assert not beat.held
    await work.finish(A, g)
    await work.skip(A, g)
    await work.give_back(A, g, late)
    snap = await work.snapshot(late)
    assert [r.target_id for r in snap.running] == [g] and snap.skipped == frozenset()
    with pytest.raises(HoldLostError):
        work.guard(A, g, lambda: late)(database())
    work.guard(B, g, lambda: late)(database())
    assert (await work.beat(B, g, late, run_id=None, progress={"posts": 1}, renew=True)).held
    await work.finish(B, g)
    assert (await work.snapshot(late)).running == ()


async def test_live_hold_keeps_its_run_open_and_an_old_open_run_is_closed(
    database: SessionFactory,
) -> None:
    work = WorkRepository(database)
    g, other = group(database, "a"), group(database, "b")
    await work.request([g], T0)
    await work.claim(A, g, T0)
    live = await open_run(database, g)
    old = await open_run(database, other)
    # `make_attempt` left one open run on `other` too, so two runs are closed
    assert await work.expire(T0 + timedelta(seconds=5)) == 2
    runs = RunRepository(database)
    kept, closed = await runs.get(live), await runs.get(old)
    assert kept is not None and kept.finished_at is None
    assert closed is not None and closed.steps[0].reason == "APP_CLOSED"


async def test_request_clears_the_problem_and_needs_worker_follows(
    database: SessionFactory,
) -> None:
    work = WorkRepository(database)
    g = group(database)
    assert not await work.needs_worker(T0)
    await work.request([g], T0)
    assert await work.needs_worker(T0)
    await work.set_problem(Problem("BROWSER_FAILED", "x"))
    assert not await work.needs_worker(T0)
    assert (await work.snapshot(T0)).problem == Problem("BROWSER_FAILED", "x")
    await work.cancel([g], T0)
    await work.request([g], T0)
    assert (await work.snapshot(T0)).problem is None and await work.needs_worker(T0)
    await work.claim(A, g, T0)
    assert not await work.needs_worker(T0)
    assert await work.needs_worker(T0 + HOLD + timedelta(seconds=1))
    await work.seen(T0, by_task=True)
    assert (await work.snapshot(T0)).last_task_wake_at == T0
