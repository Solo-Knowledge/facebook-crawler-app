"""The routes on real services and a throwaway SQLite file; the crawler is a fake."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest

from fbcrawler.api.routes import system
from fbcrawler.core.adapters.browser.profile_lock import ProfileLock
from fbcrawler.core.application.sessions import JoinedGroups, SessionNotFoundError
from fbcrawler.core.config.settings import CrawlLimits
from fbcrawler.core.domain.groups import GroupInfo
from fbcrawler.core.domain.profiles import SessionCheck
from fbcrawler.core.domain.results import RunResult
from tests.api.conftest import Env

GROUP = "https://www.facebook.com/groups/123/"


async def add_group(env: Env, session_id: UUID, url: str = GROUP) -> UUID:
    response = await env.client.post(
        "/api/groups", json={"session_id": str(session_id), "urls": [url], "joined": []}
    )
    assert response.status_code == 200, response.text
    groups = (await env.client.get("/api/groups")).json()
    return UUID(
        next(g["id"] for g in groups if g["url"].endswith(url.rstrip("/").split("/")[-1] + "/"))
    )


async def wait_for(env: Env, operation_id: str) -> dict[str, object]:
    for _ in range(200):
        body = (await env.client.get(f"/api/operations/{operation_id}")).json()
        if body["status"] != "RUNNING":
            return dict(body)
        await asyncio.sleep(0.01)
    raise AssertionError("operation did not end")


def assert_error(response: object, status: int, code: str | None = None) -> dict[str, str]:
    body = response.json()  # type: ignore[attr-defined]
    assert response.status_code == status, body  # type: ignore[attr-defined]
    assert set(body) == {"code", "message"}
    if code is not None:
        assert body["code"] == code
    return dict(body)


# -- groups -------------------------------------------------------------------------------


async def test_two_urls_of_one_group_make_one_group(env: Env) -> None:
    session = env.make_session()
    response = await env.client.post(
        "/api/groups",
        json={
            "session_id": str(session),
            "urls": [GROUP, "https://m.facebook.com/groups/123?ref=share"],
        },
    )
    assert response.status_code == 200
    assert len((await env.client.get("/api/groups")).json()) == 1


async def test_one_bad_url_adds_nothing_and_is_named(env: Env) -> None:
    session = env.make_session()
    response = await env.client.post(
        "/api/groups",
        json={"session_id": str(session), "urls": [GROUP, "https://example.com/x", "  "]},
    )
    body = assert_error(response, 422, "INVALID_URL")
    assert "https://example.com/x" in body["message"]
    assert GROUP not in body["message"]
    assert (await env.client.get("/api/groups")).json() == []


async def test_adding_joined_groups_keeps_their_names(env: Env) -> None:
    session = env.make_session()
    await env.client.post(
        "/api/groups",
        json={"session_id": str(session), "joined": [{"external_id": "55", "name": "Nhóm Năm"}]},
    )
    (group,) = (await env.client.get("/api/groups")).json()
    assert group["name"] == "Nhóm Năm"
    assert group["session_name"] == "session-01"


async def test_adding_nothing_or_for_unknown_session_is_refused(env: Env) -> None:
    session = env.make_session()
    assert_error(
        await env.client.post("/api/groups", json={"session_id": str(session)}), 422, "NO_GROUPS"
    )
    assert_error(
        await env.client.post("/api/groups", json={"session_id": str(uuid4()), "urls": [GROUP]}),
        404,
        "SESSION_NOT_FOUND",
    )


async def test_assign_and_remove(env: Env) -> None:
    first, second = env.make_session("1"), env.make_session("2")
    group = await add_group(env, first)
    response = await env.client.post(
        "/api/groups/assign", json={"group_ids": [str(group)], "session_id": str(second)}
    )
    assert response.status_code == 204
    assert (await env.client.get("/api/groups")).json()[0]["session_id"] == str(second)
    response = await env.client.post("/api/groups/remove", json={"group_ids": [str(group)]})
    assert response.status_code == 204
    assert (await env.client.get("/api/groups")).json() == []


async def test_assign_or_remove_unknown_group_is_not_found(env: Env) -> None:
    session = env.make_session()
    body = {"group_ids": [str(uuid4())], "session_id": str(session)}
    assert_error(await env.client.post("/api/groups/assign", json=body), 404, "GROUP_NOT_FOUND")
    assert_error(
        await env.client.post("/api/groups/remove", json={"group_ids": body["group_ids"]}),
        404,
        "GROUP_NOT_FOUND",
    )


async def test_removing_a_running_or_waiting_group_is_refused(env: Env) -> None:
    session = env.make_session()
    running = await add_group(env, session)
    waiting = await add_group(env, session, "https://www.facebook.com/groups/456/")
    env.crawler.hold(running)
    await env.client.post("/api/runs", json={"group_ids": [str(running), str(waiting)]})
    await env.until_running(running)
    for group in (running, waiting):
        body = assert_error(
            await env.client.post("/api/groups/remove", json={"group_ids": [str(group)]}),
            409,
            "GROUP_BUSY",
        )
        assert body["message"]
    assert len((await env.client.get("/api/groups")).json()) == 2
    states = {g["id"]: g["state"] for g in (await env.client.get("/api/groups")).json()}
    assert states == {str(running): "RUNNING", str(waiting): "WAITING"}
    await env.client.post("/api/queue/stop", json={"all": True})


# -- runs and the queue -----------------------------------------------------------------------


async def test_run_without_browser_is_refused(env: Env) -> None:
    session = env.make_session()
    group = await add_group(env, session)
    env.set_browser(None)
    response = await env.client.post("/api/runs", json={"group_ids": [str(group)]})
    assert_error(response, 409, "BROWSER_NOT_SET")
    assert env.crawler.started == []


async def test_run_of_a_group_without_session_names_the_group(env: Env) -> None:
    session = env.make_session()
    group = await add_group(env, session)
    await env.services.targets.assign([group], None)
    body = assert_error(
        await env.client.post("/api/runs", json={"group_ids": [str(group)]}),
        409,
        "GROUP_NO_SESSION",
    )
    assert body["message"] == "Nhóm chưa có session để chạy: 123. Hãy gán session cho nhóm"
    assert env.crawler.started == []


async def test_run_adds_groups_and_the_queue_shows_progress(env: Env) -> None:
    session = env.make_session()
    group = await add_group(env, session)
    env.crawler.hold(group)
    response = await env.client.post("/api/runs", json={"group_ids": [str(group)]})
    assert response.json() == {"added": 1}
    await env.until_running(group)
    queue = await env.queue()
    assert queue["current"]["target_id"] == str(group)
    assert queue["current"]["progress"]["posts_seen"] == 3
    (running,) = queue["running"]
    assert running["progress"]["posts_seen"] == 3
    assert running["session_name"] == "session-01"
    assert queue["waiting"] == []
    assert queue["worker_seen"] is True and queue["paused"] is False
    assert queue["problem"] is None and queue["halted_reason"] is None
    again = await env.client.post("/api/runs", json={"group_ids": [str(group)]})
    assert again.json() == {"added": 0}
    stopped = await env.client.post("/api/queue/stop", json={"all": False})
    assert stopped.status_code == 200
    assert stopped.json()["running"][0]["stopping"] is True  # it returns at once
    await env.until_idle()
    assert env.crawler.cancels == 1
    assert (await env.queue())["current"] is None


async def test_opening_the_app_again_does_not_touch_a_running_crawl(env: Env) -> None:
    session = env.make_session()
    group = await add_group(env, session)
    env.crawler.hold(group)
    await env.client.post("/api/runs", json={"group_ids": [str(group)]})
    await env.until_running(group)
    from tests.api.conftest import TOKEN

    for _ in range(2):  # a second tab, or a reload
        assert (await env.anonymous.get("/open", params={"token": TOKEN})).status_code == 303
        assert (await env.anonymous.get("/api/groups")).status_code == 200
    queue = (await env.client.get("/api/queue")).json()
    assert queue["current"]["target_id"] == str(group)
    assert queue["current"]["stopping"] is False
    assert env.crawler.cancels == 0
    env.crawler.hold(group).set()


async def test_history_reads_runs_and_unknown_ones_are_not_found(env: Env) -> None:
    session = env.make_session()
    group = await add_group(env, session)
    run_id = await env.services.runs.start(group, session, {}, session_name="session-01")
    runs = (await env.client.get("/api/runs")).json()
    assert [r["id"] for r in runs] == [str(run_id)]
    assert (await env.client.get(f"/api/runs/{run_id}")).json()["session_name"] == "session-01"
    assert (await env.client.get(f"/api/runs/{run_id}/posts")).json() == []
    assert_error(await env.client.get(f"/api/runs/{uuid4()}"), 404, "RUN_NOT_FOUND")
    assert_error(await env.client.get(f"/api/runs/{uuid4()}/posts"), 404, "RUN_NOT_FOUND")
    assert_error(await env.client.get(f"/api/posts/{uuid4()}"), 404, "POST_NOT_FOUND")


# -- sessions and operations -------------------------------------------------------------------


async def test_setup_says_what_exists(env: Env) -> None:
    assert (await env.client.get("/api/setup")).json() == {
        "browser": False,  # saved, but never opened successfully
        "session": False,
        "group": False,
        "run": False,
    }
    env.set_tested("/opt/browser/chrome")
    session = env.make_session()
    await add_group(env, session)
    assert (await env.client.get("/api/setup")).json()["session"] is False  # not checked yet
    await env.services.sessions.start()
    await env.services.accounts.set_status(session, "READY", datetime.now(UTC))
    assert (await env.client.get("/api/setup")).json() == {
        "browser": True,
        "session": True,
        "group": True,
        "run": False,
    }
    env.set_browser(None)
    assert (await env.client.get("/api/setup")).json()["browser"] is False
    env.set_browser("/other/chrome")  # a path that was not the one tested
    assert (await env.client.get("/api/setup")).json()["browser"] is False


async def seed_feed_run(env: Env, result: RunResult, *, finish: bool = True) -> None:
    session = env.make_session()
    target = await add_group(env, session)
    runs = env.services.runs
    run_id = await runs.start(target, uuid4(), {}, session_name="session-01")
    step = await runs.start_step(run_id, "DISCOVER")
    await runs.finish_step(step, result, "POST_BUDGET", {})
    if finish:
        await runs.finish(run_id)


@pytest.mark.parametrize(
    ("result", "finish", "expected"),
    [
        (RunResult.FIRST, True, True),
        (RunResult.COMPLETE, True, True),
        (RunResult.PARTIAL, True, True),
        (RunResult.FAILED, True, False),
        (RunResult.STOPPED, True, False),
        (RunResult.FIRST, False, False),
    ],
)
async def test_setup_run_needs_a_finished_run_that_read_posts(
    env: Env, result: RunResult, finish: bool, expected: bool
) -> None:
    await seed_feed_run(env, result, finish=finish)
    body = (await env.client.get("/api/setup")).json()
    assert body["run"] is expected
    # A finished run that read posts also proves the browser opens.
    assert body["browser"] is expected


async def test_browser_test_records_the_tested_path(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fbcrawler.core.adapters.browser.installed import BrowserLaunchError

    async def fake_try(path: str) -> str:
        if path == "/bad":
            raise BrowserLaunchError(path, None, "1", "Không tìm thấy trình duyệt")
        return "Mở được"

    monkeypatch.setattr(system, "try_browser", fake_try)
    assert env.services.settings.load().tested_browser is None
    failed = await env.client.post("/api/browsers/test", json={"path": "/bad"})
    await wait_for(env, failed.json()["id"])
    assert env.services.settings.load().tested_browser is None
    started = await env.client.post("/api/browsers/test", json={"path": "/x/chrome"})
    assert (await wait_for(env, started.json()["id"]))["status"] == "DONE"
    saved = env.services.settings.load()
    assert (saved.browser_path, saved.tested_browser) == ("/x/chrome", "/x/chrome")


async def test_a_browser_that_works_is_not_saved_while_a_crawl_uses_another(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_try(path: str) -> str:
        return "Mở được"

    monkeypatch.setattr(system, "try_browser", fake_try)
    group = await add_group(env, env.make_session())
    env.crawler.hold(group)
    await env.client.post("/api/runs", json={"group_ids": [str(group)]})
    await env.until_running(group)
    started = await env.client.post("/api/browsers/test", json={"path": "/x/chrome"})
    ended = await wait_for(env, started.json()["id"])
    assert ended["status"] == "FAILED" and "chưa lưu" in ended["message"]
    saved = env.services.settings.load()
    assert (saved.browser_path, saved.tested_browser) == ("/opt/browser/chrome", None)


async def test_spaces_around_a_browser_path_do_not_undo_the_test(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    tried: list[str] = []

    async def fake_try(path: str) -> str:
        tried.append(path)
        return "Mở được"

    monkeypatch.setattr(system, "try_browser", fake_try)
    started = await env.client.post("/api/browsers/test", json={"path": "  /x/chrome "})
    await wait_for(env, started.json()["id"])
    body = {"browser_path": " /x/chrome  ", "headed_crawl": False}
    assert (await env.client.put("/api/system", json=body)).status_code == 200
    assert tried == ["/x/chrome"]
    assert (await env.client.get("/api/setup")).json()["browser"] is True
    blank = await env.client.post("/api/browsers/test", json={"path": "   "})
    assert_error(blank, 422, "VALIDATION_ERROR")


async def test_a_browser_test_that_ends_while_the_path_is_saved_is_kept(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def reset() -> None:  # the browser test ends while the sessions are reset
        env.set_tested("/x/chrome")

    monkeypatch.setattr(env.services.accounts, "reset_all", reset)
    body = {"browser_path": "/x/chrome", "headed_crawl": False}
    assert (await env.client.put("/api/system", json=body)).status_code == 200
    saved = env.services.settings.load()
    assert (saved.browser_path, saved.tested_browser) == ("/x/chrome", "/x/chrome")


async def test_setup_run_is_not_forgotten_after_many_failed_runs(env: Env) -> None:
    await seed_feed_run(env, RunResult.COMPLETE)
    [target] = await env.services.targets.list()
    for _ in range(205):
        run_id = await env.services.runs.start(target.id, uuid4(), {}, session_name="s")
        await env.services.runs.finish(run_id)
    assert (await env.client.get("/api/setup")).json()["run"] is True


async def test_check_runs_as_an_operation(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    session = env.make_session()

    async def fake_check(session_id: UUID) -> SessionCheck:
        return SessionCheck("READY", "100")

    monkeypatch.setattr(env.services.sessions, "check", fake_check)
    started = await env.client.post(f"/api/sessions/{session}/check")
    assert started.status_code == 200
    assert started.json()["status"] == "RUNNING"
    done = await wait_for(env, started.json()["id"])
    assert done["status"] == "DONE"
    assert done["kind"] == "check"
    assert done["session_id"] == str(session)


async def test_joined_groups_operation_returns_the_list(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = env.make_session()

    async def fake_scan(session_id: UUID) -> JoinedGroups:
        return JoinedGroups([GroupInfo("9", "Chín", GROUP)], False, "Danh sách chưa đầy đủ")

    monkeypatch.setattr(env.services.sessions, "joined_groups", fake_scan)
    started = await env.client.post(f"/api/sessions/{session}/joined-groups")
    done = await wait_for(env, started.json()["id"])
    assert done["status"] == "DONE"
    assert done["complete"] is False
    assert done["joined"] == [{"external_id": "9", "name": "Chín", "url": GROUP}]


async def test_failed_operation_names_the_kind_not_the_message(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = env.make_session()

    async def broken(session_id: UUID) -> SessionCheck:
        raise RuntimeError("post text that must not leak")

    monkeypatch.setattr(env.services.sessions, "check", broken)
    started = await env.client.post(f"/api/sessions/{session}/check")
    done = await wait_for(env, started.json()["id"])
    assert done["status"] == "FAILED"
    assert "RuntimeError" in str(done["message"])
    assert "must not leak" not in str(done["message"])


async def test_one_operation_per_session_and_cancel(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = env.make_session()
    never = asyncio.Event()

    async def slow(session_id: UUID) -> SessionCheck:
        await never.wait()
        return SessionCheck("READY", "100")

    monkeypatch.setattr(env.services.sessions, "check", slow)
    started = await env.client.post(f"/api/sessions/{session}/check")
    assert_error(await env.client.post(f"/api/sessions/{session}/check"), 409, "SESSION_BUSY")
    assert_error(
        await env.client.post("/api/sessions/login", json={"session_id": str(session)}),
        409,
        "SESSION_BUSY",
    )
    sessions = (await env.client.get("/api/sessions")).json()
    assert sessions[0]["busy"] is True
    cancelled = await env.client.post(f"/api/operations/{started.json()['id']}/cancel")
    assert cancelled.json()["status"] == "CANCELLED"
    # The session is free again.
    again = await env.client.post(f"/api/sessions/{session}/check")
    assert again.status_code == 200
    await env.client.post(f"/api/operations/{again.json()['id']}/cancel")


async def test_unknown_operation_and_session_are_not_found(env: Env) -> None:
    assert_error(await env.client.get(f"/api/operations/{uuid4()}"), 404, "OPERATION_NOT_FOUND")
    assert_error(
        await env.client.post(f"/api/operations/{uuid4()}/cancel"), 404, "OPERATION_NOT_FOUND"
    )
    assert_error(await env.client.post(f"/api/sessions/{uuid4()}/check"), 404, "SESSION_NOT_FOUND")
    assert_error(await env.client.delete(f"/api/sessions/{uuid4()}"), 404, "SESSION_NOT_FOUND")


async def test_operations_need_a_browser(env: Env) -> None:
    session = env.make_session()
    env.set_browser(None)
    assert_error(await env.client.post(f"/api/sessions/{session}/check"), 409, "BROWSER_NOT_SET")
    assert_error(await env.client.post("/api/sessions/login", json={}), 409, "BROWSER_NOT_SET")


async def test_delete_session_with_a_running_operation_is_refused(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = env.make_session()
    never = asyncio.Event()

    async def slow(session_id: UUID) -> SessionCheck:
        await never.wait()
        return SessionCheck("READY", "100")

    monkeypatch.setattr(env.services.sessions, "check", slow)
    started = await env.client.post(f"/api/sessions/{session}/check")
    assert_error(await env.client.delete(f"/api/sessions/{session}"), 409, "SESSION_BUSY")
    await env.client.post(f"/api/operations/{started.json()['id']}/cancel")


async def test_delete_session_whose_browser_is_open_elsewhere_is_refused(env: Env) -> None:
    session = env.make_session()
    lock = ProfileLock(env.services.paths, session)
    lock.acquire()
    try:
        assert_error(await env.client.delete(f"/api/sessions/{session}"), 409, "SESSION_BUSY")
    finally:
        lock.release()
    assert (await env.client.delete(f"/api/sessions/{session}")).status_code == 204
    assert (await env.client.get("/api/sessions")).json() == []


async def test_delete_session_keeps_its_groups_without_a_session(env: Env) -> None:
    session = env.make_session()
    await add_group(env, session)
    await env.client.delete(f"/api/sessions/{session}")
    (group,) = (await env.client.get("/api/groups")).json()
    assert group["session_id"] is None


# -- system -----------------------------------------------------------------------------------


def system_body(env: Env, **changes: object) -> dict[str, object]:
    current = env.services.settings.load()
    body: dict[str, object] = {
        "browser_path": current.browser_path,
        "headed_crawl": current.headed_crawl,
    }
    body.update(changes)
    return body


async def statuses(env: Env) -> list[str]:
    return [s["status"] for s in (await env.client.get("/api/sessions")).json()]


async def test_changing_the_browser_makes_every_session_unchecked(env: Env) -> None:
    first, second = env.make_session("1"), env.make_session("2")
    await env.services.accounts.sync(env.services.store.list())
    await env.services.accounts.set_status(first, "READY", datetime.now(UTC))
    await env.services.accounts.set_status(second, "LOGIN_REQUIRED", datetime.now(UTC))
    assert sorted(await statuses(env)) == ["LOGIN_REQUIRED", "READY"]
    response = await env.client.put(
        "/api/system", json=system_body(env, browser_path="/other/chrome")
    )
    assert response.status_code == 200
    assert response.json()["browser_path"] == "/other/chrome"
    assert await statuses(env) == ["UNCHECKED", "UNCHECKED"]


async def test_system_no_longer_carries_limits(env: Env) -> None:
    assert "limits" not in (await env.client.get("/api/system")).json()


async def test_saving_the_system_keeps_the_limits_in_the_file(env: Env) -> None:
    limits = CrawlLimits(max_posts=7)
    current = env.services.settings.load()
    env.services.settings.save(replace(current, limits=limits))
    response = await env.client.put("/api/system", json=system_body(env, headed_crawl=True))
    assert response.status_code == 200
    saved = env.services.settings.load()
    assert saved.limits == limits and saved.headed_crawl is True


async def test_system_says_where_the_data_is(env: Env) -> None:
    body = (await env.client.get("/api/system")).json()
    assert body["data_dir"] == str(env.services.paths.base)
    assert body["database_kind"] == "sqlite"
    assert body["database_path"].endswith("fbcrawler.db")
    assert "sqlite:" not in str(body)


async def test_the_data_folder_can_be_planned_and_cancelled(env: Env, tmp_path: Path) -> None:
    chosen = tmp_path / "khac"
    planned = await env.client.put("/api/system/database", json={"folder": f'"{chosen}"'})
    assert planned.status_code == 200
    assert planned.json()["next_database_path"] == str(chosen / "fbcrawler.db")
    assert planned.json()["database_path"].startswith(str(env.services.paths.base))
    # Saving other settings keeps the plan.
    kept = await env.client.put("/api/system", json=system_body(env, headed_crawl=True))
    assert kept.json()["next_database_path"] == str(chosen / "fbcrawler.db")
    cancelled = await env.client.delete("/api/system/database")
    assert cancelled.json()["next_database_path"] is None


async def test_a_data_folder_that_cannot_be_used_is_refused(env: Env, tmp_path: Path) -> None:
    async def put(folder: str) -> httpx.Response:
        return await env.client.put("/api/system/database", json={"folder": folder})

    assert_error(await put("tuong/doi"), 409, "BAD_DATA_FOLDER")
    assert_error(await put(str(env.services.paths.base)), 409, "BAD_DATA_FOLDER")
    (tmp_path / "co-san").mkdir()
    (tmp_path / "co-san" / "fbcrawler.db").write_bytes(b"x")
    assert_error(await put(str(tmp_path / "co-san")), 409, "DATABASE_EXISTS")
    assert env.services.settings.load().next_database is None


async def test_browser_test_is_an_operation(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:

    async def fake_try(path: str) -> str:
        assert path == "/x/chrome"
        return "Mở được"

    monkeypatch.setattr(system, "try_browser", fake_try)
    started = await env.client.post("/api/browsers/test", json={"path": "/x/chrome"})
    assert started.json()["kind"] == "browser-test"
    assert started.json()["session_id"] is None
    assert (await wait_for(env, started.json()["id"]))["status"] == "DONE"


async def test_browser_list(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    from fbcrawler.core.adapters.browser.installed import InstalledBrowser

    monkeypatch.setattr(
        system, "find_browsers", lambda: [InstalledBrowser("Chromium", "/c", "1.2.3")]
    )
    monkeypatch.setattr(system, "supported_version", lambda: "9.9.9")
    body = (await env.client.get("/api/browsers")).json()
    assert body == {
        "supported_version": "9.9.9",
        "browsers": [{"name": "Chromium", "path": "/c", "version": "1.2.3"}],
    }


# -- errors -----------------------------------------------------------------------------------


async def test_unknown_path_under_api_is_json_404(env: Env) -> None:
    body = assert_error(await env.client.get("/api/khong-co"), 404, "NOT_FOUND")
    assert body["message"]


async def test_wrong_method_is_json_405(env: Env) -> None:
    assert_error(await env.client.delete("/api/setup"), 405, "METHOD_NOT_ALLOWED")


async def test_bad_id_is_a_validation_error_without_the_value(env: Env) -> None:
    body = assert_error(await env.client.get("/api/runs/not-a-uuid"), 422, "VALIDATION_ERROR")
    assert "not-a-uuid" not in body["message"]


async def test_unexpected_error_never_shows_its_message(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom() -> list[object]:
        raise RuntimeError("crawled post text")

    monkeypatch.setattr(env.services.targets, "list", boom)
    body = assert_error(await env.client.get("/api/groups"), 500, "INTERNAL_ERROR")
    assert "crawled post text" not in body["message"]


async def test_damaged_settings_are_reported_with_the_file(env: Env) -> None:
    (env.services.paths.base / "settings.json").write_text("{bad", encoding="utf-8")
    body = assert_error(await env.client.get("/api/system"), 500, "SETTINGS_ERROR")
    assert "settings.json" in body["message"]


async def test_cancel_before_the_first_step_frees_the_session(env: Env) -> None:
    from fbcrawler.api.operations import Outcome

    session = env.make_session()

    async def work() -> Outcome:
        raise AssertionError("must never start")

    manager = env.services.operations
    operation = manager.start("check", str(session), session, work)
    cancelled = await manager.cancel(operation.id)  # no await in between: the job never began
    assert cancelled is not None
    assert cancelled.status.value == "CANCELLED"
    assert not manager.is_busy(str(session))
    again = await env.client.post(f"/api/sessions/{session}/check")
    assert again.status_code == 200
    await env.client.post(f"/api/operations/{again.json()['id']}/cancel")


async def test_adding_groups_counts_only_new_ones(env: Env) -> None:
    session = env.make_session()
    await add_group(env, session)
    body = {"session_id": str(session), "urls": [GROUP], "joined": []}
    again = await env.client.post("/api/groups", json=body)
    assert again.json() == {"added": 0}


async def test_changing_the_browser_during_a_crawl_is_refused(env: Env) -> None:
    group = await add_group(env, env.make_session())
    env.crawler.hold(group)
    await env.client.post("/api/runs", json={"group_ids": [str(group)]})
    await env.until_running(group)
    changed = await env.client.put("/api/system", json=system_body(env, browser_path="/other"))
    assert_error(changed, 409, "BROWSER_IN_USE")
    assert env.services.settings.load().browser_path == "/opt/browser/chrome"
    # The other settings may still change: they apply from the next group on.
    same = await env.client.put("/api/system", json=system_body(env, headed_crawl=True))
    assert same.status_code == 200


async def test_changing_the_browser_during_a_session_check_is_refused(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = env.make_session()

    async def slow(session_id: UUID) -> SessionCheck:
        await asyncio.Event().wait()
        raise AssertionError

    monkeypatch.setattr(env.services.sessions, "check", slow)
    await env.client.post(f"/api/sessions/{session}/check")
    changed = await env.client.put("/api/system", json=system_body(env, browser_path="/other"))
    assert_error(changed, 409, "BROWSER_IN_USE")


async def test_failed_status_reset_keeps_the_old_browser(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken() -> None:
        raise OSError("disk")

    monkeypatch.setattr(env.services.accounts, "reset_all", broken)
    changed = await env.client.put("/api/system", json=system_body(env, browser_path="/other"))
    assert changed.status_code == 500
    assert env.services.settings.load().browser_path == "/opt/browser/chrome"


@pytest.mark.parametrize(
    ("error", "message", "logged"),
    [
        (KeyError("bí mật"), "Có lỗi không mong đợi (KeyError)", True),
        (SessionNotFoundError("x"), "Không tìm thấy session này", False),
    ],
)
async def test_only_a_missing_session_is_called_missing(
    env: Env,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
    message: str,
    logged: bool,
) -> None:
    async def broken(session_id: UUID) -> SessionCheck:
        raise error

    monkeypatch.setattr(env.services.sessions, "check", broken)
    started = (await env.client.post(f"/api/sessions/{env.make_session()}/check")).json()
    assert (await wait_for(env, started["id"]))["message"] == message
    assert ("Operation failed: KeyError" in caplog.text) is logged
    assert "bí mật" not in caplog.text


async def test_history_returns_as_many_runs_as_asked(env: Env) -> None:
    group = await add_group(env, env.make_session())
    for _ in range(3):
        await env.services.runs.start(group, uuid4(), {}, session_name="s")
    assert len((await env.client.get("/api/runs?limit=2")).json()) == 2
    assert len((await env.client.get("/api/runs?limit=9")).json()) == 3
    assert_error(await env.client.get("/api/runs?limit=0"), 422, "VALIDATION_ERROR")


# -- turning groups off and pausing sessions ----------------------------------------------------


async def test_run_of_a_disabled_group_is_refused_and_names_it(env: Env) -> None:
    session = env.make_session()
    off = await add_group(env, session)
    on = await add_group(env, session, "https://www.facebook.com/groups/456/")
    response = await env.client.post(
        "/api/groups/enabled", json={"group_ids": [str(off)], "enabled": False}
    )
    assert response.status_code == 204
    body = assert_error(
        await env.client.post("/api/runs", json={"group_ids": [str(on), str(off)]}),
        409,
        "GROUP_DISABLED",
    )
    assert "123" in body["message"] and "456" not in body["message"]
    assert env.crawler.started == []
    assert (await env.client.get("/api/queue")).json()["waiting"] == []
    groups = {g["id"]: g["enabled"] for g in (await env.client.get("/api/groups")).json()}
    assert groups == {str(off): False, str(on): True}


async def test_run_with_a_paused_session_is_refused_and_names_the_groups(env: Env) -> None:
    paused, active = env.make_session("1"), env.make_session("2")
    first = await add_group(env, paused)
    second = await add_group(env, active, "https://www.facebook.com/groups/456/")
    await env.services.sessions.start()
    response = await env.client.post(f"/api/sessions/{paused}/paused", json={"paused": True})
    assert response.status_code == 204
    listed = {s["id"]: s["paused"] for s in (await env.client.get("/api/sessions")).json()}
    assert listed == {str(paused): True, str(active): False}
    body = assert_error(
        await env.client.post("/api/runs", json={"group_ids": [str(second), str(first)]}),
        409,
        "SESSION_PAUSED",
    )
    assert "123" in body["message"] and "456" not in body["message"]
    assert env.crawler.started == []
    await env.client.post(f"/api/sessions/{paused}/paused", json={"paused": False})
    response = await env.client.post("/api/runs", json={"group_ids": [str(first)]})
    assert response.status_code == 200


async def test_pausing_an_unknown_session_is_not_found(env: Env) -> None:
    assert_error(
        await env.client.post(f"/api/sessions/{uuid4()}/paused", json={"paused": True}),
        404,
        "SESSION_NOT_FOUND",
    )
    assert_error(
        await env.client.post(
            "/api/groups/enabled", json={"group_ids": [str(uuid4())], "enabled": False}
        ),
        404,
        "GROUP_NOT_FOUND",
    )


async def test_disabling_or_pausing_takes_waiting_groups_out_but_keeps_the_running_one(
    env: Env,
) -> None:
    mine, other = env.make_session("1"), env.make_session("2")
    running = await add_group(env, mine)
    waiting = await add_group(env, mine, "https://www.facebook.com/groups/456/")
    third = await add_group(env, other, "https://www.facebook.com/groups/789/")
    await env.services.sessions.start()
    env.set_max_browsers(1)  # so that the group of the other session waits
    env.crawler.hold(running)
    await env.client.post(
        "/api/runs", json={"group_ids": [str(running), str(waiting), str(third)]}
    )
    await env.until_running(running)
    await env.client.post(
        "/api/groups/enabled", json={"group_ids": [str(waiting), str(running)], "enabled": False}
    )
    queue = (await env.client.get("/api/queue")).json()
    assert queue["current"]["target_id"] == str(running)
    assert [w["target_id"] for w in queue["waiting"]] == [str(third)]
    await env.client.post(f"/api/sessions/{other}/paused", json={"paused": True})
    queue = (await env.client.get("/api/queue")).json()
    assert queue["current"]["target_id"] == str(running)
    assert queue["waiting"] == []
    await env.client.post("/api/queue/stop", json={"all": True})


# -- importing cookies ------------------------------------------------------------------------

LEAK = "synthetic-secret-cookie-value"


async def test_import_cookies_reports_every_file_and_leaks_no_content(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fbcrawler.core.application.sessions import ImportOutcome

    async def fake_import(text: str) -> ImportOutcome:
        if "bad" in text:
            return ImportOutcome(False, None, "File không có cookie Facebook dùng được")
        return ImportOutcome(True, uuid4(), "Đã nhập session-01")

    monkeypatch.setattr(env.services.sessions, "import_cookies", fake_import)
    files = [
        {"name": n, "content": f"{c} {LEAK}"} for n, c in (("a", "ok"), ("b", "bad"), ("c", "ok"))
    ]
    started = await env.client.post("/api/sessions/import-cookies", json={"files": files})
    assert started.status_code == 200
    assert started.json()["kind"] == "cookie-import"
    done = await wait_for(env, started.json()["id"])
    assert done["status"] == "DONE"
    assert [(i["file"], i["ok"]) for i in done["imports"]] == [  # type: ignore[attr-defined]
        ("a", True),
        ("b", False),
        ("c", True),
    ]
    assert LEAK not in str(done)
    assert LEAK not in started.text


async def test_import_cookies_fails_when_no_file_worked(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fbcrawler.core.application.sessions import ImportOutcome

    async def refuse(text: str) -> ImportOutcome:
        return ImportOutcome(False, None, "Cookie đã hết hạn hoặc bị từ chối")

    monkeypatch.setattr(env.services.sessions, "import_cookies", refuse)
    started = await env.client.post(
        "/api/sessions/import-cookies", json={"files": [{"name": "a", "content": "x"}]}
    )
    done = await wait_for(env, started.json()["id"])
    assert done["status"] == "FAILED"


async def test_import_cookies_limits_and_browser(env: Env) -> None:
    url = "/api/sessions/import-cookies"
    one = {"name": "a", "content": LEAK}
    for files in (
        [],
        [one] * 51,
        [{"name": "a", "content": "x" * 1_000_001}],
        [{"name": "a", "content": "é" * 600_000}],
    ):
        response = await env.client.post(url, json={"files": files})
        assert_error(response, 422, "VALIDATION_ERROR")
        assert LEAK not in response.text
    env.set_browser(None)
    assert_error(await env.client.post(url, json={"files": [one]}), 409, "BROWSER_NOT_SET")


async def test_import_cookies_one_file_raising_does_not_stop_the_others(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fbcrawler.core.application.sessions import ImportOutcome

    async def fake_import(text: str) -> ImportOutcome:
        if "boom" in text:
            raise RuntimeError(f"driver said {LEAK}")
        return ImportOutcome(True, uuid4(), "Đã nhập session-01")

    monkeypatch.setattr(env.services.sessions, "import_cookies", fake_import)
    files = [{"name": n, "content": c} for n, c in (("a", "ok"), ("b", "boom"), ("c", "ok"))]
    started = await env.client.post("/api/sessions/import-cookies", json={"files": files})
    done = await wait_for(env, started.json()["id"])
    assert done["status"] == "DONE"
    assert [(i["file"], i["ok"]) for i in done["imports"]] == [  # type: ignore[attr-defined]
        ("a", True),
        ("b", False),
        ("c", True),
    ]
    assert LEAK not in str(done)


# -- disk and logs ----------------------------------------------------------------------------


async def test_disk_reports_free_total_and_used(env: Env) -> None:
    (env.services.paths.base / "file.bin").write_bytes(b"x" * 100)
    body = (await env.client.get("/api/system/disk")).json()
    assert body["free_bytes"] > 0 and body["total_bytes"] >= body["free_bytes"]
    assert body["used_bytes"] >= 100


async def test_log_days_is_saved_and_old_logs_are_pruned_at_once(env: Env) -> None:
    import os

    logs = env.services.paths.logs
    logs.mkdir(parents=True, exist_ok=True)
    old = logs / "app.log.2020-01-01"
    old.write_text("x", encoding="utf-8")
    os.utime(old, (1_000_000, 1_000_000))
    keep = logs / "app.log"
    keep.write_text("x", encoding="utf-8")
    assert (await env.client.get("/api/system")).json()["log_days"] == 90
    response = await env.client.put("/api/system", json=system_body(env, log_days=30))
    assert response.status_code == 200 and response.json()["log_days"] == 30
    assert env.services.settings.load().log_days == 30
    assert not old.exists() and keep.exists()


async def test_saving_the_browser_and_headed_without_log_days_keeps_log_days(env: Env) -> None:
    env.services.settings.save(replace(env.services.settings.load(), log_days=12))
    body = system_body(env, headed_crawl=True)
    response = await env.client.put("/api/system", json=body)
    assert response.status_code == 200
    saved = env.services.settings.load()
    assert saved.log_days == 12 and saved.headed_crawl is True


async def test_log_days_out_of_range_is_refused(env: Env) -> None:
    for bad in (0, 3651):
        response = await env.client.put("/api/system", json=system_body(env, log_days=bad))
        assert response.status_code == 422


async def test_open_logs_opens_the_folder(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:

    opened: list[Path] = []
    monkeypatch.setattr(system, "open_folder", opened.append)
    response = await env.client.post("/api/system/open-logs")
    assert response.status_code == 204
    assert opened == [env.services.paths.logs] and env.services.paths.logs.is_dir()


async def test_open_logs_failure_is_a_conflict(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:

    def boom(path: Path) -> None:
        raise OSError("no opener")

    monkeypatch.setattr(system, "open_folder", boom)
    assert_error(await env.client.post("/api/system/open-logs"), 409, "OPEN_FAILED")


def test_open_folder_never_uses_a_shell(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import subprocess
    import sys

    from fbcrawler.core.adapters import disk

    seen: dict[str, object] = {}

    def fake_popen(argv: object, **kwargs: object) -> None:
        seen["argv"], seen["kwargs"] = argv, kwargs

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    monkeypatch.setattr(sys, "platform", "linux")
    disk.open_folder(tmp_path)
    assert seen["argv"] == ["xdg-open", str(tmp_path)]
    assert not seen["kwargs"].get("shell")  # type: ignore[attr-defined]
