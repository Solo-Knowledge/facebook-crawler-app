"""The API server: how both entry points build it, and a server that runs in its own thread.

The address of `/open` holds the token, so it is never logged.
"""

from __future__ import annotations

import asyncio
import logging
import socket
import threading
import time
from pathlib import Path

import uvicorn

from fbcrawler.api.app import create_app
from fbcrawler.api.services import Services
from fbcrawler.core.config.logs import LOG_FILE
from fbcrawler.core.config.paths import Paths

log = logging.getLogger(__name__)

HOST = "127.0.0.1"


class ServerStartError(Exception):
    """The server did not start; the message says why and what to do."""


def port_message(port: int) -> str:
    return f"Không mở được cổng {port}; hãy thử cổng khác bằng --port."


def failed_start_message(paths: Paths) -> str:
    return f"App không khởi động được. Xem chi tiết trong {paths.logs / LOG_FILE}"


def open_address(port: int, token: str) -> str:
    return f"http://{HOST}:{port}/open?token={token}"


def bind_loopback(port: int) -> socket.socket:
    """A socket on 127.0.0.1 only; raises OSError when the port cannot be used."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind((HOST, port))
    except OSError:
        sock.close()
        raise
    return sock


def build_server(services: Services, token: str, web_dir: Path) -> uvicorn.Server:
    """The uvicorn server of the app; its lifespan starts and closes the services."""
    config = uvicorn.Config(
        create_app(services, token, web_dir), log_config=None, access_log=False, lifespan="on"
    )
    return uvicorn.Server(config)


class AppServer:
    """Runs the API in a thread with its own event loop, for a caller that owns the main thread."""

    def __init__(self, services: Services, token: str, web_dir: Path) -> None:
        self._services = services
        self._token = token
        self._web_dir = web_dir
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None

    def start(self, port: int = 0, timeout: float = 60) -> str:
        """Start serving and return the address of `/open`.

        Raises ServerStartError; the services are closed by then.
        """
        try:
            sock = bind_loopback(port)
        except OSError:
            asyncio.run(self._services.close())
            raise ServerStartError(port_message(port)) from None
        actual = sock.getsockname()[1]
        server = build_server(self._services, self._token, self._web_dir)
        thread = threading.Thread(
            target=self._serve, args=(server, sock), name="fbcrawler-server", daemon=True
        )
        self._server, self._thread = server, thread
        thread.start()
        deadline = time.monotonic() + timeout
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        if not server.started:
            self.stop(timeout)
            raise ServerStartError(failed_start_message(self._services.paths))
        return open_address(actual, self._token)

    def stop(self, timeout: float = 60) -> None:
        """Stop serving; the lifespan shutdown stops the queue and closes the services."""
        server, thread = self._server, self._thread
        if server is None or thread is None:
            return
        server.should_exit = True
        thread.join(timeout)
        if thread.is_alive():
            server.force_exit = True
            thread.join(5)
        if thread.is_alive():
            log.warning("Server did not stop in time")

    def is_working(self) -> bool:
        """Whether a group runs or waits, or an operation runs.

        Read from another thread: each value read is a whole object, so a stale answer is
        possible but never a broken one.
        """
        snapshot = self._services.queue.snapshot()
        busy = self._services.operations.busy_keys()
        return snapshot.current is not None or bool(snapshot.waiting) or bool(busy)

    def _serve(self, server: uvicorn.Server, sock: socket.socket) -> None:
        async def serve() -> None:
            try:
                await server.serve(sockets=[sock])
            except Exception as failure:  # noqa: BLE001 - the kind is logged, never the text
                log.error("Server ended: %s", type(failure).__name__)
            finally:
                if not server.started:
                    # The lifespan never ran its shutdown, so nothing closed the services.
                    await self._services.close()

        try:
            asyncio.run(serve())
        except BaseException as failure:  # noqa: BLE001 - a thread must not die silently
            log.error("Server thread ended: %s", type(failure).__name__)
        finally:
            sock.close()
