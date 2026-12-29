"""Child processes of the app must not flash a console window on Windows."""

from __future__ import annotations

import sys

CREATE_NO_WINDOW = 0x08000000  # subprocess.CREATE_NO_WINDOW, which exists only on Windows


def no_window() -> int:
    """The `creationflags` for a child process: no console window on Windows, 0 elsewhere."""
    return CREATE_NO_WINDOW if sys.platform == "win32" else 0
