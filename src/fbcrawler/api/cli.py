"""Command line of fbcrawler-app: lock the data folder, open it, serve the API."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import sys
import webbrowser
from collections.abc import Sequence
from pathlib import Path
from typing import IO

import portalocker
import uvicorn  # noqa: F401 - tests replace its classes through this module

from fbcrawler.api.security import new_token
from fbcrawler.api.server import (
    bind_loopback,
    build_server,
    failed_start_message,
    open_address,
    port_message,
)
from fbcrawler.api.services import Services, build_services
from fbcrawler.api.web_build import WebBuildError, ensure_web_built
from fbcrawler.core.adapters.database.engine import (
    DatabaseOpenError,
    SchemaMismatchError,
    UnsupportedDatabaseError,
    UpgradeError,
)
from fbcrawler.core.adapters.database.location import needs_quiet
from fbcrawler.core.adapters.worker_process import WorkerBusyError, clear_leave, without_worker
from fbcrawler.core.config.logs import start_logging, stop_logging
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.config.settings import SettingsError, SettingsStore


class AppRunningError(Exception):
    """Another app already holds this data folder."""


class AppLock:
    """Only one app per data folder; the OS frees the lock if the process dies."""

    def __init__(self, paths: Paths) -> None:
        self._path = paths.base / "app.lock"
        self._file: IO[str] | None = None

    def acquire(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        file = self._path.open("a", encoding="utf-8")
        try:
            portalocker.lock(
                file, portalocker.LockFlags.EXCLUSIVE | portalocker.LockFlags.NON_BLOCKING
            )
        except portalocker.AlreadyLocked:
            file.close()
            raise AppRunningError from None
        except BaseException:
            file.close()
            raise
        self._file = file

    def release(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None


def repo_root() -> Path | None:
    """The source folder when the app runs from the repository, otherwise None."""
    root = Path(__file__).resolve().parents[3]
    return root if (root / "pyproject.toml").is_file() and (root / "src").is_dir() else None


def default_data_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base) / "FacebookCrawler"
    return Path.home() / ".local" / "share" / "facebook-crawler"


def say(text: str, *, error: bool = False) -> None:
    stream = sys.stderr if error else sys.stdout
    if stream is None:
        return
    with contextlib.suppress(OSError, ValueError):
        try:
            print(text, file=stream, flush=True)
        except UnicodeEncodeError:
            print(text.encode("ascii", "replace").decode("ascii"), file=stream, flush=True)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fbcrawler-app", description="Facebook Crawler")
    parser.add_argument("--data", help="thư mục dữ liệu (mặc định theo hệ điều hành)")
    parser.add_argument("--port", type=int, default=0, help="cổng nghe; 0 là tự chọn")
    parser.add_argument("--no-browser", action="store_true", help="không tự mở trình duyệt")
    return parser


class StartError(Exception):
    """The app cannot open its data; the message says why and what to do."""


def data_folder(given: str | None) -> Path:
    return (Path(given).expanduser() if given else default_data_dir()).resolve()


def check_data_folder(data: Path, root: Path | None) -> None:
    """Refuse a data folder inside the repository; raises StartError."""
    if root is not None and data.is_relative_to(root):
        raise StartError(
            f"Thư mục dữ liệu {data} nằm trong thư mục mã nguồn, nơi dữ liệu có thể bị đưa lên "
            "kho công khai. Hãy chọn thư mục khác bằng --data."
        )


def _build(paths: Paths) -> Services:
    """Build the services; an upgrade or a move waits for the worker to leave."""
    if needs_quiet(SettingsStore(paths).load()):
        with without_worker(paths):
            return build_services(paths)
    return build_services(paths)


def open_app(
    paths: Paths, root: Path | None, ready_web: Path | None = None
) -> tuple[Services, Path]:
    """Build the screen if needed and open the data. Only the holder of `app.lock` may call this.

    `ready_web` is a screen that is already built (the packaged app): npm is never called.

    Raises StartError.
    """
    try:
        if ready_web is not None:
            web_dir = ready_web
        elif root is None:
            raise WebBuildError("Chưa dựng được giao diện: hãy chạy app từ mã nguồn của dự án")
        else:
            web_dir = ensure_web_built(root)
        clear_leave(paths)  # a request left by an app that died
        services = _build(paths)
    except (
        WorkerBusyError,
        WebBuildError,
        SettingsError,
        DatabaseOpenError,
        SchemaMismatchError,
        UnsupportedDatabaseError,
        UpgradeError,
    ) as error:
        raise StartError(str(error)) from None
    return services, web_dir


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    data = data_folder(args.data)
    root = repo_root()
    try:
        check_data_folder(data, root)
    except StartError as error:
        say(str(error), error=True)
        return 1
    paths = Paths.create(data)
    lock = AppLock(paths)
    try:
        lock.acquire()
    except AppRunningError:
        say(f"App đang chạy với thư mục dữ liệu {data}. Hãy dùng cửa sổ lệnh đã mở.", error=True)
        return 1
    try:
        return _run(paths, root, args.port, not args.no_browser)
    finally:
        lock.release()


def _run(paths: Paths, root: Path | None, port: int, open_browser: bool) -> int:
    try:
        services, web_dir = open_app(paths, root)
    except StartError as error:
        say(str(error), error=True)
        return 1
    handler = start_logging(paths.logs, services.settings.load().log_days)
    try:
        return asyncio.run(_serve(services, new_token(), web_dir, port, open_browser))
    except KeyboardInterrupt:
        return 0
    finally:
        stop_logging(handler)


async def _serve(
    services: Services, token: str, web_dir: Path, port: int, open_browser: bool
) -> int:
    try:
        sock = bind_loopback(port)
    except OSError:
        say(port_message(port), error=True)
        await services.close()
        return 1
    actual = sock.getsockname()[1]
    server = build_server(services, token, web_dir)
    task = asyncio.ensure_future(server.serve(sockets=[sock]))
    while not server.started and not task.done():
        await asyncio.sleep(0.05)
    if server.started:
        url = open_address(actual, token)
        say(f"Mở địa chỉ này trong trình duyệt: {url}")
        if open_browser:
            webbrowser.open(url)
    try:
        await task
    except Exception as failure:  # noqa: BLE001 - the kind is logged, never the text
        logging.getLogger(__name__).error("Server ended: %s", type(failure).__name__)
    if not server.started:
        say(failed_start_message(services.paths), error=True)
        await services.close()
        return 1
    return 0
