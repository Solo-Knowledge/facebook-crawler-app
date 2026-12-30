"""The `fbcrawler-desktop` program: the app in its own window, one per data folder.

It shares the data folder, the lock and the start-up checks with `fbcrawler-app`. It runs
without a console, so it never prints: everything the person must know goes through `Shell`.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import NoReturn

from fbcrawler.api import cli
from fbcrawler.api.cli import say
from fbcrawler.api.security import new_token
from fbcrawler.api.server import AppServer, ServerStartError
from fbcrawler.api.services import Services
from fbcrawler.core.config.logs import start_logging, stop_logging
from fbcrawler.core.config.paths import Paths
from fbcrawler.desktop.selftest import ConsoleShell, run_selftest
from fbcrawler.desktop.shell import Shell

log = logging.getLogger(__name__)

CLOSE_QUESTION = "Đang crawl. Đóng app sẽ dừng lượt đang chạy; bài đã đọc vẫn được giữ. Đóng app?"
IN_BROWSER = "App đang chạy trong trình duyệt. Bấm OK để tắt app."
NO_WEBVIEW = (
    "Máy chưa có Microsoft Edge WebView2 Runtime nên app không mở được cửa sổ riêng. "
    "App sẽ mở trong trình duyệt mặc định. Muốn có cửa sổ riêng, hãy cài WebView2 Runtime "
    "từ https://developer.microsoft.com/microsoft-edge/webview2/ rồi mở lại app."
)
WINDOW_FAILED = (
    "Không mở được cửa sổ của app ({kind}). App sẽ mở trong trình duyệt mặc định; "
    "chi tiết ở file log của app."
)


class _ArgumentError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    """Errors become an exception: without a console argparse would exit silently."""

    def error(self, message: str) -> NoReturn:
        raise _ArgumentError(message)


def _parser() -> _Parser:
    parser = _Parser(prog="fbcrawler-desktop", description="Facebook Crawler", add_help=False)
    parser.add_argument("--data")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--selftest", metavar="REPORT_FILE")
    parser.add_argument("--browser")
    return parser


def frozen() -> bool:
    """Whether this is the packaged program."""
    return bool(getattr(sys, "frozen", False))


def bundled_web() -> Path | None:
    """The screen inside the packaged program, or None when running from source."""
    if not frozen():
        return None
    return Path(getattr(sys, "_MEIPASS")) / "web" / "dist"  # noqa: B009


def check_data(data: Path) -> None:
    """Refuse a data folder inside the source folder, or inside the packaged program's folder.

    Raises StartError.
    """
    if frozen():
        program = Path(sys.executable).resolve().parent
        if data.is_relative_to(program):
            raise cli.StartError(
                f"Thư mục dữ liệu {data} nằm trong thư mục của app; khi cập nhật app dữ liệu "
                "có thể bị xóa. Hãy chọn thư mục khác bằng --data."
            )
        return
    cli.check_data_folder(data, cli.repo_root())


def open_packaged(paths: Paths) -> tuple[Services, Path]:
    """Open the data with the screen that ships inside the program; never calls npm."""
    web = bundled_web()
    if web is None or not (web / "index.html").is_file():
        raise cli.StartError("Bản app này thiếu giao diện; hãy cài lại app từ bản build mới.")
    return cli.open_app(paths, None, web)


def _already_running(data: Path) -> str:
    return (
        f"App đang chạy với thư mục dữ liệu {data} ở nơi khác (trong trình duyệt hoặc bằng "
        "lệnh fbcrawler-app). Hãy dùng app đang chạy, hoặc tắt nó rồi mở lại."
    )


def run(argv: Sequence[str], shell: Shell) -> int:
    """Run the app until its window is closed; returns the exit code."""
    try:
        args = _parser().parse_args(list(argv))
    except _ArgumentError as error:
        shell.message(f"Tham số không hợp lệ: {error}")
        return 1
    data = cli.data_folder(args.data)
    try:
        check_data(data)
    except cli.StartError as error:
        shell.message(str(error))
        return 1
    paths = Paths.create(data)
    # The lock comes first: only its holder may open the data, which ends unfinished runs.
    lock = cli.AppLock(paths)
    try:
        lock.acquire()
    except cli.AppRunningError:
        if shell.focus_running():
            return 0
        shell.message(_already_running(data))
        return 1
    try:
        if args.selftest:
            return _selftest(paths, args, shell)
        return _run(paths, args.port, shell)
    finally:
        lock.release()


def _open(paths: Paths) -> tuple[Services, Path]:
    return open_packaged(paths) if frozen() else cli.open_app(paths, cli.repo_root())


def _selftest(paths: Paths, args: argparse.Namespace, shell: Shell) -> int:
    """Run the self-test; it opens its own services, so only the screen is looked up here."""
    web = bundled_web() or (cli.repo_root() or Path()) / "web" / "dist"
    window: Callable[[str], None] | None = None
    if sys.platform == "win32":
        from fbcrawler.desktop import windows

        window = windows.check_window

    try:
        return run_selftest(Path(args.selftest), paths, web, args.browser, window)
    except OSError as failure:
        shell.message(f"Không ghi được file báo cáo ({type(failure).__name__}).")
        return 1


def _run(paths: Paths, port: int, shell: Shell) -> int:
    try:
        services, web_dir = _open(paths)
    except cli.StartError as error:
        shell.message(str(error))
        return 1
    handler = start_logging(paths.logs, services.settings.load().log_days)
    try:
        server = AppServer(services, new_token(), web_dir)
        try:
            url = server.start(port)
        except ServerStartError as error:
            shell.message(str(error))
            return 1
        try:
            _show(shell, server, url)
        finally:
            server.stop()
        return 0
    finally:
        stop_logging(handler)


def _show(shell: Shell, server: AppServer, url: str) -> None:
    def may_close() -> bool:
        return not server.is_working() or shell.confirm(CLOSE_QUESTION)

    if not shell.has_window_support():
        shell.message(NO_WEBVIEW)
        _in_browser(shell, url, may_close)
        return
    try:
        shell.show(url, may_close)
    except Exception as failure:  # noqa: BLE001 - the kind is enough, the text may be long
        log.error("Window failed: %s", type(failure).__name__)
        shell.message(WINDOW_FAILED.format(kind=type(failure).__name__))
        _in_browser(shell, url, may_close)


def _in_browser(shell: Shell, url: str, may_close: Callable[[], bool]) -> None:
    shell.open_browser(url)
    while True:
        shell.message(IN_BROWSER)
        if may_close():
            return


def main() -> int:
    if "--worker" in sys.argv[1:]:
        # The packaged program is also the worker: no window and no `app.lock` on any platform.
        from fbcrawler.worker.main import run as run_worker

        return run_worker([arg for arg in sys.argv[1:] if arg != "--worker"])
    if sys.platform == "win32":  # mypy checks this branch only with --platform win32
        from fbcrawler.desktop.windows import WindowsShell

        shell = WindowsShell()
        try:
            return run(sys.argv[1:], shell)
        except Exception as failure:  # noqa: BLE001 - without a console it would vanish unseen
            log.error("App failed: %s", type(failure).__name__)
            shell.message(f"App gặp lỗi không mong đợi ({type(failure).__name__}) nên phải dừng.")
            return 1
    if "--selftest" in sys.argv[1:]:
        return run(sys.argv[1:], ConsoleShell())
    say(
        "fbcrawler-desktop chỉ chạy trên Windows. Trên hệ điều hành này hãy dùng lệnh "
        "fbcrawler-app.",
        error=True,
    )
    return 1
