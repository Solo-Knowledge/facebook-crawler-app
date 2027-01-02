"""Ending browser processes that belong to one profile."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
from uuid import UUID

import psutil

from fbcrawler.core.adapters.browser.profile_lock import ProfileLock, SessionBusyError
from fbcrawler.core.config.paths import Paths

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


def owns_profile(process: psutil.Process, profile_dir: Path) -> bool:
    """Whether the process was started with this `--user-data-dir`."""
    return _owns(process, profile_dir)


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


def _session_of(process: psutil.Process, profiles: Path) -> UUID | None:
    """The session folder (a UUID directly under `profiles`) the process works in."""
    with contextlib.suppress(psutil.Error, ValueError):
        for arg in process.cmdline():
            if not arg.startswith(_FLAG):
                continue
            folder = Path(os.path.abspath(arg[len(_FLAG) :]))
            base = Path(os.path.abspath(profiles))
            if os.path.normcase(str(folder)).startswith(os.path.normcase(str(base) + os.sep)):
                relative = folder.parts[len(base.parts)]
                return UUID(relative)
    return None


def kill_orphans(paths: Paths) -> int:
    """Kill browsers left on session folders by a worker that died; returns how many.

    One pass over the processes finds the session folders in use. A folder is only
    cleared if its `ProfileLock` can be taken (nobody alive owns it), and the lock is
    held while its browsers are killed.
    """
    found: dict[UUID, list[psutil.Process]] = {}
    for process in psutil.process_iter():
        if process.pid == os.getpid():
            continue
        session = _session_of(process, paths.profiles)
        if session is not None:
            found.setdefault(session, []).append(process)
    killed = 0
    for session in found:
        lock = ProfileLock(paths, session)
        try:
            lock.acquire()
        except SessionBusyError:
            continue
        try:
            killed += kill_browsers(paths.profiles / str(session))
        finally:
            lock.release()
    return killed
