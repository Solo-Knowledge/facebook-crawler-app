"""The overview screen in a real browser, over data seeded through the real services."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from playwright.async_api import Page, expect

from fbcrawler.core.domain.results import RunResult
from tests.ui.conftest import LiveApp

NONE_TO_DO = "Không có việc cần xử lý"


async def open_overview(live: LiveApp) -> Page:
    page = live.page
    await page.evaluate("location.hash = '#/tong-quan'")
    await page.reload()
    await expect(page.get_by_role("heading", level=1, name="Tổng quan")).to_be_visible()
    return page


async def failed_run(live: LiveApp, target_id: UUID, reason: str) -> UUID:
    runs = live.services.runs
    run_id = await runs.start(target_id, UUID(int=1), {}, session_name="session-01")
    step = await runs.start_step(run_id, "DISCOVER")
    await runs.finish_step(step, RunResult.FAILED, reason, {})
    await runs.finish(run_id)
    return run_id


async def test_all_clear_says_so_only_after_an_answer(app_page: LiveApp) -> None:
    live = app_page
    session = live.make_session()
    await live.add_group(session)
    await live.services.sessions.start()
    await live.services.accounts.set_status(session, "READY", datetime.now(UTC))
    page = live.page
    held = []

    async def hold(route):  # type: ignore[no-untyped-def]
        held.append(route)  # never answered while loading

    await page.route("**/api/overview", hold)
    await page.evaluate("location.hash = '#/tong-quan'")
    await page.reload()
    await expect(page.get_by_role("heading", level=1, name="Tổng quan")).to_be_visible()
    await expect(page.get_by_text("Đang tải").first).to_be_visible()
    await expect(page.get_by_text(NONE_TO_DO)).to_have_count(0)
    await page.unroute("**/api/overview")
    await page.reload()
    await expect(page.get_by_text(NONE_TO_DO)).to_be_visible()


async def test_an_error_never_says_all_clear(app_page: LiveApp) -> None:
    page = app_page.page
    await page.route(
        "**/api/overview",
        lambda route: route.fulfill(
            status=500,
            content_type="application/json",
            body='{"code":"X","message":"Lỗi thử nghiệm"}',
        ),
    )
    await page.evaluate("location.hash = '#/tong-quan'")
    await page.reload()
    await expect(page.get_by_role("alert").filter(has_text="Lỗi thử nghiệm")).to_be_visible()
    await expect(page.get_by_text(NONE_TO_DO)).to_have_count(0)


async def test_a_problem_shows_goes_to_its_screen_and_goes_away(app_page: LiveApp) -> None:
    live = app_page
    session = live.make_session()
    await live.add_group(session, "111", "Nhóm một")
    await live.services.sessions.start()
    await live.services.accounts.set_status(session, "LOGIN_REQUIRED", datetime.now(UTC))
    page = await open_overview(live)
    await expect(page.get_by_role("heading", name="Cần xử lý (1)")).to_be_visible()
    item = page.locator(".attention li")
    await expect(item).to_contain_text("1 nhóm đang bật")
    await item.get_by_role("button", name="Đăng nhập").click()
    await expect(page.get_by_role("heading", level=1, name="Session")).to_be_visible()
    await live.services.accounts.set_status(session, "READY", datetime.now(UTC))
    await page.evaluate("location.hash = '#/tong-quan'")
    # An answer asked for before the change may still be on its way and is shown first; the
    # screen asks again every 10 seconds.
    await expect(page.get_by_text(NONE_TO_DO)).to_be_visible(timeout=15_000)


async def test_group_without_session_goes_to_groups(app_page: LiveApp) -> None:
    live = app_page
    session = live.make_session()
    target = await live.add_group(session)
    await live.services.sessions.start()
    await live.services.targets.assign([target], None)
    page = await open_overview(live)
    await page.locator(".attention li").get_by_role("button", name="Chọn session").click()
    await expect(page.get_by_role("heading", level=1, name="Nhóm")).to_be_visible()


async def test_failed_run_opens_that_run(app_page: LiveApp) -> None:
    live = app_page
    session = live.make_session()
    target = await live.add_group(session)
    await live.services.sessions.start()
    await live.services.accounts.set_status(session, "READY", datetime.now(UTC))
    run_id = await failed_run(live, target, "UNEXPECTED_ERROR")
    page = await open_overview(live)
    await page.get_by_role("button", name="Xem lượt chạy").click()
    await expect(page).to_have_url(f"{live.base}/#/luot-chay/{run_id}")
    # A later good run clears it.
    await live.seed_run(target)
    page = await open_overview(live)
    await expect(page.get_by_text(NONE_TO_DO)).to_be_visible()


async def test_figures_match_the_seed(app_page: LiveApp) -> None:
    live = app_page
    session = live.make_session()
    target = await live.add_group(session)
    await live.services.sessions.start()
    await live.seed_run(target)
    page = await open_overview(live)
    facts = page.locator("dl.facts")
    for label, value in (
        ("Bài mới", "3"),
        ("Tổng cộng bài đang lưu", "3"),
        ("Bình luận mới", "2"),
    ):
        await expect(facts.locator(f"dt:text-is('{label}') + dd")).to_have_text(value)
    await expect(page.get_by_label("Bài mới trong 7 ngày").locator(".bar")).to_have_count(7)
    await expect(
        page.get_by_label("Bài mới trong 7 ngày").locator(".bar-value").last
    ).to_have_text("3")


async def test_running_group_has_a_stop_button(app_page: LiveApp) -> None:
    live = app_page
    session = live.make_session()
    target = await live.add_group(session, "111", "Nhóm một")
    await live.services.sessions.start()
    page = await open_overview(live)
    await expect(page.get_by_text("Không có nhóm nào đang chạy")).to_be_visible()
    await live.request([target])
    await expect(page.locator("li").filter(has_text="Nhóm một")).to_contain_text(
        "Đang đọc bài: 32/50 bài"
    )
    await page.get_by_role("button", name="Dừng Nhóm một").click()
    await expect(page.get_by_text("Không có nhóm nào đang chạy")).to_be_visible()
    assert live.crawler.cancels == 1


async def test_landing_depends_on_the_setup(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    await live.open()
    await expect(page.get_by_role("heading", level=1, name="Thiết lập lần đầu")).to_be_visible()
    assert page.url.endswith("/#/")
    session = live.make_session()
    await live.services.sessions.start()
    await live.services.accounts.set_status(session, "READY", datetime.now(UTC))
    target = await live.add_group(session)
    await live.seed_run(target)
    await live.open()
    await expect(page.get_by_role("heading", level=1, name="Tổng quan")).to_be_visible()
    await expect(
        page.get_by_role("navigation", name="Menu chính").locator('[aria-current="page"]')
    ).to_have_text("Tổng quan")


async def test_an_expired_session_opens_the_overview_not_the_setup(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    session = live.make_session()
    await live.services.sessions.start()
    target = await live.add_group(session)
    await live.seed_run(target)
    await live.services.accounts.set_status(session, "LOGIN_REQUIRED", datetime.now(UTC))
    await live.open()
    await expect(page.get_by_role("heading", level=1, name="Tổng quan")).to_be_visible()
    await expect(page.get_by_text("cần đăng nhập lại")).to_be_visible()
