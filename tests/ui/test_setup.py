"""First-time setup in a real browser: four steps, each unlocked by the one before."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from uuid import UUID

import pytest
from playwright.async_api import Locator, Page, expect

from fbcrawler.api.routes import system
from fbcrawler.core.adapters.browser.installed import BrowserLaunchError
from fbcrawler.core.adapters.windows_task import TaskState
from fbcrawler.core.config.settings import AppSettings
from fbcrawler.core.domain.results import RunResult
from tests.support.task import FakeTask
from tests.ui.conftest import LiveApp

BROWSER = "/opt/browser/chrome"  # the path the fixture saves


def step(page: Page, key: str) -> Locator:
    return page.locator(f'[data-step="{key}"]')


async def open_setup(live: LiveApp) -> Page:
    """Open the app on an empty address, as the exe does."""
    await live.open()
    await expect(
        live.page.get_by_role("heading", level=1, name="Thiết lập lần đầu")
    ).to_be_visible()
    return live.page


async def reload_setup(live: LiveApp) -> None:
    await live.page.evaluate("location.hash = '#/thiet-lap'")
    await live.page.reload()
    await expect(
        live.page.get_by_role("heading", level=1, name="Thiết lập lần đầu")
    ).to_be_visible()


def mark_tested(live: LiveApp, path: str | None = BROWSER) -> None:
    settings = live.services.settings.load()
    live.services.settings.save(AppSettings(**{**settings.__dict__, "tested_browser": path}))


async def ready_session(live: LiveApp) -> UUID:
    session = live.make_session()
    await live.services.sessions.start()
    await live.services.accounts.set_status(session, "READY", datetime.now(UTC))
    return session


async def failed_run(live: LiveApp, target_id: UUID, reason: str) -> UUID:
    runs = live.services.runs
    run_id = await runs.start(target_id, UUID(int=1), {}, session_name="session-01")
    feed = await runs.start_step(run_id, "DISCOVER")
    await runs.finish_step(feed, RunResult.FAILED, reason, {})
    await runs.finish(run_id)
    return run_id


async def failed_run_that_read(live: LiveApp, target_id: UUID) -> None:
    runs = live.services.runs
    run_id = await runs.start(target_id, UUID(int=1), {}, session_name="session-01")
    feed = await runs.start_step(run_id, "DISCOVER")
    await runs.finish_step(feed, RunResult.COMPLETE, None, {})
    await runs.finish(run_id)


async def test_a_new_app_opens_on_the_setup_and_each_step_waits_for_the_one_before(
    app_page: LiveApp,
) -> None:
    live = app_page
    page = await open_setup(live)
    await expect(step(page, "browser")).to_have_attribute("data-state", "open")
    for key in ("session", "group", "run"):
        await expect(step(page, key)).to_have_attribute("data-state", "locked")
        assert await step(page, key).locator("button:not(:disabled)").count() == 0
    mark_tested(live)
    await reload_setup(live)
    await expect(step(page, "browser")).to_have_attribute("data-state", "done")
    await expect(step(page, "session")).to_have_attribute("data-state", "open")
    await expect(step(page, "group")).to_have_attribute("data-state", "locked")
    await expect(page.get_by_role("button", name="Đăng nhập session mới")).to_be_enabled()
    await expect(page.get_by_role("button", name="Nhập cookie")).to_be_enabled()
    session = await ready_session(live)
    await reload_setup(live)
    await expect(step(page, "session")).to_have_attribute("data-state", "done")
    await expect(step(page, "group")).to_have_attribute("data-state", "open")
    await expect(step(page, "run")).to_have_attribute("data-state", "locked")
    await live.add_group(session)
    await reload_setup(live)
    await expect(step(page, "group")).to_have_attribute("data-state", "done")
    await expect(step(page, "run")).to_have_attribute("data-state", "open")
    assert live.errors == []


async def test_one_button_tries_the_browser_and_saves_the_one_that_works(
    app_page: LiveApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = app_page

    async def fake_try(path: str) -> str:
        if path.endswith("bad"):
            raise BrowserLaunchError(path, None, "1.0", "Không tìm thấy trình duyệt")
        return "Trình duyệt hoạt động bình thường"

    monkeypatch.setattr(system, "try_browser", fake_try)
    page = await open_setup(live)
    box = page.get_by_label("Đường dẫn trình duyệt")
    await expect(box).to_have_value(BROWSER)
    await box.fill("/opt/browser/bad")
    await page.get_by_role("button", name="Mở thử và lưu").click()
    await expect(page.get_by_role("alert").filter(has_text="Không tìm thấy")).to_be_visible()
    await expect(step(page, "browser")).to_have_attribute("data-state", "open")
    assert live.services.settings.load().browser_path == BROWSER
    await box.fill("/opt/browser/good")
    await expect(page.get_by_role("alert")).to_have_count(0)  # it was about the other path
    await page.get_by_role("button", name="Mở thử và lưu").click()
    await expect(step(page, "browser")).to_have_attribute("data-state", "done")
    await expect(step(page, "session")).to_have_attribute("data-state", "open")
    assert live.services.settings.load().browser_path == "/opt/browser/good"
    assert live.services.settings.load().tested_browser == "/opt/browser/good"
    assert live.errors == []


async def test_a_failed_trial_run_shows_its_reason_and_the_step_stays_open(
    app_page: LiveApp,
) -> None:
    live = app_page
    mark_tested(live)
    session = await ready_session(live)
    target = await live.add_group(session)
    page = await open_setup(live)
    await step(page, "run").get_by_role("button", name="Chạy thử").click()
    await expect(step(page, "run")).to_contain_text("Đang chạy thử")
    while not live.crawler.started:
        await asyncio.sleep(0.02)
    run_id = await failed_run(live, target, "UNEXPECTED_ERROR")
    live.crawler.release(target)
    await expect(step(page, "run").get_by_role("alert")).to_contain_text("Lỗi không mong đợi")
    await expect(step(page, "run")).to_have_attribute("data-state", "open")
    await expect(step(page, "run").get_by_role("link", name="Xem lượt chạy")).to_have_attribute(
        "href", f"#/luot-chay/{run_id}"
    )
    await expect(page.get_by_role("button", name="Vào Tổng quan")).to_have_count(0)
    # It can be tried again.
    await expect(step(page, "run").get_by_role("button", name="Chạy thử")).to_be_enabled()
    assert live.errors == []


async def test_a_good_trial_run_finishes_the_setup_and_the_next_start_opens_the_overview(
    app_page: LiveApp,
) -> None:
    live = app_page
    mark_tested(live)
    session = await ready_session(live)
    target = await live.add_group(session)
    page = await open_setup(live)
    await step(page, "run").get_by_role("button", name="Chạy thử").click()
    while not live.crawler.started:
        await asyncio.sleep(0.02)
    run_id = await live.seed_run(target)
    live.crawler.release(target)
    await expect(step(page, "run")).to_have_attribute("data-state", "done")
    await expect(step(page, "run").get_by_role("link", name="Xem lượt chạy")).to_have_attribute(
        "href", f"#/luot-chay/{run_id}"
    )
    await page.get_by_role("button", name="Vào Tổng quan").click()
    await expect(page.get_by_role("heading", level=1, name="Tổng quan")).to_be_visible()
    await live.open()
    await expect(page.get_by_role("heading", level=1, name="Tổng quan")).to_be_visible()
    assert live.errors == []


async def test_later_goes_to_the_groups_and_the_system_button_comes_back(
    app_page: LiveApp,
) -> None:
    live = app_page
    page = await open_setup(live)
    await page.get_by_role("button", name="Để sau").click()
    await expect(page.get_by_role("heading", level=1, name="Nhóm")).to_be_visible()
    await (
        page.get_by_role("navigation", name="Menu chính")
        .get_by_role("link", name="Hệ thống")
        .click()
    )
    await page.get_by_role("button", name="Thiết lập lần đầu").click()
    await expect(page.get_by_role("heading", level=1, name="Thiết lập lần đầu")).to_be_visible()
    await expect(page).to_have_url(f"{live.base}/#/thiet-lap")


async def test_a_trial_user_with_everything_lands_on_the_overview(app_page: LiveApp) -> None:
    live = app_page
    session = await ready_session(live)
    target = await live.add_group(session)
    await live.seed_run(target)  # never tested the browser here, but a run read posts
    await live.open()
    await expect(live.page.get_by_role("heading", level=1, name="Tổng quan")).to_be_visible()
    assert live.errors == []


async def test_a_setup_error_does_not_leave_the_page_blank(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page

    async def broken(route):  # type: ignore[no-untyped-def]
        await route.fulfill(status=500, content_type="application/json", body="{}")

    await page.route("**/api/setup", broken)
    await live.open()
    await expect(page.get_by_role("heading", level=1, name="Nhóm")).to_be_visible()


async def test_without_a_windows_task_setup_has_four_steps(app_page: LiveApp) -> None:
    live = app_page
    page = await open_setup(live)
    await expect(page.get_by_text("Bốn bước")).to_be_visible()
    await expect(step(page, "task")).to_have_count(0)


async def test_the_task_step_can_be_skipped_and_never_blocks_the_end(app_page: LiveApp) -> None:
    live = app_page
    live.services.task = FakeTask()
    mark_tested(live)
    session = await ready_session(live)
    target = await live.add_group(session)
    await failed_run_that_read(live, target)
    page = live.page
    await reload_setup(live)
    await expect(page.get_by_text("Năm bước")).to_be_visible()
    task = step(page, "task")
    await expect(task).to_have_attribute("data-state", "open")
    await expect(task).to_contain_text("Không cần mật khẩu Windows")
    assert await task.locator("input").count() == 0
    await expect(page.get_by_role("button", name="Vào Tổng quan")).to_be_enabled()
    await task.get_by_role("button", name="Bỏ qua").click()
    await expect(task).to_contain_text("Đã bỏ qua")
    await expect(page.get_by_role("button", name="Vào Tổng quan")).to_be_enabled()
    assert live.services.task.state() is TaskState.NOT_INSTALLED
    assert live.errors == []


async def test_the_task_step_installs_the_task(app_page: LiveApp) -> None:
    live = app_page
    live.services.task = FakeTask()
    page = await open_setup(live)
    task = step(page, "task")
    await task.get_by_role("button", name="Cài tác vụ").click()
    await expect(task).to_have_attribute("data-state", "done")
    assert live.services.task.state() is TaskState.ACTIVE
    assert live.errors == []
