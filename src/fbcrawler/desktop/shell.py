"""What the desktop app needs from the operating system: a window and message boxes."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import PureWindowsPath
from typing import Protocol

TITLE = "Facebook Crawler"


class Shell(Protocol):
    def message(self, text: str) -> None:
        """Show a message and wait until the person closes it."""

    def confirm(self, text: str) -> bool:
        """Ask a yes/no question; True for yes."""

    def focus_running(self) -> bool:
        """Bring the window of the app that already runs to the front; False if none."""

    def has_window_support(self) -> bool:
        """Whether the app window can be shown on this machine."""

    def show(self, url: str, may_close: Callable[[], bool]) -> None:
        """Show the window at `url` and block until it is closed.

        Every attempt to close calls `may_close`; False keeps the window open.
        """

    def open_browser(self, url: str) -> None:
        """Open `url` in the default browser."""


def usable_webview2(versions: Iterable[object]) -> bool:
    """Whether any `pv` value read from the registry names an installed WebView2 Runtime.

    Missing values are None; an empty value or `0.0.0.0` is left behind by an uninstall.
    """
    for version in versions:
        text = "" if version is None else str(version).strip()
        if text and text != "0.0.0.0":
            return True
    return False


def own_window(windows: Iterable[tuple[int, str | None]], program: str) -> int | None:
    """The first window that a copy of `program` owns, or None.

    `windows` pairs each window with the program file of its process, None when unknown. Only
    the file name counts: the app may run from another folder on the same data.
    """
    name = PureWindowsPath(program).name.casefold()
    for window, owner in windows:
        if owner is not None and PureWindowsPath(owner).name.casefold() == name:
            return window
    return None
