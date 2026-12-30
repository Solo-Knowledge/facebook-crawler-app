"""The Windows task: install, remove, refusal and the setup flag."""

from __future__ import annotations

from datetime import UTC, datetime

from fbcrawler.core.adapters.windows_task import TaskState
from tests.api.conftest import Env
from tests.api.test_routes import assert_error
from tests.support.task import FakeTask


def fake(env: Env) -> FakeTask:
    task = env.services.task
    assert isinstance(task, FakeTask)
    return task


async def test_install_and_remove(env: Env) -> None:
    body = (await env.client.get("/api/system/task")).json()
    assert body == {"state": "NOT_INSTALLED", "last_wake_at": None}
    assert (await env.client.get("/api/setup")).json()["task"] is False

    assert (await env.client.post("/api/system/task")).json()["state"] == "ACTIVE"
    assert (await env.client.get("/api/setup")).json()["task"] is True

    assert (await env.client.delete("/api/system/task")).json()["state"] == "NOT_INSTALLED"
    # A second removal is fine.
    assert (await env.client.delete("/api/system/task")).status_code == 200


async def test_a_moved_folder_is_not_an_active_task(env: Env) -> None:
    fake(env).current = TaskState.WRONG_PROGRAM
    assert (await env.client.get("/api/system/task")).json()["state"] == "WRONG_PROGRAM"
    assert (await env.client.get("/api/setup")).json()["task"] is False


async def test_a_refusal_is_a_conflict_with_the_message(env: Env) -> None:
    fake(env).refusal = "Windows không cho tạo tác vụ (mã 0x80070005). Máy do công ty quản lý."
    response = await env.client.post("/api/system/task")
    assert_error(response, 409, "TASK_FAILED")
    assert "0x80070005" in response.json()["message"]
    assert (await env.client.get("/api/system/task")).json()["state"] == "NOT_INSTALLED"


async def test_unsupported_systems_have_no_setup_step(env: Env) -> None:
    fake(env).current = TaskState.UNSUPPORTED
    assert (await env.client.get("/api/setup")).json()["task"] is None


async def test_the_last_wake_of_windows_is_shown(env: Env) -> None:
    now = datetime.now(UTC)
    await env.services.work.seen(now, by_task=True)
    body = (await env.client.get("/api/system/task")).json()
    assert body["last_wake_at"] is not None
