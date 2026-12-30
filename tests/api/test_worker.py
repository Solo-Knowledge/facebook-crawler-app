"""The app hands every crawl to the worker: requests, stops, pause and starting the worker."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from fbcrawler.api.services import build_services
from fbcrawler.core.adapters.browser.installed import BrowserLaunchError
from fbcrawler.core.adapters.database.models import TargetWork
from fbcrawler.core.adapters.database.unit import transact
from fbcrawler.core.adapters.worker_process import WorkerStartError
from fbcrawler.core.config.paths import Paths
from fbcrawler.core.config.settings import AppSettings
from fbcrawler.core.domain.groups import GroupInfo
from tests.api.conftest import Env, FakeCrawler, until
from tests.api.test_routes import add_group, assert_error
from tests.support.worker import InProcessStarter

OTHER = "https://www.facebook.com/groups/456/"
NOT_STARTED = "Không khởi động được tiến trình chạy ngầm (OSError)"


def running_ids(queue: dict[str, object]) -> list[str]:
    return [r["target_id"] for r in queue["running"]]  # type: ignore[attr-defined, index]


async def age_holds(env: Env) -> None:
    """Make every hold look as if its worker stopped renewing it long ago."""

    def job(session: Session) -> None:
        for row in session.scalars(select(TargetWork).where(TargetWork.holder.is_not(None))):
            row.hold_until = datetime.now(UTC) - timedelta(seconds=1)

    await transact(env.services.database, job, write=True)


class KeptStarter:
    """Like the real starter: closing the app leaves the worker running."""

    def __init__(self, inner: InProcessStarter) -> None:
        self.inner = inner

    def ensure(self) -> None:
        self.inner.ensure()

    async def close(self) -> None:
        return None


async def test_closing_the_app_leaves_the_visit_running(tmp_path: Path) -> None:
    crawler = FakeCrawler()
    inner = InProcessStarter(crawler)
    services = build_services(Paths.create(tmp_path / "data"), KeptStarter(inner))
    inner.attach(services)
    settings = services.settings.load()
    services.settings.save(AppSettings(**{**settings.__dict__, "browser_path": "/b/chrome"}))
    await services.start()
    info = GroupInfo("123", "Nhóm", "https://www.facebook.com/groups/123/")
    await services.targets.add([info], uuid4())
    (target,) = await services.targets.list()
    crawler.hold(target.id)
    assert await services.work.request([target.id], datetime.now(UTC)) == 1
    services.wake_worker()

    async def started() -> bool:
        return crawler.started == [target.id]

    await until(started)
    try:
        await services.close()
        await asyncio.sleep(0.3)  # many ticks of the worker after the app closed
        assert crawler.cancels == 0
        assert inner.running
        snapshot = await services.work.snapshot(datetime.now(UTC))
        assert [r.target_id for r in snapshot.running] == [target.id]
    finally:
        await inner.close()
        bind = services.database.kw.get("bind")
        if bind is not None:
            bind.dispose()


async def test_a_second_start_of_the_app_leaves_a_live_visit_alone(env: Env) -> None:
    session = env.make_session()
    group = await add_group(env, session)
    env.crawler.hold(group)
    await env.client.post("/api/runs", json={"group_ids": [str(group)]})
    await env.until_running(group)
    run_id = await env.services.runs.start(group, session, {}, session_name="s")
    await env.services.start()  # what the next start of the app does
    view = await env.services.runs.get(run_id)
    assert view is not None and view.finished_at is None
    assert running_ids(await env.queue()) == [str(group)]
    assert env.crawler.cancels == 0
    env.crawler.hold(group).set()


async def test_a_dead_worker_is_started_again_while_the_app_is_open(env: Env) -> None:
    group = await add_group(env, env.make_session())
    env.crawler.hold(group)
    await env.client.post("/api/runs", json={"group_ids": [str(group)]})
    await env.until_running(group)
    await env.starter.kill()
    assert env.starter.starts == 1
    await age_holds(env)  # the hold of the dead worker runs out
    env.services.restart_seconds = 0

    async def again() -> bool:
        return env.crawler.started == [group, group]

    await until(again)
    assert env.starter.starts == 2
    await env.until_running(group)
    env.crawler.hold(group).set()
    await env.until_idle()


async def test_stop_names_one_group(env: Env) -> None:
    first = await add_group(env, env.make_session("1"))
    second = await add_group(env, env.make_session("2"), OTHER)
    env.crawler.hold(first)
    env.crawler.hold(second)
    await env.client.post("/api/runs", json={"group_ids": [str(first), str(second)]})
    await env.until_running(first)
    await env.until_running(second)
    stopped = await env.client.post("/api/queue/stop", json={"target_id": str(first)})
    assert stopped.status_code == 200
    stopping = {r["target_id"]: r["stopping"] for r in stopped.json()["running"]}
    assert stopping == {str(first): True, str(second): False}

    async def only_second() -> bool:
        return running_ids(await env.queue()) == [str(second)]

    await until(only_second)
    assert env.crawler.cancels == 1
    await env.client.post("/api/queue/stop", json={"all": True})
    await env.until_idle()
    assert env.crawler.cancels == 2


async def test_run_while_paused_is_refused_and_resume_runs_what_waits(env: Env) -> None:
    session = env.make_session()
    first = await add_group(env, session)
    second = await add_group(env, session, OTHER)  # same session: it waits for the first
    env.crawler.hold(first)
    await env.client.post("/api/runs", json={"group_ids": [str(first), str(second)]})
    await env.until_running(first)
    paused = await env.client.put("/api/queue/paused", json={"paused": True})
    assert paused.status_code == 200 and paused.json()["paused"] is True
    body = assert_error(
        await env.client.post("/api/runs", json={"group_ids": [str(second)]}),
        409,
        "WORKER_PAUSED",
    )
    assert body["message"] == "Chạy ngầm đang tạm dừng; hãy tiếp tục trước khi chạy"
    env.crawler.hold(first).set()  # the running visit is allowed to finish

    async def finished_and_left() -> bool:
        queue = await env.queue()
        return not queue["running"] and not env.starter.running

    await until(finished_and_left)
    queue = await env.queue()
    assert [w["target_id"] for w in queue["waiting"]] == [str(second)]
    assert env.crawler.started == [first]
    resumed = await env.client.put("/api/queue/paused", json={"paused": False})
    assert resumed.json()["paused"] is False

    async def second_ran() -> bool:
        return env.crawler.started == [first, second]

    await until(second_ran)
    await env.until_idle()


async def test_worker_that_cannot_start_is_told_and_the_request_stays(env: Env) -> None:
    group = await add_group(env, env.make_session())
    env.starter.failure = WorkerStartError(NOT_STARTED)
    body = assert_error(
        await env.client.post("/api/runs", json={"group_ids": [str(group)]}),
        409,
        "WORKER_NOT_STARTED",
    )
    assert body["message"] == NOT_STARTED
    assert [w["target_id"] for w in (await env.queue())["waiting"]] == [str(group)]
    env.starter.failure = None
    env.services.restart_seconds = 0  # the watch tries again

    async def ran() -> bool:
        return env.crawler.started == [group]

    await until(ran)
    await env.until_idle()


async def test_fixing_the_browser_lets_waiting_groups_run(env: Env) -> None:
    group = await add_group(env, env.make_session())
    env.crawler.failures.append(BrowserLaunchError("/opt/browser/chrome", None, "1", "Hỏng"))
    await env.client.post("/api/runs", json={"group_ids": [str(group)]})

    async def halted() -> bool:
        queue = await env.queue()
        return queue["problem"] is not None and not env.starter.running

    await until(halted)
    queue = await env.queue()
    assert queue["problem"]["code"] == "BROWSER_FAILED"
    assert queue["halted_reason"] == queue["problem"]["message"]
    assert [w["target_id"] for w in queue["waiting"]] == [str(group)]
    saved = await env.client.put(
        "/api/system", json={"browser_path": "/other/chrome", "headed_crawl": False}
    )
    assert saved.status_code == 200

    async def ran_again() -> bool:
        return env.crawler.started == [group, group]

    await until(ran_again)
    await env.until_idle()
    assert (await env.queue())["problem"] is None


async def test_max_browsers_is_saved_and_checked(env: Env) -> None:
    assert (await env.client.get("/api/system")).json()["max_browsers"] == 2
    body = {"browser_path": "/opt/browser/chrome", "headed_crawl": False, "max_browsers": 5}
    saved = await env.client.put("/api/system", json=body)
    assert saved.json()["max_browsers"] == 5
    assert env.services.settings.load().max_browsers == 5
    del body["max_browsers"]
    assert (await env.client.put("/api/system", json=body)).json()["max_browsers"] == 5
    for wrong in (0, 11):
        refused = await env.client.put("/api/system", json={**body, "max_browsers": wrong})
        assert refused.status_code == 422
    assert env.services.settings.load().max_browsers == 5


async def test_disabling_a_group_cancels_its_waiting_request(env: Env) -> None:
    session = env.make_session()
    first = await add_group(env, session)
    second = await add_group(env, session, OTHER)
    env.crawler.hold(first)
    await env.client.post("/api/runs", json={"group_ids": [str(first), str(second)]})
    await env.until_running(first)
    await env.client.post(
        "/api/groups/enabled", json={"group_ids": [str(second)], "enabled": False}
    )
    assert (await env.queue())["waiting"] == []
    env.crawler.hold(first).set()
    await env.until_idle()
    assert env.crawler.started == [first]
