"""The background worker as a process: its lock, how it is started and asked to leave."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Any, Protocol

import portalocker

from fbcrawler.core.config.paths import Paths

LEAVE_FILE = "worker.leave"
LEAVE_SECONDS = 120
FAILURE_FILE = "worker-failure.txt"
_FAILURE_LIMIT = 500
_LOCK_FILE = "worker.lock"

# Windows creation flags, spelled out so the module loads on every platform.
_DETACHED_PROCESS = 0x00000008
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_CREATE_BREAKAWAY_FROM_JOB = 0x01000000


class WorkerLock:
    """Exclusive right to be the worker of a data folder; the OS frees it if we die."""

    def __init__(self, paths: Paths) -> None:
        self._path = paths.base / _LOCK_FILE
        self._file: IO[str] | None = None

    def acquire(self, wait: float = 0) -> bool:
        """Take the lock, retrying every 0.1 s until `wait` seconds are over."""
        if self._file is not None:
            return False
        self._path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + wait
        while True:
            file = self._path.open("a", encoding="utf-8")
            try:
                portalocker.lock(
                    file, portalocker.LockFlags.EXCLUSIVE | portalocker.LockFlags.NON_BLOCKING
                )
            except portalocker.AlreadyLocked:
                file.close()
                if time.monotonic() >= deadline:
                    return False
                time.sleep(0.1)
            except BaseException:
                file.close()
                raise
            else:
                self._file = file
                return True

    def release(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None


def worker_running(paths: Paths) -> bool:
    """Whether a worker holds the lock; takes it for an instant to find out."""
    probe = WorkerLock(paths)
    if probe.acquire():
        probe.release()
        return False
    return True


def worker_command(paths: Paths, *, by_task: bool = False) -> list[str]:
    if getattr(sys, "frozen", False):
        command = [sys.executable, "--worker", "--data", str(paths.base)]
    else:
        python = sys.executable
        if sys.platform == "win32":
            windowless = Path(python).with_name("pythonw.exe")
            if windowless.is_file():
                python = str(windowless)
        command = [python, "-m", "fbcrawler.worker", "--data", str(paths.base)]
    if by_task:
        command.append("--scheduled")
    return command


def ask_to_leave(paths: Paths) -> None:
    paths.base.mkdir(parents=True, exist_ok=True)
    (paths.base / LEAVE_FILE).touch()
    os.utime(paths.base / LEAVE_FILE)


def clear_leave(paths: Paths) -> None:
    (paths.base / LEAVE_FILE).unlink(missing_ok=True)


class WorkerBusyError(Exception):
    """The worker did not leave in time; the message is Vietnamese."""


@contextmanager
def without_worker(paths: Paths, wait: float = 30) -> Iterator[None]:
    """Run a block while no worker runs: ask it to leave, hold its lock, then let it start again.

    Raises WorkerBusyError (and withdraws the request) when the worker stays.
    """
    ask_to_leave(paths)
    lock = WorkerLock(paths)
    try:
        if not lock.acquire(wait):
            raise WorkerBusyError(
                "Chạy ngầm chưa dừng được nên app chưa nâng cấp dữ liệu. "
                "Hãy đợi một phút rồi mở lại app."
            )
        try:
            yield
        finally:
            lock.release()
    finally:
        clear_leave(paths)


def must_leave(paths: Paths, now: float) -> bool:
    """Whether a request to leave was made in the last `LEAVE_SECONDS`."""
    try:
        stamp = (paths.base / LEAVE_FILE).stat().st_mtime
    except OSError:
        return False
    return now - stamp <= LEAVE_SECONDS


def note_failure(paths: Paths, message: str) -> None:
    paths.base.mkdir(parents=True, exist_ok=True)
    line = " ".join(message.split())[:_FAILURE_LIMIT]
    (paths.base / FAILURE_FILE).write_text(line, encoding="utf-8")


def clear_failure(paths: Paths) -> None:
    (paths.base / FAILURE_FILE).unlink(missing_ok=True)


def read_failure(paths: Paths) -> str | None:
    try:
        text = (paths.base / FAILURE_FILE).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    return text.strip()[:_FAILURE_LIMIT] or None


class WorkerStartError(Exception):
    """The worker could not be started; the message is Vietnamese and holds no detail."""


class WorkerStarter(Protocol):
    def ensure(self) -> None:
        """Start a worker unless one runs; raises WorkerStartError."""

    async def close(self) -> None: ...


class ProcessStarter:
    """Starts the real worker process; `close` leaves it running."""

    def __init__(self, paths: Paths) -> None:
        self._paths = paths

    def ensure(self) -> None:
        if worker_running(self._paths):
            return
        options: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "cwd": self._paths.base,
            # PyInstaller needs this for a copy of itself that outlives its starter.
            "env": {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
        }
        command = worker_command(self._paths)
        try:
            if sys.platform == "win32":
                flags = _DETACHED_PROCESS | _CREATE_NEW_PROCESS_GROUP
                try:
                    subprocess.Popen(
                        command, creationflags=flags | _CREATE_BREAKAWAY_FROM_JOB, **options
                    )
                except PermissionError:
                    # The job of the starter forbids breaking away.
                    subprocess.Popen(command, creationflags=flags, **options)
            else:
                subprocess.Popen(command, start_new_session=True, **options)
        except OSError as error:
            raise WorkerStartError(
                f"Không khởi động được tiến trình chạy ngầm ({type(error).__name__})"
            ) from None

    async def close(self) -> None:
        return None
