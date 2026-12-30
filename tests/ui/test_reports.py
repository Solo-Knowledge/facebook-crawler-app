"""The reports screen in a real browser, over data seeded through the real services."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

from playwright.async_api import Locator, Page, expect

from tests.ui.conftest import LiveApp

VIETNAM = timezone(timedelta(hours=7))


def vietnam_today() -> str:
    return datetime.now(UTC).astimezone(VIETNAM).date().isoformat()


async def seed(live: LiveApp) -> None:
    """Two groups under two sessions, one finished run each (3 posts, 2 comments)."""
    first = live.make_session("100")
    second = live.make_session("200")
    a = await live.add_group(first, "111", "Nhóm một")
    b = await live.add_group(second, "222", "Nhóm hai")
    await live.seed_run(a, "session-01")
    await live.seed_run(b, "session-02")


async def open_reports(live: LiveApp) -> Page:
    page = live.page
    await page.evaluate("location.hash = '#/bao-cao'")
    await page.reload()
    await expect(page.get_by_role("heading", level=1, name="Báo cáo")).to_be_visible()
    return page


def table(page: Page, name: str) -> Locator:
    return page.get_by_role("table", name=name)


def figure_row(page: Page, label: str) -> Locator:
    return table(page, "Chỉ số vận hành").get_by_role("row").filter(has_text=label)


async def test_default_period_is_the_last_seven_vietnam_days(app_page: LiveApp) -> None:
    page = await open_reports(app_page)
    today = datetime.now(UTC).astimezone(VIETNAM).date()
    await expect(page.get_by_label("Đến ngày")).to_have_value(today.isoformat())
    await expect(page.get_by_label("Từ ngày")).to_have_value(
        (today - timedelta(days=6)).isoformat()
    )
    assert app_page.errors == []


async def test_tables_show_the_seeded_figures(app_page: LiveApp) -> None:
    live = app_page
    await seed(live)
    page = await open_reports(live)
    days = table(page, "Báo cáo theo ngày")
    await expect(days.get_by_role("row")).to_have_count(8)  # header and seven days
    today_row = days.get_by_role("row").nth(1)  # the newest day comes first
    await expect(today_row.get_by_role("cell").nth(1)).to_have_text("6")  # new
    await expect(today_row.get_by_role("cell").nth(5)).to_have_text("4")  # comments
    for name in ("Nhóm một", "Nhóm hai"):
        row = table(page, "Báo cáo theo nhóm").get_by_role("row").filter(has_text=name)
        await expect(row.get_by_role("cell").nth(1)).to_have_text("3")
    for name in ("session-01", "session-02"):
        row = table(page, "Báo cáo theo session").get_by_role("row").filter(has_text=name)
        await expect(row.get_by_role("cell").nth(2)).to_have_text("3")
    await expect(figure_row(page, "Số lượt chạy")).to_contain_text("2")
    await expect(figure_row(page, "Lượt đầu tiên")).to_contain_text("2")
    await expect(figure_row(page, "Bình luận")).to_contain_text("2 một phần (100%)")
    await expect(page.get_by_text("Mỗi bài tính một lần mỗi ngày")).to_be_visible()
    await expect(page.get_by_text("tổng các session có thể lớn hơn tổng chung")).to_be_visible()
    assert live.errors == []


async def test_percentages_are_of_complete_partial_and_failed(app_page: LiveApp) -> None:
    live = app_page
    await seed(live)
    page = await open_reports(live)
    # No run is COMPLETE, PARTIAL or FAILED in the feed: the percentage is a dash, not 0%.
    await expect(figure_row(page, "Đọc bài đầy đủ")).to_contain_text("0 (—)")
    await expect(figure_row(page, "Bình luận")).to_contain_text("0 đầy đủ (0%)")


async def test_filters_by_group_and_session(app_page: LiveApp) -> None:
    live = app_page
    await seed(live)
    page = await open_reports(live)
    await page.get_by_label("Nhóm", exact=True).select_option(label="Nhóm một")
    groups = table(page, "Báo cáo theo nhóm")
    await expect(groups.get_by_role("row")).to_have_count(2)
    await expect(
        table(page, "Báo cáo theo ngày").get_by_role("row").nth(1).get_by_role("cell").nth(1)
    ).to_have_text("3")
    await page.get_by_label("Nhóm", exact=True).select_option(label="Tất cả nhóm")
    await page.get_by_label("Session", exact=True).select_option(label="session-02")
    sessions = table(page, "Báo cáo theo session")
    await expect(sessions.get_by_role("row")).to_have_count(2)
    last = table(page, "Báo cáo theo ngày").get_by_role("row").nth(1)
    await expect(last.get_by_role("cell").nth(1)).to_have_text("3")
    await expect(last.get_by_role("cell").nth(5)).to_have_text("Không tách được theo session")


async def test_removed_group_is_still_selectable(app_page: LiveApp) -> None:
    live = app_page
    await seed(live)
    [target] = [t for t in await live.services.targets.list() if t.external_id == "222"]
    await live.services.targets.remove([target.id])
    page = await open_reports(live)
    option = page.get_by_label("Nhóm", exact=True).locator("option", has_text="Nhóm hai")
    await expect(option).to_have_text("Nhóm hai (đã xóa)")
    await page.get_by_label("Nhóm", exact=True).select_option(label="Nhóm hai (đã xóa)")
    row = table(page, "Báo cáo theo nhóm").get_by_role("row").filter(has_text="Nhóm hai")
    await expect(row).to_contain_text("(đã xóa)")


async def test_unbuilt_figures_are_named_not_zeroed(app_page: LiveApp) -> None:
    live = app_page
    await seed(live)
    page = await open_reports(live)
    await expect(figure_row(page, "Lượt trễ")).to_contain_text("Chưa có lịch")
    await expect(figure_row(page, "File mới")).to_contain_text("Chưa triển khai")


async def test_no_data_and_api_error(app_page: LiveApp) -> None:
    live = app_page
    page = await open_reports(live)
    await expect(page.get_by_text("Chưa có dữ liệu trong khoảng này")).to_be_visible()
    await expect(table(page, "Báo cáo theo ngày")).to_have_count(0)

    async def fail(route) -> None:  # type: ignore[no-untyped-def]
        await route.fulfill(
            status=500,
            content_type="application/json",
            body='{"code":"BOOM","message":"Không tải được báo cáo"}',
        )

    await page.route("**/api/reports?*", fail)
    await page.get_by_label("Từ ngày").fill(
        (datetime.now(UTC) - timedelta(days=9)).date().isoformat()
    )
    await expect(page.get_by_role("alert")).to_contain_text("Không tải được báo cáo")
