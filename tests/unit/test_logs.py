"""Daily log files: rollover, redaction, pruning and the space the app uses."""

from __future__ import annotations

import logging
import logging.handlers
import os
import re
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fbcrawler.core.adapters import disk
from fbcrawler.core.adapters.disk import used_bytes
from fbcrawler.core.config.logs import WORKER_LOG, prune_logs, start_logging, stop_logging
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.config.redaction import RedactionFilter
from fbcrawler.core.config.settings import AppSettings, SettingsError, SettingsStore

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)


def aged(path: Path, days: float) -> None:
    path.write_text("x", encoding="utf-8")
    stamp = (NOW - timedelta(days=days)).timestamp()
    os.utime(path, (stamp, stamp))


def test_the_log_rolls_over_at_midnight_and_keeps_the_redaction(tmp_path: Path) -> None:
    handler = start_logging(tmp_path / "logs", 30)
    try:
        assert isinstance(handler, logging.handlers.TimedRotatingFileHandler)
        assert handler.when == "MIDNIGHT" and handler.backupCount == 30
        assert any(isinstance(f, RedactionFilter) for f in handler.filters)
        logger = logging.getLogger("fbcrawler.test_logs")
        logger.info("before")
        handler.rolloverAt = int(time.time()) - 1  # the next record finds midnight has passed
        logger.info("after /open?token=SecretTokenValue123456")
    finally:
        stop_logging(handler)
    names = sorted(p.name for p in (tmp_path / "logs").iterdir())
    assert names[0] == "app.log"
    assert len(names) == 2 and re.fullmatch(r"app\.log\.\d{4}-\d{2}-\d{2}", names[1])
    assert "SecretTokenValue123456" not in (tmp_path / "logs" / "app.log").read_text("utf-8")


def test_prune_removes_only_old_rotated_logs(tmp_path: Path) -> None:
    aged(tmp_path / "app.log.2026-01-01", 200)
    aged(tmp_path / "app.log.2026-12-27", 2)
    aged(tmp_path / "app.log.1", 200)  # the numbered files of the trial build
    aged(tmp_path / "app.log.5", 2)
    aged(tmp_path / "app.log", 500)
    aged(tmp_path / "notes.txt", 500)
    aged(tmp_path / "app.log.bak", 500)
    assert prune_logs(tmp_path, 90, NOW) == 2
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "app.log",
        "app.log.2026-12-27",
        "app.log.5",
        "app.log.bak",
        "notes.txt",
    ]


def test_prune_of_a_missing_folder_is_zero(tmp_path: Path) -> None:
    assert prune_logs(tmp_path / "none", 5, NOW) == 0


def test_starting_prunes_old_files(tmp_path: Path) -> None:
    folder = tmp_path / "logs"
    folder.mkdir()
    old = folder / "app.log.2020-01-01"
    old.write_text("x", encoding="utf-8")
    os.utime(old, (1_000_000, 1_000_000))
    stop_logging(start_logging(folder, 10))
    assert not old.exists()


def test_used_bytes_counts_files_and_ignores_links(tmp_path: Path) -> None:
    (tmp_path / "a").write_bytes(b"1234")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b").write_bytes(b"123456")
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (outside / "big").write_bytes(b"x" * 1000)
    try:
        (tmp_path / "link").symlink_to(outside, target_is_directory=True)
        (tmp_path / "flink").symlink_to(outside / "big")
    except OSError:
        pytest.skip("no symlinks here")
    assert used_bytes(tmp_path) == 10


def test_used_bytes_survives_a_file_that_vanishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a").write_bytes(b"1234")
    (tmp_path / "gone").write_bytes(b"1")
    real = os.DirEntry.stat

    class Entry:
        def __init__(self, entry: os.DirEntry[str]) -> None:
            self._e = entry
            self.name = entry.name
            self.path = entry.path

        def is_symlink(self) -> bool:
            return self._e.is_symlink()

        def is_dir(self, *, follow_symlinks: bool = True) -> bool:
            return self._e.is_dir(follow_symlinks=follow_symlinks)

        def stat(self, *, follow_symlinks: bool = True) -> os.stat_result:
            if self.name == "gone":
                raise FileNotFoundError
            return real(self._e, follow_symlinks=follow_symlinks)

    real_scandir = os.scandir

    class Scan:
        def __init__(self, path: Path) -> None:
            self._s = real_scandir(path)

        def __enter__(self) -> list[Entry]:
            return [Entry(e) for e in self._s]

        def __exit__(self, *args: object) -> None:
            self._s.close()

    monkeypatch.setattr(disk.os, "scandir", Scan)
    assert used_bytes(tmp_path) == 4


def test_used_bytes_of_a_missing_folder_is_zero(tmp_path: Path) -> None:
    assert used_bytes(tmp_path / "none") == 0


def test_old_settings_files_load_with_90_days(tmp_path: Path) -> None:
    store = SettingsStore(Paths.create(tmp_path))
    (tmp_path / "settings.json").write_text('{"headed_crawl": true}', encoding="utf-8")
    assert store.load().log_days == 90


def test_log_days_round_trips_and_is_limited(tmp_path: Path) -> None:
    store = SettingsStore(Paths.create(tmp_path))
    store.save(AppSettings(database_url="sqlite:///x.db", log_days=7))
    assert store.load().log_days == 7
    for bad in ("0", "3651", '"7"', "true"):
        (tmp_path / "settings.json").write_text(f'{{"log_days": {bad}}}', encoding="utf-8")
        with pytest.raises(SettingsError):
            store.load()
    with pytest.raises(ValueError, match="log_days"):
        AppSettings(database_url="x", log_days=0)


def test_worker_logs_are_pruned_and_use_their_own_file(tmp_path: Path) -> None:
    aged(tmp_path / "worker.log.2026-01-01", 100)
    aged(tmp_path / "worker.log.2026-12-28", 1)
    aged(tmp_path / "other.log.2026-01-01", 100)
    assert prune_logs(tmp_path, 30, NOW) == 1
    assert not (tmp_path / "worker.log.2026-01-01").exists()
    assert (tmp_path / "worker.log.2026-12-28").exists()
    assert (tmp_path / "other.log.2026-01-01").exists()
    handler = start_logging(tmp_path / "logs", 30, WORKER_LOG)
    try:
        assert isinstance(handler, logging.handlers.TimedRotatingFileHandler)
        assert Path(handler.baseFilename).name == "worker.log"
    finally:
        stop_logging(handler)
