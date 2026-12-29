"""The self-test of the packaged app, against a real server on this machine."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from fbcrawler.api import cli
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
