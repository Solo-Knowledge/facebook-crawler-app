"""Unit tests for BoundedIO bounded thread pool executor and concurrency control."""

from __future__ import annotations

import asyncio
import time

import pytest

from fbcli.adapters.runtime.io import BoundedIO


@pytest.mark.asyncio
async def test_bounded_io_executes_sync_work() -> None:
    io = BoundedIO(workers=2, max_inflight=2)
    try:

        def sync_add(a: int, b: int) -> int:
            return a + b

        res = await io.call(lambda: sync_add(2, 3))
        assert res == 5
    finally:
        await io.close()


@pytest.mark.asyncio
async def test_bounded_io_limits_inflight_work() -> None:
    io = BoundedIO(workers=2, max_inflight=2)
    running = 0
    max_observed = 0

    def slow_task() -> str:
        nonlocal running, max_observed
        running += 1
        max_observed = max(max_observed, running)
        time.sleep(0.05)
        running -= 1
        return "ok"

    try:
        tasks = [asyncio.create_task(io.call(slow_task)) for _ in range(5)]
        results = await asyncio.gather(*tasks)
        assert results == ["ok"] * 5
        assert max_observed <= 2
    finally:
        await io.close()


@pytest.mark.asyncio
async def test_waiter_cancellation_leaks_no_permit() -> None:
    """When a coroutine waiting for a permit is cancelled, the semaphore permit is not leaked."""
    io = BoundedIO(workers=1, max_inflight=1)

    blocker_started = asyncio.Event()

    def blocking_work() -> None:
        blocker_started.set()
        time.sleep(0.1)

    try:
        # First task takes the only slot
        t1 = asyncio.create_task(io.call(blocking_work))
        await blocker_started.wait()

        # Second task waits for slot
        t2 = asyncio.create_task(io.call(lambda: "t2"))
        await asyncio.sleep(0.01)

        # Cancel second task while waiting
        t2.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t2

        await t1

        # Third task should still be able to acquire the permit and run
        t3_res = await io.call(lambda: "t3")
        assert t3_res == "t3"
    finally:
        await io.close()
