"""Finding installed Chromium-based browsers and checking that one really starts."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from playwright.async_api import BrowserContext, Page, async_playwright

from fbcrawler.core.adapters.console import no_window

_VERSION = re.compile(r"\d+(?:\.\d+){2,3}")
_VERSION_DIR = re.compile(r"\d+\.\d+\.\d+\.\d+")


class BrowserLaunchError(Exception):
    """The configured browser is missing or does not start."""

    def __init__(
        self, path: str | None, browser_version: str | None, supported_version: str, reason: str
    ) -> None:
        super().__init__(path, browser_version, supported_version, reason)
        self.path = path
        self.browser_version = browser_version
        self.supported_version = supported_version
        self.reason = reason

    def __str__(self) -> str:
        text = (
            f"{self.reason}. Trình duyệt: {self.path or '(chưa chọn)'}; "
            f"phiên bản: {self.browser_version or 'không rõ'}. "
        )
        if self.browser_version and other_version(self.browser_version, self.supported_version):
            text += (
                f"App được làm với phiên bản {self.supported_version}; lệch phiên bản có thể là "
                "nguyên nhân, nhưng không chắc. "
            )
        return text + "Hãy thử lại, chọn trình duyệt khác hoặc cập nhật trình duyệt."


def other_version(version: str, supported: str) -> bool:
    """Whether the main version differs; that alone never stops a browser from being used."""
    return version.split(".")[0] != supported.split(".")[0]


@dataclass(frozen=True)
class InstalledBrowser:
    """A browser executable found on this computer."""

    name: str
    path: str
    version: str | None


def supported_version() -> str:
    """The Chromium version the bundled Playwright driver is built for."""
    import playwright

    browsers = Path(playwright.__file__).parent / "driver" / "package" / "browsers.json"
    data = json.loads(browsers.read_text(encoding="utf-8"))
    for entry in data["browsers"]:
        if entry["name"] == "chromium":
            return str(entry["browserVersion"])
    raise LookupError("browsers.json không có chromium")


def browser_version(path: Path) -> str | None:
    """Version of the browser executable, without opening a window."""
    if sys.platform == "win32":
        # `chrome.exe --version` opens a real window there; the version folder is next to it.
        with contextlib.suppress(OSError):
            for entry in path.parent.iterdir():
                if entry.is_dir() and _VERSION_DIR.fullmatch(entry.name):
                    return entry.name
        return None
    try:
        result = subprocess.run(
            [str(path), "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            creationflags=no_window(),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    match = _VERSION.search(result.stdout)
    return match.group(0) if match else None


def _playwright_chromium() -> str | None:
    """Playwright's own Chromium, found on disk without starting a driver."""
    import playwright

    override = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if override == "0":
        root = Path(playwright.__file__).parent / "driver" / "package" / ".local-browsers"
    elif override:
        root = Path(override)
    elif sys.platform == "win32":
        root = Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"
    else:
        root = Path.home() / ".cache" / "ms-playwright"
    browsers = Path(playwright.__file__).parent / "driver" / "package" / "browsers.json"
    try:
        data = json.loads(browsers.read_text(encoding="utf-8"))
        revision = next(b["revision"] for b in data["browsers"] if b["name"] == "chromium")
    except (OSError, ValueError, StopIteration, KeyError):
        return None
    name = "chrome.exe" if sys.platform == "win32" else "chrome"
    for path in sorted((root / f"chromium-{revision}").glob(f"chrome-*/{name}")):
        if path.is_file():
            return str(path)
    return None


def _candidates() -> list[tuple[str, str]]:
    if sys.platform == "win32":
        files = os.environ.get("PROGRAMFILES", "C:\\Program Files")
        files_x86 = os.environ.get("PROGRAMFILES(X86)", "C:\\Program Files (x86)")
        local = os.environ.get("LOCALAPPDATA", "")
        chrome = Path("Google") / "Chrome" / "Application" / "chrome.exe"
        edge = Path("Microsoft") / "Edge" / "Application" / "msedge.exe"
        found = [
            ("Google Chrome", str(Path(files) / chrome)),
            ("Google Chrome", str(Path(files_x86) / chrome)),
            ("Microsoft Edge", str(Path(files) / edge)),
            ("Microsoft Edge", str(Path(files_x86) / edge)),
        ]
        if local:
            found.insert(2, ("Google Chrome", str(Path(local) / chrome)))
        return found
    return [
        ("Google Chrome", "/usr/bin/google-chrome"),
        ("Google Chrome", "/usr/bin/google-chrome-stable"),
        ("Chromium", "/usr/bin/chromium"),
        ("Chromium", "/usr/bin/chromium-browser"),
        ("Chromium", "/snap/bin/chromium"),
        ("Microsoft Edge", "/usr/bin/microsoft-edge"),
        ("Microsoft Edge", "/usr/bin/microsoft-edge-stable"),
    ]


