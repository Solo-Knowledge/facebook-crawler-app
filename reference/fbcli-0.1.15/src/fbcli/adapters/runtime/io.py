"""Bounded I/O executor with inflight concurrency limits."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import TypeVar

T = TypeVar("T")


class BoundedIO:
    """Bounded thread pool executor limiting concurrent inflight sync calls."""

    def __init__(self, workers: int = 4, max_inflight: int = 4) -> None:
        self._workers = workers
        self._max_inflight = max_inflight
        self._executor = ThreadPoolExecutor(max_workers=workers)
        self._semaphore = asyncio.Semaphore(max_inflight)
        self._closed = False

    async def call(self, work: Callable[[], T]) -> T:
        """Execute sync callable under semaphore-bounded thread pool."""
        if self._closed:
            raise RuntimeError("BoundedIO is closed")

        async with self._semaphore:
            loop = asyncio.get_running_loop()
            return await loop.run_in_executor(self._executor, work)

    async def close(self) -> None:
        """Drain and shutdown thread pool executor."""
        self._closed = True
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self._executor.shutdown, True)
