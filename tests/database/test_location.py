"""Choosing another folder for the SQLite file, and the move at the next start."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from fbcrawler.core.adapters.database import location
from fbcrawler.core.adapters.database.engine import (
    DatabaseOpenError,
    SessionFactory,
    open_database,
)
from fbcrawler.core.adapters.database.location import (
    DatabaseExistsError,
    LocationError,
    database_file,
    open_configured,
    plan_move,
)
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.config.settings import SettingsStore


@pytest.fixture
def store(tmp_path: Path) -> SettingsStore:
    base = tmp_path / "app"
    base.mkdir()
    return SettingsStore(Paths.create(base))


def mark(file: Path) -> None:
    with sqlite3.connect(file) as raw:
        raw.execute("CREATE TABLE dau_hieu (x)")
    raw.close()


def marked(file: Path) -> bool:
    raw = sqlite3.connect(file)
    try:
        return bool(raw.execute("SELECT 1 FROM sqlite_master WHERE name='dau_hieu'").fetchone())
    finally:
        raw.close()


def close(database: SessionFactory) -> None:
    database.kw["bind"].dispose()


def start(store: SettingsStore) -> str | None:
    database, problem = open_configured(store)
    close(database)
    return problem


def plan(store: SettingsStore, folder: Path, use_existing: bool = False) -> Path:
    settings = store.load()
    target = plan_move(Paths.create(store._paths.base), settings, str(folder), use_existing)
    store.save(replace(settings, next_database=str(target), next_database_exists=use_existing))
    return target


def test_the_next_start_copies_the_data_and_keeps_the_old_file(
    store: SettingsStore, tmp_path: Path
) -> None:
    assert start(store) is None
    old = database_file(store.load().database_url)
    assert old is not None
    mark(old)
    target = plan(store, tmp_path / "Dữ liệu 100% mới" / "con")
    assert not target.exists()  # nothing moves while the app may still write
    assert start(store) is None
    settings = store.load()
    assert database_file(settings.database_url) == target
    assert settings.next_database is None
    assert marked(target) and marked(old)
    assert [p.name for p in target.parent.iterdir()] == ["fbcrawler.db"]
    assert start(store) is None  # and the start after that


def test_a_file_already_there_is_used_only_when_asked(
    store: SettingsStore, tmp_path: Path
) -> None:
    start(store)
    there = tmp_path / "co-san"
    there.mkdir()
    close(open_database(f"sqlite:///{there / 'fbcrawler.db'}"))
    mark(there / "fbcrawler.db")
    with pytest.raises(DatabaseExistsError):
        plan(store, there)
    target = plan(store, there, use_existing=True)
    assert start(store) is None
    assert database_file(store.load().database_url) == target
    assert marked(target)


def test_a_failed_move_goes_on_with_the_old_file_and_says_so(
    store: SettingsStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    start(store)
    before = store.load().database_url
    target = plan(store, tmp_path / "moi")

    def full(source: Path, copy: Path) -> None:
        copy.write_bytes(b"half")
        raise sqlite3.OperationalError("disk is full")

    monkeypatch.setattr(location, "copy_database", full)
    problem = start(store)
    assert problem is not None and "App vẫn dùng file cũ" in problem
    assert store.load().database_url == before and store.load().next_database is None
    assert list(target.parent.iterdir()) == []


def test_folders_that_cannot_hold_the_data_are_refused(
    store: SettingsStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    start(store)
    paths = store._paths
    source = Path(__file__).resolve().parents[2]
    blocked = tmp_path / "file"
    blocked.write_text("")
    for folder in ("con", str(paths.base), str(source / "x"), str(paths.staging), str(blocked)):
        with pytest.raises(LocationError):
            plan_move(paths, store.load(), folder, False)
    monkeypatch.setattr(location, "is_network_path", lambda path: True)
    with pytest.raises(LocationError, match="ổ mạng"):
        plan_move(paths, store.load(), str(tmp_path / "mang"), False)


def test_an_existing_file_must_be_data_of_the_app(store: SettingsStore, tmp_path: Path) -> None:
    start(store)
    for content in (b"", b"not a database at all, just text" * 40):
        (tmp_path / "fbcrawler.db").write_bytes(content)
        with pytest.raises(LocationError):
            plan(store, tmp_path, use_existing=True)


def test_a_missing_disk_is_a_clear_error(tmp_path: Path) -> None:
    with pytest.raises(DatabaseOpenError, match="Hãy kiểm tra ổ đĩa"):
        open_database(f"sqlite:///{tmp_path / 'mat' / 'fbcrawler.db'}")
    assert not (tmp_path / "mat").exists()
