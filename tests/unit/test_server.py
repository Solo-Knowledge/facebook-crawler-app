"""The API server that runs in its own thread, as the desktop app uses it."""

from __future__ import annotations

import asyncio
import inspect
import socket
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest

from fbcrawler.api.security import cookie_name
from fbcrawler.api.server import AppServer, ServerStartError
from fbcrawler.api.services import Services, build_services
from fbcrawler.core.application.crawl import CrawlProgress
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.config.settings import CrawlLimits
from fbcrawler.core.domain.groups import GroupInfo
from tests.support.worker import InProcessStarter

TOKEN = "server-token-0123456789abcdef"


class WaitingCrawler:
    """A crawl that only ends when it is cancelled."""

    async def crawl(
        self,
        target_id: UUID,
        limits: CrawlLimits,
        headed: bool,
        on_progress: Callable[[UUID, CrawlProgress], None],
    ) -> UUID:
        await asyncio.Event().wait()
        raise AssertionError("unreachable")


class Recorder:
    """Services whose `start` remembers the loop of the server and `close` is counted."""

    def __init__(self, services: Services) -> None:
        self.services = services
        self.loop: asyncio.AbstractEventLoop | None = None
        self.closed = 0
        start, close = services.start, services.close

        async def recording_start() -> None:
            self.loop = asyncio.get_running_loop()
            await start()

        async def recording_close() -> None:
            self.closed += 1
            await close()

        services.start = recording_start  # type: ignore[method-assign]
        services.close = recording_close  # type: ignore[method-assign]

    def call(self, work: Callable[[], Any]) -> Any:
        """Run `work` on the server's loop and return what it gives."""
        assert self.loop is not None

        async def inside() -> Any:
            result = work()
            return await result if inspect.isawaitable(result) else result

        return asyncio.run_coroutine_threadsafe(inside(), self.loop).result(10)


@pytest.fixture
def recorder(tmp_path: Path) -> Recorder:
    starter = InProcessStarter(WaitingCrawler())
    services = build_services(Paths.create(tmp_path / "data"), starter)
    starter.attach(services)
    return Recorder(services)


def test_start_serves_on_loopback_and_needs_the_token(recorder: Recorder, tmp_path: Path) -> None:
    server = AppServer(recorder.services, TOKEN, tmp_path)
    url = server.start()
    try:
        assert url.startswith("http://127.0.0.1:")
        assert url.endswith(f"/open?token={TOKEN}")
        port = int(url.split(":")[2].split("/")[0])
        base = f"http://127.0.0.1:{port}"
        assert httpx.get(f"{base}/api/queue").status_code == 401
        signed = httpx.get(f"{base}/api/queue", cookies={cookie_name(port): TOKEN})
        assert signed.status_code == 200
        opened = httpx.get(url)
        assert opened.status_code == 303
        assert not server.is_working()
    finally:
        server.stop()
    assert recorder.closed == 1
    with pytest.raises(httpx.ConnectError):
        httpx.get(f"{base}/api/queue")


def test_a_running_crawl_does_not_count_as_working(recorder: Recorder, tmp_path: Path) -> None:
    """The crawl belongs to the worker, which goes on after the app closes."""
    targets = recorder.services.targets

    async def add_group() -> UUID:
        info = GroupInfo("123", "Nhóm", "https://www.facebook.com/groups/123/")
        await targets.add([info], uuid4())
        (target,) = await targets.list()
        return target.id

    target_id = asyncio.run(add_group())
    server = AppServer(recorder.services, TOKEN, tmp_path)
    server.start()
    try:
        assert not server.is_working()
        services = recorder.services
        assert recorder.call(lambda: services.work.request([target_id], datetime.now(UTC))) == 1
        recorder.call(services.wake_worker)

        def running() -> bool:
            snapshot = recorder.call(lambda: services.work.snapshot(datetime.now(UTC)))
            return bool(snapshot.running)

        deadline = time.monotonic() + 10
        while not running():
            assert time.monotonic() < deadline, "the worker did not start the group"
            time.sleep(0.02)
        assert not server.is_working()
    finally:
        server.stop()
    assert not server.is_working()


def test_a_running_operation_counts_as_working(recorder: Recorder, tmp_path: Path) -> None:
    from fbcrawler.api.operations import Outcome

    server = AppServer(recorder.services, TOKEN, tmp_path)
    server.start()
    try:

        async def forever() -> Outcome:
            await asyncio.Event().wait()
            raise AssertionError("unreachable")

        recorder.call(lambda: recorder.services.operations.start("login", "s", None, forever))
        assert server.is_working()
    finally:
        server.stop()


def test_a_port_in_use_is_a_clear_error_and_closes_the_services(
    recorder: Recorder, tmp_path: Path
) -> None:
    taken = socket.socket()
    taken.bind(("127.0.0.1", 0))
    taken.listen()
    port = taken.getsockname()[1]
    try:
        with pytest.raises(ServerStartError) as raised:
            AppServer(recorder.services, TOKEN, tmp_path).start(port)
    finally:
        taken.close()
    assert str(raised.value) == f"Không mở được cổng {port}; hãy thử cổng khác bằng --port."
    assert recorder.closed == 1


def test_a_failed_startup_says_where_the_log_is(recorder: Recorder, tmp_path: Path) -> None:
    async def broken() -> None:
        raise RuntimeError("SECRET startup detail")

    recorder.services.start = broken  # type: ignore[method-assign]
    with pytest.raises(ServerStartError) as raised:
        AppServer(recorder.services, TOKEN, tmp_path).start(timeout=20)
    message = str(raised.value)
    assert str(recorder.services.paths.logs / "app.log") in message
    assert "SECRET" not in message
    assert recorder.closed == 1


def test_stop_without_start_does_nothing(recorder: Recorder, tmp_path: Path) -> None:
    AppServer(recorder.services, TOKEN, tmp_path).stop()
    assert recorder.closed == 0


def test_a_start_that_takes_too_long_still_closes_the_services(
    recorder: Recorder, tmp_path: Path
) -> None:
    start = recorder.services.start

    async def slow() -> None:
        await asyncio.sleep(1)
        await start()

    recorder.services.start = slow  # type: ignore[method-assign]
    with pytest.raises(ServerStartError):
        AppServer(recorder.services, TOKEN, tmp_path).start(timeout=0.2)
    assert recorder.closed == 1
