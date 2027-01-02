"""Real worker processes on the fake Facebook and a real SQLite file."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from playwright.async_api import async_playwright
from sqlalchemy import func, select, update

from fbcrawler.core.adapters.database.models import Comment, Post, TargetWork
from fbcrawler.core.adapters.database.profiles import ProfileRepository
from fbcrawler.core.adapters.database.runs import RunRepository, RunView
from fbcrawler.core.adapters.database.work import WorkRepository
from fbcrawler.core.application import sessions as sessions_module
from fbcrawler.core.config.settings import AppSettings, SettingsStore
from fbcrawler.core.domain.groups import GroupInfo
from fbcrawler.core.domain.results import RunResult
from tests.browser.test_session_service import ACCOUNT_ID, Env, build, signs_in

ROOT = Path(__file__).resolve().parents[2]
ENDS_WITHIN = 90
GROUPS = (
    GroupInfo("123", "Nhóm một", "https://www.facebook.com/groups/123/"),
    GroupInfo("456", "Nhóm hai", "https://www.facebook.com/groups/456/"),
)


@dataclass
class World:
    env: Env
    target_ids: list[UUID]
    children: list[subprocess.Popen[bytes]]

    def start(self, hang: bool = False) -> subprocess.Popen[bytes]:
        child_env = {**os.environ, "FBC_CHILD_HANG": "1" if hang else "0"}
        child = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "tests.support.worker_child",
                "--data",
                str(self.env.paths.base),
            ],
            cwd=ROOT,
            env=child_env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.children.append(child)
        return child

    async def request(self, *indexes: int) -> None:
        work = WorkRepository(self.env.database)
        await work.request([self.target_ids[i] for i in indexes], datetime.now(UTC))

    def count(self, model: type) -> int:
        with self.env.database() as session:
            return session.scalar(select(func.count()).select_from(model)) or 0

    async def runs(self) -> list[RunView]:
        return await RunRepository(self.env.database).list()

    async def wait_for(self, model: type, count: int) -> None:
        async with asyncio.timeout(ENDS_WITHIN):
            while self.count(model) < count:
                await asyncio.sleep(0.2)

    def age_the_hold(self) -> None:
        with self.env.database() as session, session.begin():
            session.execute(update(TargetWork).values(hold_until=datetime.now(UTC) - timedelta(1)))


async def finish(child: subprocess.Popen[bytes]) -> int:
    return await asyncio.wait_for(asyncio.to_thread(child.wait), ENDS_WITHIN)


@pytest.fixture
async def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[World]:
    env = build(tmp_path)
    async with async_playwright() as playwright:
        chromium = playwright.chromium.executable_path
    settings = AppSettings(database_url=f"sqlite:///{tmp_path / 'test.db'}", browser_path=chromium)
    SettingsStore(env.paths).save(settings)
    await env.service.start()
    await ProfileRepository(env.database).ensure_default(AppSettings("").limits)  # as the app does
    monkeypatch.setattr(sessions_module, "interactive_login", signs_in(ACCOUNT_ID))
    outcome = await env.service.login()
    assert outcome.session_id is not None
    await env.targets.add(list(GROUPS), outcome.session_id)
    by_name = {t.name: t.id for t in await env.targets.list()}
    made = World(env, [by_name[g.name] for g in GROUPS], [])
    yield made
    for child in made.children:
        if child.poll() is None:
            child.kill()
        child.wait()


async def test_killed_in_the_middle_then_run_again_without_duplicates(world: World) -> None:
    await world.request(0)
    first = world.start(hang=True)
    await world.wait_for(Post, 1)
    first.kill()
    first.wait()
    world.age_the_hold()
    second = world.start()
    assert await finish(second) == 0
    runs = await world.runs()
    assert [r.steps[0].result for r in runs] == [RunResult.FIRST, RunResult.INTERRUPTED]
    assert (world.count(Post), world.count(Comment)) == (3, 3)


async def test_two_children_at_once_run_each_group_once(world: World) -> None:
    await world.request(0, 1)
    children = [world.start(), world.start()]
    assert [await finish(child) for child in children] == [0, 0]
    runs = await world.runs()
    assert sorted(r.target_id for r in runs) == sorted(world.target_ids)
    assert all(r.finished_at is not None for r in runs)
    assert [r.steps[0].result for r in runs] == [RunResult.FIRST, RunResult.FIRST]
    assert (world.count(Post), world.count(Comment)) == (5, 5)
