"""Ending browser processes that belong to one profile."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

import psutil

_FLAG = "--user-data-dir="


def _same(a: str, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _owns(process: psutil.Process, profile_dir: Path) -> bool:
    with contextlib.suppress(psutil.Error):
        return any(
            arg.startswith(_FLAG) and _same(arg[len(_FLAG) :], profile_dir)
            for arg in process.cmdline()
        )
    return False


def kill_browsers(profile_dir: Path) -> int:
    """Kill every process started with this `--user-data-dir`, and its children.

    Returns how many processes were killed.
    """
    victims: dict[int, psutil.Process] = {}
    for process in psutil.process_iter():
        if process.pid != os.getpid() and _owns(process, profile_dir):
            victims[process.pid] = process
            with contextlib.suppress(psutil.Error):
                for child in process.children(recursive=True):
                    victims[child.pid] = child
    for process in victims.values():
        with contextlib.suppress(psutil.Error):
            process.kill()
    psutil.wait_procs(list(victims.values()), timeout=5)
    return len(victims)
