"""Command line of fbcrawler-app: lock the data folder, open it, serve the API."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import logging.handlers
import os
import socket
import sys
import webbrowser
from collections.abc import Sequence
from pathlib import Path
from typing import IO

import portalocker
import uvicorn

from fbcrawler.api.app import create_app
from fbcrawler.api.security import new_token
from fbcrawler.api.services import Services, build_services
from fbcrawler.api.web_build import WebBuildError, ensure_web_built
from fbcrawler.core.adapters.database.engine import (
    SchemaMismatchError,
    UnsupportedDatabaseError,
    UpgradeError,
)
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.config.redaction import RedactionFilter
from fbcrawler.core.config.settings import SettingsError

LOG_FILE = "app.log"
LOG_BYTES = 5 * 1024 * 1024
LOG_FILES = 5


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


def _start_logging(paths: Paths) -> logging.Handler:
    paths.logs.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        paths.logs / LOG_FILE, maxBytes=LOG_BYTES, backupCount=LOG_FILES, encoding="utf-8"
    )
    handler.addFilter(RedactionFilter())
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    for name in ("fbcrawler", "uvicorn"):
        logger = logging.getLogger(name)
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return handler


def _stop_logging(handler: logging.Handler) -> None:
    for name in ("fbcrawler", "uvicorn"):
        logging.getLogger(name).removeHandler(handler)
    handler.close()


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    data = (Path(args.data).expanduser() if args.data else default_data_dir()).resolve()
    root = repo_root()
    if root is not None and data.is_relative_to(root):
        say(
            f"Thư mục dữ liệu {data} nằm trong thư mục mã nguồn, nơi dữ liệu có thể bị đưa lên "
            "kho công khai. Hãy chọn thư mục khác bằng --data.",
            error=True,
        )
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
        if root is None:
            raise WebBuildError("Chưa dựng được giao diện: hãy chạy app từ mã nguồn của dự án")
        web_dir = ensure_web_built(root)
        services = build_services(paths)
    except (
        WebBuildError,
        SettingsError,
        SchemaMismatchError,
        UnsupportedDatabaseError,
        UpgradeError,
    ) as error:
        say(str(error), error=True)
        return 1
    handler = _start_logging(paths)
    try:
        return asyncio.run(_serve(services, new_token(), web_dir, port, open_browser))
    except KeyboardInterrupt:
        return 0
    finally:
        _stop_logging(handler)


async def _serve(
    services: Services, token: str, web_dir: Path, port: int, open_browser: bool
) -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", port))
    except OSError:
        sock.close()
        say(f"Không mở được cổng {port}; hãy thử cổng khác bằng --port.", error=True)
        await services.close()
        return 1
    actual = sock.getsockname()[1]
    # Never log the access: the address of /open holds the token.
    config = uvicorn.Config(
        create_app(services, token, web_dir), log_config=None, access_log=False, lifespan="on"
    )
    server = uvicorn.Server(config)
    task = asyncio.ensure_future(server.serve(sockets=[sock]))
    while not server.started and not task.done():
        await asyncio.sleep(0.05)
    if server.started:
        url = f"http://127.0.0.1:{actual}/open?token={token}"
        say(f"Mở địa chỉ này trong trình duyệt: {url}")
        if open_browser:
            webbrowser.open(url)
    try:
        await task
    except Exception as failure:  # noqa: BLE001 - the kind is logged, never the text
        logging.getLogger(__name__).error("Server ended: %s", type(failure).__name__)
    if not server.started:
        say(
            f"App không khởi động được. Xem chi tiết trong {services.paths.logs / LOG_FILE}",
            error=True,
        )
        await services.close()
        return 1
    return 0
