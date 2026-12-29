"""Session files on disk: names, the description file, adoption and sweeping."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import pytest

from fbcrawler.core.adapters.browser.profile_lock import ProfileLock, SessionBusyError
from fbcrawler.core.adapters.session_store import SessionStore
from fbcrawler.core.config.paths import Paths


@pytest.fixture
def paths(tmp_path: Path) -> Paths:
    return Paths.create(tmp_path)


def make_dir(paths: Paths) -> Path:
    folder = paths.staging / uuid4().hex
    folder.mkdir(parents=True)
    (folder / "Default").write_text("x", encoding="utf-8")
    return folder


def test_names_are_numbered_and_not_reused_while_taken(paths: Paths) -> None:
    store = SessionStore(paths)
    first = store.adopt("1", make_dir(paths))
    second = store.adopt("2", make_dir(paths))
    assert (first.name, second.name) == ("session-01", "session-02")
    store.delete(first.id)
    third = store.adopt("3", make_dir(paths))
    assert third.name == "session-01"
    fourth = store.adopt("4", make_dir(paths))
    assert fourth.name == "session-03"


def test_description_file_has_exactly_four_keys(paths: Paths) -> None:
    session = SessionStore(paths).adopt("100000000000001", make_dir(paths))
    data = json.loads((paths.profiles / str(session.id) / "session.json").read_text("utf-8"))
    assert set(data) == {"id", "name", "account_id", "browser_dir"}
    assert data["account_id"] == "100000000000001"
    assert (paths.profiles / str(session.id) / session.browser_dir / "Default").is_file()


def test_sessions_are_listed_and_fetched_by_a_new_store(paths: Paths) -> None:
    session = SessionStore(paths).adopt("1", make_dir(paths))
    again = SessionStore(paths)
    assert again.list() == [session]
    assert again.get(session.id) == session
    assert again.get(uuid4()) is None


def test_same_account_updates_the_session_and_sweeps_the_old_folder(paths: Paths) -> None:
    store = SessionStore(paths)
    first = store.adopt("1", make_dir(paths))
    old = paths.profiles / str(first.id) / first.browser_dir
    again = store.adopt("1", make_dir(paths))
    assert (again.id, again.name) == (first.id, first.name)
    assert again.browser_dir != first.browser_dir
    assert len(store.list()) == 1
    store.sweep()
    assert not old.exists()
    assert (paths.profiles / str(again.id) / again.browser_dir / "Default").is_file()


def test_adopting_the_own_folder_changes_nothing(paths: Paths) -> None:
    store = SessionStore(paths)
    first = store.adopt("1", make_dir(paths))
    own = paths.profiles / str(first.id) / first.browser_dir
    assert store.adopt("1", own) == first
    assert (own / "Default").is_file()


def test_sweep_skips_a_locked_folder(paths: Paths) -> None:
    store = SessionStore(paths)
    session = store.adopt("1", make_dir(paths))
    stray = paths.profiles / str(session.id) / "old"
    stray.mkdir()
    lock = ProfileLock(paths, session.id)
    lock.acquire()
    try:
        store.sweep()
        assert stray.exists()
    finally:
        lock.release()
    store.sweep()
    assert not stray.exists()
    assert (paths.profiles / str(session.id) / session.browser_dir).exists()


def test_sweep_removes_leftover_staging_and_orphan_folders(paths: Paths) -> None:
    store = SessionStore(paths)
    leftover = make_dir(paths)
    orphan = paths.profiles / str(uuid4())
    orphan.mkdir(parents=True)
    store.sweep()
    assert not leftover.exists()
    assert not orphan.exists()


def test_delete_refuses_a_busy_session_and_keeps_the_folder(paths: Paths) -> None:
    store = SessionStore(paths)
    session = store.adopt("1", make_dir(paths))
    lock = ProfileLock(paths, session.id)
    lock.acquire()
    try:
        with pytest.raises(SessionBusyError):
            store.delete(session.id)
    finally:
        lock.release()
    assert (paths.profiles / str(session.id) / session.browser_dir).exists()
    store.delete(session.id)
    assert not (paths.profiles / str(session.id)).exists()
    assert store.list() == []


def test_damaged_description_is_skipped(paths: Paths) -> None:
    store = SessionStore(paths)
    good = store.adopt("1", make_dir(paths))
    bad = paths.profiles / str(uuid4())
    bad.mkdir()
    (bad / "session.json").write_text("{oops", encoding="utf-8")
    assert store.list() == [good]


def test_replace_folder_gives_an_empty_folder(paths: Paths) -> None:
    store = SessionStore(paths)
    session = store.adopt("1", make_dir(paths))
    fresh = store.fresh_browser_dir(session.id)
    assert fresh.browser_dir != session.browser_dir
    folder = paths.profiles / str(session.id) / fresh.browser_dir
    assert folder.is_dir() and list(folder.iterdir()) == []
    assert store.get(session.id) == fresh
