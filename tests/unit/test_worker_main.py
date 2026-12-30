"""The worker program: its lock, what it tells the app and the loop that loses no request."""

from __future__ import annotations

import asyncio
import sqlite3
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from fbcrawler.core.adapters.database.engine import SCHEMA_VERSION, open_database
from fbcrawler.core.adapters.database.targets import TargetRepository
from fbcrawler.core.adapters.database.work import WorkRepository
from fbcrawler.core.adapters.worker_process import WorkerLock, read_failure
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.domain.groups import GroupInfo
from fbcrawler.desktop import app as desktop_app
from fbcrawler.worker import main as worker_main


class FakeEngine:
    def __init__(self, work: WorkRepository, target_id: UUID | None) -> None:
        self.work = work
        self.target_id = target_id
        self.runs = 0

    async def run(self) -> None:
        self.runs += 1
        if self.runs == 1 and self.target_id is not None:
            # A request that arrives just as the engine decides to leave.
            await self.work.request([self.target_id], datetime.now(UTC))
        elif self.target_id is not None:
            await self.work.cancel([self.target_id], datetime.now(UTC))


class Fixture:
    def __init__(self, data: Path, target_id: UUID | None) -> None:
        self.data = data
        self.target_id = target_id
        self.engines: list[FakeEngine] = []

    def argv(self, *extra: str) -> list[str]:
        return ["--data", str(self.data), *extra]

    def snapshot(self) -> object:
        database = open_database(f"sqlite:///{self.data / 'fbcrawler.db'}")
        try:
            return asyncio.run(WorkRepository(database).snapshot(datetime.now(UTC)))
        finally:
            bind = database.kw.get("bind")
            if bind is not None:
                bind.dispose()


@pytest.fixture
def made(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fixture:
    data = tmp_path / "data"
    data.mkdir()
    database = open_database(f"sqlite:///{data / 'fbcrawler.db'}")

    async def prepare() -> UUID:
        targets = TargetRepository(database)
        await targets.add([GroupInfo("1", "Nhóm", "https://www.facebook.com/groups/1/")], uuid4())
        (target,) = await targets.list()
        return target.id

    target_id = asyncio.run(prepare())
    bind = database.kw.get("bind")
    if bind is not None:
        bind.dispose()
    fixture = Fixture(data, target_id)

    def build(
        paths: Paths, settings: object, factory: object, leave: Callable[[], bool]
    ) -> FakeEngine:
        engine = FakeEngine(WorkRepository(factory), fixture.target_id)  # type: ignore[arg-type]
        fixture.engines.append(engine)
        return engine

    monkeypatch.setattr(worker_main, "_build_engine", build)
    monkeypatch.setattr(worker_main, "kill_orphans", lambda paths: 0)
    monkeypatch.setattr(worker_main, "LOCK_WAIT_SECONDS", 0)
    return fixture


def test_second_worker_exits_quietly(made: Fixture) -> None:
    held = WorkerLock(Paths.create(made.data))
    assert held.acquire()
    try:
        assert worker_main.run(made.argv()) == 0
    finally:
        held.release()
    assert made.engines == []
    assert read_failure(Paths.create(made.data)) is None
    assert not (made.data / "logs").exists()


def test_file_of_another_version_is_left_alone(made: Fixture) -> None:
    file = made.data / "fbcrawler.db"
    connection = sqlite3.connect(file)
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION - 1}")
    connection.close()
    before = file.read_bytes()
    assert worker_main.run(made.argv()) == 0
    assert file.read_bytes() == before
    assert read_failure(Paths.create(made.data)) is None
    assert made.engines == []


def test_damaged_settings_are_noted_for_the_app(made: Fixture) -> None:
    (made.data / "settings.json").write_text("{not json", encoding="utf-8")
    assert worker_main.run(made.argv()) == 1
    note = read_failure(Paths.create(made.data))
    assert note is not None and "settings.json" in note
    assert made.engines == []


def test_request_made_while_leaving_is_served(made: Fixture) -> None:
    assert worker_main.run(made.argv()) == 0
    (engine,) = made.engines
    assert engine.runs == 2  # the request that came in as the first run ended got its own run
    assert read_failure(Paths.create(made.data)) is None


def test_no_request_means_one_run(made: Fixture) -> None:
    made.target_id = None
    assert worker_main.run(made.argv()) == 0
    assert [e.runs for e in made.engines] == [1]


def test_scheduled_wake_is_recorded(made: Fixture) -> None:
    made.target_id = None
    assert worker_main.run(made.argv()) == 0
    assert made.snapshot().last_task_wake_at is None  # type: ignore[attr-defined]
    assert worker_main.run(made.argv("--scheduled")) == 0
    assert made.snapshot().last_task_wake_at is not None  # type: ignore[attr-defined]


def test_desktop_worker_flag_opens_no_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr(worker_main, "run", lambda argv: seen.append(list(argv)) or 7)

    def forbidden(*args: object, **kwargs: object) -> int:
        raise AssertionError("the app must not start")

    monkeypatch.setattr(desktop_app, "run", forbidden)
    monkeypatch.setattr(sys, "argv", ["x", "--worker", "--data", str(tmp_path), "--scheduled"])
    assert desktop_app.main() == 7
    assert seen == [["--data", str(tmp_path), "--scheduled"]]
    assert not (tmp_path / "app.lock").exists()
