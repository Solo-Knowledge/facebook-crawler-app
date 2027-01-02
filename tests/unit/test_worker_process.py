"""The worker lock, its command, the leave request and how the process is started."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from fbcrawler.core.adapters import worker_process as wp
from fbcrawler.core.adapters.worker_process import (
    ProcessStarter,
    WorkerLock,
    worker_command,
    worker_running,
)
from fbcrawler.core.config.paths import Paths

HOLDER = """
import sys, time
from pathlib import Path
from fbcrawler.core.adapters.worker_process import WorkerLock
from fbcrawler.core.config.paths import Paths

lock = WorkerLock(Paths.create(Path(sys.argv[1])))
assert lock.acquire()
print("locked", flush=True)
time.sleep(60)
"""


@pytest.fixture
def holder(tmp_path: Path) -> Iterator[subprocess.Popen[str]]:
    child = subprocess.Popen(
        [sys.executable, "-c", HOLDER, str(tmp_path)],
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


def test_second_lock_fails_and_a_killed_holder_frees_it(
    tmp_path: Path, holder: subprocess.Popen[str]
) -> None:
    paths = Paths.create(tmp_path)
    lock = WorkerLock(paths)
    assert not lock.acquire()
    assert worker_running(paths)
    holder.kill()
    holder.wait()
    assert lock.acquire(wait=5)
    lock.release()
    assert not worker_running(paths)
    lock.release()


def test_acquire_waits_for_an_instant_probe(tmp_path: Path) -> None:
    paths = Paths.create(tmp_path)
    probe = WorkerLock(paths)
    assert probe.acquire()
    threading.Timer(0.5, probe.release).start()
    started = time.monotonic()
    lock = WorkerLock(paths)
    assert lock.acquire(wait=5)
    assert 0.3 < time.monotonic() - started < 3
    lock.release()


def test_command_from_source_and_packaged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    paths = Paths.create(tmp_path)
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    source = [sys.executable, "-m", "fbcrawler.worker", "--data", str(tmp_path)]
    assert worker_command(paths) == source
    assert worker_command(paths, by_task=True) == [*source, "--scheduled"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert worker_command(paths) == [sys.executable, "--worker", "--data", str(tmp_path)]
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    fake = tmp_path / "Scripts" / "python.exe"
    fake.parent.mkdir()
    fake.touch()
    (fake.parent / "pythonw.exe").touch()
    monkeypatch.setattr(sys, "executable", str(fake))
    assert worker_command(paths)[0] == str(fake.parent / "pythonw.exe")


def test_started_process_outlives_its_starter(tmp_path: Path) -> None:
    marker = tmp_path / "done.txt"
    child = tmp_path / "child.py"
    child.write_text(
        f"import time, pathlib\ntime.sleep(1.5)\npathlib.Path({str(marker)!r}).write_text('x')\n",
        encoding="utf-8",
    )
    script = (
        "import sys\n"
        "from pathlib import Path\n"
        "from fbcrawler.core.adapters import worker_process as wp\n"
        "from fbcrawler.core.config.paths import Paths\n"
        f"wp.worker_command = lambda paths, by_task=False: [sys.executable, {str(child)!r}]\n"
        f"wp.ProcessStarter(Paths.create(Path({str(tmp_path)!r}))).ensure()\n"
    )
    subprocess.run([sys.executable, "-c", script], check=True, timeout=30)
    assert not marker.exists()
    deadline = time.monotonic() + 15
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    assert marker.exists()


def test_breakaway_refused_starts_without_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []

    def popen(command: list[str], **kwargs: Any) -> None:
        calls.append(kwargs)
        if len(calls) == 1:
            raise PermissionError

    monkeypatch.setattr(wp.subprocess, "Popen", popen)
    monkeypatch.setattr(sys, "platform", "win32")
    ProcessStarter(Paths.create(tmp_path)).ensure()
    assert len(calls) == 2
    assert calls[0]["creationflags"] & 0x01000000
    assert calls[1]["creationflags"] == 0x08 | 0x200
    assert calls[1]["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
    assert calls[1]["stdin"] == subprocess.DEVNULL and calls[1]["cwd"] == tmp_path


def test_old_leave_file_is_ignored(tmp_path: Path) -> None:
    paths = Paths.create(tmp_path)
    assert not wp.must_leave(paths, time.time())
    wp.ask_to_leave(paths)
    assert wp.must_leave(paths, time.time())
    old = time.time() - 200
    os.utime(tmp_path / wp.LEAVE_FILE, (old, old))
    assert not wp.must_leave(paths, time.time())
    wp.clear_leave(paths)
    assert not (tmp_path / wp.LEAVE_FILE).exists()


def test_failure_note_is_one_short_line(tmp_path: Path) -> None:
    paths = Paths.create(tmp_path)
    assert wp.read_failure(paths) is None
    wp.note_failure(paths, "Lỗi\n" + "x" * 900)
    note = wp.read_failure(paths)
    assert note is not None and "\n" not in note and len(note) <= 500
    wp.clear_failure(paths)
    assert wp.read_failure(paths) is None
