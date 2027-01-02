"""What the browser of one profile folder costs: memory at its peak and processor time.

Only numbers are kept; the command line of a process is read to find the browser and is
never stored or logged.
"""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

import psutil

from fbcrawler.core.adapters.browser.process import owns_profile

_MB = 1024 * 1024


class BrowserUsage:
    def __init__(self, profile_dir: Path) -> None:
        self._profile_dir = profile_dir
        self._root: psutil.Process | None = None
        self.peak_mb = 0
        self.cpu_seconds = 0

    def _find(self) -> psutil.Process | None:
        """The browser process of the folder: the one whose parent is not one of its own."""
        owned: dict[int, psutil.Process] = {}
        for process in psutil.process_iter():
            if process.pid != os.getpid() and owns_profile(process, self._profile_dir):
                owned[process.pid] = process
        for process in owned.values():
            with contextlib.suppress(psutil.Error):
                if process.ppid() not in owned:
                    return process
        return None

    def sample(self) -> None:
        """Add one measurement. A browser that is gone, or not yet there, changes nothing."""
        with contextlib.suppress(psutil.Error, OSError):
            if self._root is None:
                self._root = self._find()
            root = self._root
            if root is None:
                return
            memory = 0
            cpu = 0.0
            for process in (root, *root.children(recursive=True)):
                with contextlib.suppress(psutil.Error):
                    memory += process.memory_info().rss
                    times = process.cpu_times()
                    cpu += times.user + times.system
            # A process that ended takes its processor time with it, so only the highest counts.
            self.peak_mb = max(self.peak_mb, memory // _MB)
            self.cpu_seconds = max(self.cpu_seconds, int(cpu))
