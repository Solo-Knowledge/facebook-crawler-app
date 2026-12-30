"""The self-test of the packaged app: `--selftest REPORT_FILE [--browser PATH]`.

It writes one line per check, `Đạt: ...` or `Lỗi: ...`. A line names the check and, for an
error, the kind of failure; never the text of an exception, an address with the token, or any
content of the data folder.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from pathlib import Path

import httpx
from playwright.async_api import async_playwright

from fbcrawler.api import cli
from fbcrawler.api.security import new_token
from fbcrawler.api.server import AppServer, ServerStartError
from fbcrawler.api.services import Services, build_services
from fbcrawler.core.adapters.browser.installed import try_browser
from fbcrawler.core.config.paths import Paths

PASS = "Đạt: "
FAIL = "Lỗi: "
HTTP_TIMEOUT = 30.0


class _Report:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def passed(self, text: str) -> None:
        self.lines.append(PASS + text)

    def failed(self, text: str, failure: BaseException | None = None) -> None:
        kind = f" ({type(failure).__name__})" if failure is not None else ""
        self.lines.append(FAIL + text + kind)

    @property
    def ok(self) -> bool:
        return not any(line.startswith(FAIL) for line in self.lines)


def _get(
    client: httpx.Client, path: str, report: _Report, good: Callable[[httpx.Response], bool]
) -> None:
    label = path.split("?", 1)[0]
    try:
        reply = client.get(path)
    except httpx.HTTPError as failure:
        report.failed(f"GET {label} không trả lời", failure)
        return
    if good(reply):
        report.passed(f"GET {label} trả về {reply.status_code}")
    else:
        report.failed(f"GET {label} trả về {reply.status_code}")


def _http_checks(url: str, report: _Report) -> None:
    base, _, query = url.partition("/open?")
    with httpx.Client(base_url=base, timeout=HTTP_TIMEOUT) as client:
        # /open answers with a redirect (not followed) that sets the cookie the next calls need.
        _get(client, f"/open?{query}", report, lambda r: r.status_code == 303)
        _get(client, "/", report, lambda r: r.status_code == 200 and "<html" in r.text.lower())
        _get(client, "/api/setup", report, lambda r: r.status_code == 200)


async def _driver_check() -> None:
    async with async_playwright() as driver:
        if not driver.chromium.name:
            raise RuntimeError("driver")


def _serve_checks(
    services: Services, web_dir: Path, window: Callable[[str], None] | None, report: _Report
) -> None:
    server = AppServer(services, new_token(), web_dir)
    try:
        url = server.start(0, timeout=60)
    except ServerStartError:
        report.failed("Máy chủ của app không khởi động được")
        return
    try:
        report.passed("Máy chủ của app đã khởi động")
        _http_checks(url, report)
        if window is not None:
            try:
                window(url)
                report.passed("Cửa sổ của app mở và tải xong trang")
            except Exception as failure:  # noqa: BLE001 - the kind goes to the report
                report.failed("Cửa sổ của app không mở hoặc không tải xong trang", failure)
    finally:
        with contextlib.suppress(Exception):
            server.stop()


def run_selftest(
    report_file: Path,
    paths: Paths,
    web_dir: Path,
    browser: str | None,
    window: Callable[[str], None] | None = None,
) -> int:
    """Run every check, write the report and return 0 when all passed, otherwise 1.

    The caller holds the lock of the data folder. `window` opens the app window at an address and
    closes it once the page has loaded; it raises when that does not happen.
    """
    report = _Report()
    services: Services | None = None
    try:
        services = build_services(paths)
        report.passed(f"Mở được cơ sở dữ liệu trong {paths.base}")
    except Exception as failure:  # noqa: BLE001 - the kind goes to the report
        report.failed("Không mở được cơ sở dữ liệu", failure)
    if services is not None:
        _serve_checks(services, web_dir, window, report)
    try:
        asyncio.run(_driver_check())
        report.passed("Chạy và dừng được driver Playwright")
    except Exception as failure:  # noqa: BLE001
        report.failed("Không chạy được driver Playwright", failure)
    if browser:
        try:
            report.passed(asyncio.run(try_browser(browser)))
        except Exception as failure:  # noqa: BLE001
            report.failed("Không mở được trình duyệt đã chọn", failure)
    report_file.parent.mkdir(parents=True, exist_ok=True)
    report_file.write_text("\n".join(report.lines) + "\n", encoding="utf-8")
    return 0 if report.ok else 1


class ConsoleShell:
    """A shell without a window, for the self-test on a system that has no desktop app."""

    def message(self, text: str) -> None:
        cli.say(text, error=True)

    def confirm(self, text: str) -> bool:
        return True

    def focus_running(self) -> bool:
        return False

    def has_window_support(self) -> bool:
        return False

    def show(self, url: str, may_close: Callable[[], bool]) -> None:
        raise NotImplementedError

    def open_browser(self, url: str) -> None:
        raise NotImplementedError
