"""The self-test of the packaged app, against a real server on this machine."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from fbcrawler.api import cli
from fbcrawler.core.adapters.windows_task import TaskState
from fbcrawler.core.adapters.worker_process import WorkerStartError
from fbcrawler.core.config.paths import Paths
from fbcrawler.desktop import selftest


@pytest.fixture
def web(tmp_path: Path) -> Path:
    folder = tmp_path / "web"
    folder.mkdir()
    (folder / "index.html").write_text("<html>app</html>", encoding="utf-8")
    return folder


def _lines(report: Path) -> list[str]:
    return report.read_text(encoding="utf-8").splitlines()


def test_passes_and_leaves_nothing_behind(tmp_path: Path, web: Path) -> None:
    paths = Paths.create(tmp_path / "data")
    report = tmp_path / "out" / "report.txt"
    threads = threading.active_count()
    assert selftest.run_selftest(report, paths, web, None) == 0
    lines = _lines(report)
    assert lines and all(line.startswith("Đạt: ") for line in lines)
    assert any("/api/setup" in line for line in lines)
    assert threading.active_count() == threads
    lock = cli.AppLock(paths)
    lock.acquire()  # raises if the self-test kept the lock
    lock.release()


def test_missing_page_is_an_error(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    report = tmp_path / "report.txt"
    assert selftest.run_selftest(report, Paths.create(tmp_path / "data"), empty, None) == 1
    errors = [line for line in _lines(report) if line.startswith("Lỗi: ")]
    assert len(errors) == 1 and "/" in errors[0]


def test_window_check_runs_with_the_address(tmp_path: Path, web: Path) -> None:
    seen: list[str] = []
    report = tmp_path / "report.txt"
    assert selftest.run_selftest(report, Paths.create(tmp_path / "d"), web, None, seen.append) == 0
    (url,) = seen
    assert url.startswith("http://127.0.0.1:") and "/open?token=" in url
    assert "token" not in report.read_text(encoding="utf-8")


def test_failing_window_is_an_error(tmp_path: Path, web: Path) -> None:
    def broken(url: str) -> None:
        raise TimeoutError

    report = tmp_path / "report.txt"
    assert selftest.run_selftest(report, Paths.create(tmp_path / "d"), web, None, broken) == 1
    assert any(line.startswith("Lỗi: ") and "TimeoutError" in line for line in _lines(report))


def test_missing_browser_is_an_error(tmp_path: Path, web: Path) -> None:
    report = tmp_path / "report.txt"
    missing = str(tmp_path / "no-browser")
    assert selftest.run_selftest(report, Paths.create(tmp_path / "d"), web, missing) == 1
    assert any(line.startswith("Lỗi: ") for line in _lines(report))


class _Starter:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls = 0

    def ensure(self) -> None:
        self.calls += 1
        if self.fail:
            raise WorkerStartError("x")

    async def close(self) -> None:
        return None


class _Task:
    def __init__(self, *, active: bool = True, woke: bool = True, gone: bool = True) -> None:
        self.active, self.woke, self.gone = active, woke, gone
        self.installed = False
        self.removed = 0

    def install(self) -> None:
        self.installed = True

    def remove(self) -> None:
        self.removed += 1
        self.installed = not self.gone

    def state(self) -> TaskState:
        if not self.installed:
            return TaskState.NOT_INSTALLED
        return TaskState.ACTIVE if self.active else TaskState.UNKNOWN

    def run_now(self) -> bool:
        return self.woke


@pytest.fixture
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fake starter never writes a heartbeat, so do not wait a minute for it."""
    monkeypatch.setattr(selftest, "WAIT_SECONDS", 0.1)
    monkeypatch.setattr(selftest, "WAKE_SECONDS", 0.1)


def _run(tmp_path: Path, web: Path, starter: _Starter, task: _Task | None = None) -> list[str]:
    report = tmp_path / "report.txt"
    selftest.run_selftest(report, Paths.create(tmp_path / "d"), web, None, None, starter, task)
    return _lines(report)


def test_worker_line_passes_with_the_real_worker(tmp_path: Path, web: Path) -> None:
    report = tmp_path / "report.txt"
    assert selftest.run_selftest(report, Paths.create(tmp_path / "d"), web, None) == 0
    assert "Đạt: Tiến trình ngầm chạy và tự thoát" in _lines(report)


def test_worker_line_fails_when_it_does_not_start(tmp_path: Path, web: Path, quick: None) -> None:
    lines = _run(tmp_path, web, _Starter(fail=True))
    assert "Lỗi: Tiến trình ngầm chạy và tự thoát (WorkerStartError)" in lines


def test_worker_line_fails_when_it_never_reports(tmp_path: Path, web: Path, quick: None) -> None:
    lines = _run(tmp_path, web, _Starter())
    assert any(line.startswith("Lỗi: Tiến trình ngầm") for line in lines)


def test_task_line_passes_and_cleans_up(tmp_path: Path, web: Path, quick: None) -> None:
    task = _Task()
    lines = _run(tmp_path, web, _Starter(), task)
    assert "Đạt: Tác vụ Windows cài, đọc và gỡ được" in lines
    assert task.removed == 1 and not task.installed


def test_task_line_fails_but_still_removes(tmp_path: Path, web: Path, quick: None) -> None:
    task = _Task(active=False)
    lines = _run(tmp_path, web, _Starter(), task)
    assert any(line.startswith("Lỗi: Tác vụ Windows") for line in lines)
    assert task.removed == 1


def test_task_line_fails_when_removal_leaves_it(tmp_path: Path, web: Path, quick: None) -> None:
    lines = _run(tmp_path, web, _Starter(), _Task(gone=False))
    assert any(line.startswith("Lỗi: Tác vụ Windows") for line in lines)


def test_unwoken_task_is_skipped_not_failed(
    tmp_path: Path, web: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(selftest, "WAKE_SECONDS", 0.1)
    report = tmp_path / "report.txt"
    code = selftest.run_selftest(
        report, Paths.create(tmp_path / "d"), web, None, None, None, _Task(woke=True)
    )
    lines = _lines(report)
    assert "Không kiểm được: Windows chưa gọi tác vụ trong 60 giây" in lines
    assert "Đạt: Tác vụ Windows cài, đọc và gỡ được" in lines
    assert code == 0


def test_refused_run_is_an_error_not_a_skip(tmp_path: Path, web: Path, quick: None) -> None:
    task = _Task(woke=False)
    lines = _run(tmp_path, web, _Starter(), task)
    assert any(line.startswith("Lỗi: Tác vụ Windows") for line in lines)
    assert not any(line.startswith("Không kiểm được: ") for line in lines)
    assert task.removed == 1
