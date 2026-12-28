"""The per-profile lock is exclusive across processes and dies with its owner."""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest

from fbcrawler.core.adapters.browser.profile_lock import ProfileLock, SessionBusyError
from fbcrawler.core.config.paths import Paths

HOLDER = """
import sys, time
from pathlib import Path
from uuid import UUID
from fbcrawler.core.adapters.browser.profile_lock import ProfileLock
from fbcrawler.core.config.paths import Paths

lock = ProfileLock(Paths.create(Path(sys.argv[1])), UUID(sys.argv[2]))
lock.acquire()
print("locked", flush=True)
time.sleep(60)
"""

PROFILE_ID = uuid4()


@pytest.fixture
def holder(tmp_path: Path) -> Iterator[subprocess.Popen[str]]:
    child = subprocess.Popen(
        [sys.executable, "-c", HOLDER, str(tmp_path), str(PROFILE_ID)],
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "locked"
        yield child
    finally:
        child.kill()
        child.communicate()


def test_second_process_cannot_take_the_lock(
    tmp_path: Path, holder: subprocess.Popen[str]
) -> None:
    started = time.monotonic()
    with pytest.raises(SessionBusyError):
        ProfileLock(Paths.create(tmp_path), PROFILE_ID).acquire()
    assert time.monotonic() - started < 3


def test_lock_is_free_after_holder_is_killed(
    tmp_path: Path, holder: subprocess.Popen[str]
) -> None:
    holder.kill()
    holder.wait()
    lock = ProfileLock(Paths.create(tmp_path), PROFILE_ID)
    # In a Windows venv python.exe is a launcher: the process that holds the lock is its
    # child and ends a moment later.
    deadline = time.monotonic() + 5
    while True:
        try:
            lock.acquire()
            break
        except SessionBusyError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.1)
    lock.release()


def test_exclusive_within_one_process_and_release_is_idempotent(tmp_path: Path) -> None:
    paths = Paths.create(tmp_path)
    first, second = ProfileLock(paths, PROFILE_ID), ProfileLock(paths, PROFILE_ID)
    first.acquire()
    with pytest.raises(SessionBusyError):
        first.acquire()
    with pytest.raises(SessionBusyError):
        second.acquire()
    other = ProfileLock(paths, uuid4())
    other.acquire()
    first.release()
    first.release()
    second.acquire()
    second.release()
    other.release()
    assert (tmp_path / "locks" / f"profile_{PROFILE_ID}.lock").exists()
