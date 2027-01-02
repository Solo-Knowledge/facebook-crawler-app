"""Several visits at once, pausing and the number of browsers, in a real browser."""

from __future__ import annotations

from playwright.async_api import expect

from fbcrawler.core.adapters.database.work import Problem
from tests.ui.conftest import LiveApp


async def goto(live: LiveApp, route: str) -> None:
    await live.page.evaluate(f"location.hash = '#/{route}'")


def menu(live: LiveApp):  # type: ignore[no-untyped-def]
    return live.page.get_by_role("navigation", name="Menu chính")


async def two_groups(live: LiveApp) -> tuple[object, object]:
    first = await live.add_group(live.make_session("100"), "111", "Nhóm Một")
    second = await live.add_group(live.make_session("200"), "222", "Nhóm Hai")
    return first, second


async def test_two_visits_show_at_once_and_stop_separately(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    first, second = await two_groups(live)
    await live.request([first, second])  # type: ignore[list-item]
    await goto(live, "luot-chay")
    running = page.get_by_role("region", name="Đang chạy")
    await expect(running.get_by_role("heading")).to_have_count(2, timeout=5000)
    await expect(menu(live)).to_contain_text("Chạy ngầm: đang chạy 2 nhóm")
    await running.get_by_role("button", name="Dừng Nhóm Một").click()
    await expect(running.get_by_role("heading")).to_have_count(1, timeout=5000)
    await expect(running).to_contain_text("Nhóm Hai")
    await expect(running).not_to_contain_text("Nhóm Một")
    assert live.crawler.cancels == 1


async def test_pause_and_resume_from_the_menu(app_page: LiveApp) -> None:
    live = app_page
    first, _ = await two_groups(live)
    await live.request([first])  # type: ignore[list-item]
    await goto(live, "luot-chay")
    await expect(menu(live)).to_contain_text("Chạy ngầm: đang chạy 1 nhóm", timeout=5000)
    await menu(live).get_by_role("button", name="Tạm dừng tất cả").click()
    await expect(menu(live)).to_contain_text("Chạy ngầm: đang tạm dừng, chờ 1 nhóm chạy xong")
    live.crawler.release(first)  # type: ignore[arg-type]
    await expect(menu(live)).to_contain_text("Chạy ngầm: đã tạm dừng", timeout=5000)
    await menu(live).get_by_role("button", name="Tiếp tục").click()
    await expect(menu(live)).to_contain_text("Chạy ngầm: đang nghỉ", timeout=5000)
    assert live.errors == []


async def test_run_buttons_are_off_while_paused(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    await two_groups(live)
    await page.reload()
    await page.get_by_role("checkbox", name="Chọn nhóm Nhóm Một").check()
    run = page.get_by_role("button", name="Chạy ngay")
    await expect(run).to_be_enabled()
    await menu(live).get_by_role("button", name="Tạm dừng tất cả").click()
    await expect(run).to_be_disabled()
    await expect(run).to_have_attribute("title", "Chạy ngầm đang tạm dừng")
    await menu(live).get_by_role("button", name="Tiếp tục").click()
    await expect(run).to_be_enabled()


async def test_reopening_the_page_during_a_visit_shows_its_progress(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    first, _ = await two_groups(live)
    await live.request([first])  # type: ignore[list-item]
    await goto(live, "luot-chay")
    running = page.get_by_role("region", name="Đang chạy")
    await expect(running).to_contain_text("32/50", timeout=5000)
    await page.reload()
    await expect(running).to_contain_text("Nhóm Một")
    await expect(running).to_contain_text("32/50", timeout=5000)


async def test_number_of_browsers_is_saved_and_checked(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    await goto(live, "he-thong")
    await page.reload()
    panel = page.get_by_label("Chạy ngầm", exact=True).filter(has=page.locator("#max-browsers"))
    field = panel.get_by_label("Số trình duyệt chạy cùng lúc")
    save = panel.get_by_role("button", name="Lưu số trình duyệt")
    await expect(save).to_be_enabled()
    await expect(panel).to_contain_text("Muốn thay thư mục app thì tạm dừng tất cả trước.")
    for bad in ("0", "11"):
        await field.fill(bad)
        await expect(save).to_be_disabled()
        await expect(panel.get_by_role("alert")).to_contain_text("từ 1 đến 10")
    await field.fill("4")
    await save.click()
    await expect(panel.get_by_role("status")).to_be_visible()
    assert live.services.settings.load().max_browsers == 4
    await menu(live).get_by_role("button", name="Tạm dừng tất cả").click()
    await expect(panel).to_contain_text(
        "Không còn lượt nào chạy. Bây giờ có thể đóng app", timeout=5000
    )


async def test_a_problem_shows_in_the_menu_and_overview(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    await live.services.work.set_problem(Problem("BROWSER_FAILED", "Không mở được trình duyệt"))
    await goto(live, "tong-quan")
    link = menu(live).get_by_role("link", name="Chạy ngầm: đang vướng lỗi")
    await expect(link).to_have_attribute("href", "#/tong-quan")
    await expect(page.get_by_role("heading", level=1, name="Tổng quan")).to_be_visible()
    await expect(page.locator(".attention")).to_contain_text("Không mở được trình duyệt")
