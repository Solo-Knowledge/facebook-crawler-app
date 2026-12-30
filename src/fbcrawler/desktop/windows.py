"""The Windows shell: a WebView2 window through pywebview, and Win32 message boxes.

Imported only on Windows. Messages use `MessageBoxW` because pywebview's own dialogs cannot run
inside its `closing` event.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import webbrowser
import winreg
from collections.abc import Callable, Iterator

import webview

from fbcrawler.desktop.shell import TITLE, own_window, usable_webview2

# mypy checks the rest of this module only for Windows (`mypy --platform win32`).
assert sys.platform == "win32"

log = logging.getLogger(__name__)

WIDTH, HEIGHT = 1280, 800
MIN_SIZE = (900, 600)

_MB_OK = 0x0
_MB_YESNO = 0x4
_MB_ICONQUESTION = 0x20
_MB_ICONINFORMATION = 0x40
_MB_DEFBUTTON2 = 0x100
_MB_SETFOREGROUND = 0x10000
_MB_TOPMOST = 0x40000
_IDYES = 6
_SW_RESTORE = 9
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_MAX_PATH = 32768

_WEBVIEW2_CLIENT = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
_WEBVIEW2_KEYS = (
    (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\{_WEBVIEW2_CLIENT}"),
    (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\{_WEBVIEW2_CLIENT}"),
    (winreg.HKEY_CURRENT_USER, rf"Software\{_WEBVIEW2_CLIENT}"),
)


def _user32() -> ctypes.WinDLL:
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.MessageBoxW.argtypes = (
        wintypes.HWND,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.UINT,
    )
    user32.MessageBoxW.restype = ctypes.c_int
    user32.FindWindowExW.argtypes = (
        wintypes.HWND,
        wintypes.HWND,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
    )
    user32.FindWindowExW.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.IsIconic.argtypes = (wintypes.HWND,)
    user32.IsIconic.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    user32.ShowWindow.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
    user32.SetForegroundWindow.restype = wintypes.BOOL
    return user32


def _kernel32() -> ctypes.WinDLL:
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = (
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    )
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


def _registry_value(root: int, path: str) -> str | None:
    try:
        with winreg.OpenKey(root, path) as key:
            value, _ = winreg.QueryValueEx(key, "pv")
    except OSError:
        return None
    return str(value)


class WindowsShell:
    def __init__(self, program: str = sys.executable) -> None:
        self._user32 = _user32()
        self._kernel32 = _kernel32()
        self._program = program

    def message(self, text: str) -> None:
        flags = _MB_OK | _MB_ICONINFORMATION | _MB_SETFOREGROUND | _MB_TOPMOST
        self._user32.MessageBoxW(None, text, TITLE, flags)

    def confirm(self, text: str) -> bool:
        # "No" is the default button: Enter must not stop a crawl by accident.
        flags = _MB_YESNO | _MB_ICONQUESTION | _MB_DEFBUTTON2 | _MB_SETFOREGROUND | _MB_TOPMOST
        return bool(self._user32.MessageBoxW(None, text, TITLE, flags) == _IDYES)

    def _titled(self) -> Iterator[tuple[int, str | None]]:
        """Every top-level window with the app's title, and the program that owns it."""
        window = self._user32.FindWindowExW(None, None, None, TITLE)
        while window:
            yield window, self._owner(window)
            window = self._user32.FindWindowExW(None, window, None, TITLE)

    def _owner(self, window: int) -> str | None:
        from ctypes import wintypes

        pid = wintypes.DWORD()
        self._user32.GetWindowThreadProcessId(window, ctypes.byref(pid))
        process = self._kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not process:
            return None
        try:
            size = wintypes.DWORD(_MAX_PATH)
            path = ctypes.create_unicode_buffer(_MAX_PATH)
            found = self._kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size))
            return path.value if found else None
        finally:
            self._kernel32.CloseHandle(process)

    def find_running(self) -> int | None:
        """The window of a running app; a folder of the same name open in Explorer is not one."""
        return own_window(self._titled(), self._program)

    def focus_running(self) -> bool:
        window = self.find_running()
        if window is None:
            return False
        # Only a minimised window is restored; SW_RESTORE would also shrink a maximised one.
        if self._user32.IsIconic(window):
            self._user32.ShowWindow(window, _SW_RESTORE)
        self._user32.SetForegroundWindow(window)
        return True

    def has_window_support(self) -> bool:
        return usable_webview2(_registry_value(root, path) for root, path in _WEBVIEW2_KEYS)

    def show(self, url: str, may_close: Callable[[], bool]) -> None:
        # Links that open a new window (target="_blank", window.open) go to the default browser.
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
        # pywebview blocks text selection by default; users need to copy text.
        window = webview.create_window(
            TITLE, url, width=WIDTH, height=HEIGHT, min_size=MIN_SIZE, text_select=True
        )

        def closing() -> bool:
            # pywebview logs a failing handler to a console this app does not have.
            try:
                return may_close()
            except Exception as failure:  # noqa: BLE001
                log.error("Close check failed: %s", type(failure).__name__)
                return True

        window.events.closing += closing
        # Forced: pywebview 6 may otherwise fall back to the old MSHTML engine.
        webview.start(gui="edgechromium", private_mode=True)

    def open_browser(self, url: str) -> None:
        webbrowser.open(url)


def check_window(url: str, timeout: float = 60) -> None:
    """Open the app window at `url`, wait for the page to load, close it.

    Raises TimeoutError when the page does not load within `timeout` seconds.
    """
    loaded = threading.Event()
    window = webview.create_window(TITLE, url, width=WIDTH, height=HEIGHT, min_size=MIN_SIZE)
    window.events.loaded += loaded.set

    def watch() -> None:
        loaded.wait(timeout)
        window.destroy()

    webview.start(watch, gui="edgechromium", private_mode=True)
    if not loaded.is_set():
        raise TimeoutError