def find_browsers() -> list[InstalledBrowser]:
    """Browsers found in the usual places, plus Playwright's own Chromium if present."""
    candidates = _candidates()
    bundled = _playwright_chromium()
    if bundled is not None:
        candidates.append(("Chromium của Playwright", bundled))
    found: list[InstalledBrowser] = []
    seen: set[str] = set()
    for name, path in candidates:
        if path in seen or not Path(path).is_file():
            continue
        seen.add(path)
        found.append(InstalledBrowser(name, path, browser_version(Path(path))))
    return found


async def try_browser(path: str) -> str:
    """Do in headed then headless mode what a crawl needs: scripts, a click and cookies.

    Returns a Vietnamese note on what was tested. Headed is skipped on Linux without a display.
    Raises BrowserLaunchError, naming the failed mode, if any step fails.
    """
    supported = supported_version()
    version = await asyncio.to_thread(browser_version, Path(path))
    if not Path(path).is_file():
        raise BrowserLaunchError(path, version, supported, "Không tìm thấy trình duyệt")
    can_show = sys.platform != "linux" or bool(os.environ.get("DISPLAY"))
    modes = [(True, "có cửa sổ"), (False, "ẩn")] if can_show else [(False, "ẩn")]
    for headed, label in modes:
        await _try_mode(path, version, supported, headed=headed, label=label)
    if can_show:
        note = "Trình duyệt hoạt động bình thường ở cả chế độ có cửa sổ và chế độ ẩn"
    else:
        note = "Mở được ở chế độ ẩn; máy không có màn hình nên chưa thử chế độ có cửa sổ"
    if version and other_version(version, supported):
        note += f". Phiên bản {version} khác {supported} của app nhưng vẫn dùng được"
    return note


async def _try_mode(
    path: str, version: str | None, supported: str, *, headed: bool, label: str
) -> None:
    try:
        with tempfile.TemporaryDirectory(
            prefix="fbcrawler-try-", ignore_cleanup_errors=True
        ) as profile:
            async with async_playwright() as driver:
                context = await driver.chromium.launch_persistent_context(
                    user_data_dir=profile, executable_path=path, headless=not headed, timeout=15000
                )
                try:
                    page = await context.new_page()
                    await page.goto("about:blank")
                    if headed:
                        await _hide_window(context, page)
                    if not await _works(context, page):
                        raise BrowserLaunchError(
                            path,
                            version,
                            supported,
                            f"Trình duyệt trả kết quả sai ở chế độ {label}",
                        )
                finally:
                    with contextlib.suppress(Exception):
                        await context.close()
    except BrowserLaunchError:
        raise
    except Exception as error:
        # Only the first line: no page is involved here, and the rest is the browser's own log.
        cause = (str(error).strip().splitlines() or [""])[0][:200]
        raise BrowserLaunchError(
            path,
            version,
            supported,
            f"Trình duyệt không chạy được ở chế độ {label} ({type(error).__name__}: {cause})",
        ) from error


async def _works(context: BrowserContext, page: Page) -> bool:
    """Use the parts of the driver a crawl relies on, without any network."""
    await page.set_content("<button onclick=\"this.textContent='xong'\">thử</button>")
    await page.click("button", timeout=10000)
    await context.add_cookies([{"name": "thu", "value": "1", "url": "https://example.invalid"}])
    cookies = await context.cookies("https://example.invalid")
    return await page.inner_text("button") == "xong" and [c["name"] for c in cookies] == ["thu"]


async def _hide_window(context: BrowserContext, page: Page) -> None:
    """Minimise the test window; best effort."""
    with contextlib.suppress(Exception):
        session = await context.new_cdp_session(page)
        window = await session.send("Browser.getWindowForTarget")
        await session.send(
            "Browser.setWindowBounds",
            {"windowId": window["windowId"], "bounds": {"windowState": "minimized"}},
        )
