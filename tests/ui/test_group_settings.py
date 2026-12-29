"""Profiles, turning groups off and pausing sessions, in a real browser against the real API."""

from __future__ import annotations

from playwright.async_api import Locator, expect

from tests.ui.conftest import LiveApp

CAP = "Số bài mỗi lượt"
MINUTES = "Thời gian tối đa mỗi lượt (phút)"


async def two_groups(live: LiveApp) -> None:
    session = live.make_session()
    await live.add_group(session, "111", "Nhóm một")
    await live.add_group(session, "222", "Nhóm hai")
    await live.page.reload()
    await expect(live.page.get_by_role("row").filter(has_text="Nhóm hai")).to_be_visible()


def row(live: LiveApp, name: str) -> Locator:
    return live.page.get_by_role("row").filter(has_text=name)


async def open_profiles(live: LiveApp) -> Locator:
    await live.page.get_by_role("button", name="Bộ cấu hình", exact=True).click()
    dialog = live.page.get_by_role("dialog", name="Bộ cấu hình")
    await expect(dialog).to_be_visible()
    return dialog


async def close(dialog: Locator) -> None:
    await dialog.get_by_role("button", name="Đóng").click()
    await expect(dialog).to_have_count(0)


async def create_profile(dialog: Locator, name: str, cap: str, minutes: str) -> None:
    await dialog.get_by_label("Tên bộ cấu hình").fill(name)
    await dialog.get_by_label(CAP, exact=True).fill(cap)
    await dialog.get_by_label(MINUTES, exact=True).fill(minutes)
    await dialog.get_by_role("button", name="Tạo bộ", exact=True).click()
    await expect(dialog.get_by_role("row").filter(has_text=name)).to_be_visible()


async def choose_both(live: LiveApp) -> None:
    await live.page.get_by_role("checkbox", name="Chọn tất cả nhóm").check()


async def apply_profile(live: LiveApp, name: str) -> None:
    page = live.page
    await page.get_by_role("button", name="Cấu hình", exact=True).click()
    dialog = page.get_by_role("dialog", name="Cấu hình nhóm")
    await dialog.get_by_label("Chọn bộ cấu hình").select_option(label=name)
    await dialog.get_by_role("button", name="Áp dụng").click()
    await expect(dialog).to_have_count(0)


async def test_shared_profile_edits_reach_every_group(app_page: LiveApp) -> None:
    live = app_page
    await two_groups(live)
    dialog = await open_profiles(live)
    await create_profile(dialog, "Quét nhanh", "10", "5")
    stored = {p.name: p for p in await live.services.profiles.list()}
    assert stored["Quét nhanh"].limits.max_posts == 10
    assert stored["Quét nhanh"].limits.step_seconds == 300  # shown in minutes, stored in seconds
    await close(dialog)

    await choose_both(live)
    await apply_profile(live, "Quét nhanh")
    for name in ("Nhóm một", "Nhóm hai"):
        await expect(row(live, name)).to_contain_text("Quét nhanh")
        await expect(row(live, name)).to_contain_text("10 bài")

    dialog = await open_profiles(live)
    await dialog.get_by_role("button", name="Sửa Quét nhanh").click()
    await dialog.get_by_label(CAP, exact=True).fill("7")
    await dialog.get_by_role("button", name="Lưu thay đổi").click()
    await close(dialog)
    for name in ("Nhóm một", "Nhóm hai"):
        await expect(row(live, name)).to_contain_text("7 bài")
    assert live.errors == []


async def test_own_limits_for_one_group(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    await two_groups(live)
    await row(live, "Nhóm một").get_by_role("checkbox").check()
    await page.get_by_role("button", name="Cấu hình", exact=True).click()
    dialog = page.get_by_role("dialog", name="Cấu hình nhóm")
    await dialog.get_by_role("radio", name="Tự đặt riêng").check()
    await dialog.get_by_label(CAP, exact=True).fill("9")
    await dialog.get_by_label("Đọc bình luận", exact=True).uncheck()
    await dialog.get_by_role("button", name="Áp dụng").click()
    await expect(dialog).to_have_count(0)
    await expect(row(live, "Nhóm một")).to_contain_text("Tự đặt riêng")
    await expect(row(live, "Nhóm một")).to_contain_text("9 bài")
    await expect(row(live, "Nhóm hai")).not_to_contain_text("Tự đặt riêng")
    own = next(t for t in await live.services.targets.list() if t.name == "Nhóm một").own_limits
    assert own is not None
    assert (own.max_posts, own.comment_posts) == (9, 0)


async def test_comment_checkbox_off_is_zero_and_on_is_twenty(app_page: LiveApp) -> None:
    live = app_page
    await two_groups(live)
    dialog = await open_profiles(live)
    await dialog.get_by_label("Đọc bình luận", exact=True).uncheck()
    await expect(dialog.get_by_label("Số bài đọc bình luận mỗi lượt")).to_have_count(0)
    await dialog.get_by_label("Đọc bình luận", exact=True).check()
    await expect(dialog.get_by_label("Số bài đọc bình luận mỗi lượt")).to_have_value("20")


async def test_delete_used_profile_needs_a_replacement(app_page: LiveApp) -> None:
    live = app_page
    await two_groups(live)
    dialog = await open_profiles(live)
    await create_profile(dialog, "Quét nhanh", "10", "5")
    await close(dialog)
    await row(live, "Nhóm một").get_by_role("checkbox").check()
    await apply_profile(live, "Quét nhanh")
    await expect(row(live, "Nhóm một")).to_contain_text("Quét nhanh")

    dialog = await open_profiles(live)
    await expect(dialog.get_by_role("button", name="Xóa Mặc định")).to_be_disabled()
    await dialog.get_by_role("button", name="Xóa Quét nhanh").click()
    confirm = dialog.get_by_role("button", name="Xóa bộ", exact=True)
    await expect(confirm).to_be_disabled()
    await dialog.get_by_label("Bộ thay thế").select_option(label="Mặc định")
    await confirm.click()
    await expect(dialog.get_by_role("row").filter(has_text="Quét nhanh")).to_have_count(0)
    await close(dialog)
    await expect(row(live, "Nhóm một")).not_to_contain_text("Quét nhanh")


async def test_profile_errors_show_in_the_dialog(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    await two_groups(live)
    dialog = await open_profiles(live)
    await dialog.get_by_label("Tên bộ cấu hình").fill("mặc định")
    await dialog.get_by_role("button", name="Tạo bộ", exact=True).click()
    await expect(dialog.get_by_role("alert")).to_contain_text("Tên bộ cấu hình")
    await close(dialog)

    # A profile deleted behind the dialog's back: applying it reports the API message.
    dialog = await open_profiles(live)
    await create_profile(dialog, "Tạm", "10", "5")
    await close(dialog)
    await choose_both(live)
    await page.get_by_role("button", name="Cấu hình", exact=True).click()
    config = page.get_by_role("dialog", name="Cấu hình nhóm")
    await config.get_by_label("Chọn bộ cấu hình").select_option(label="Tạm")
    tmp = next(p for p in await live.services.profiles.list() if p.name == "Tạm")
    await live.services.profiles.delete(tmp.id, None)
    await config.get_by_role("button", name="Áp dụng").click()
    await expect(config.get_by_role("alert")).to_contain_text("Không có bộ cấu hình này")


async def test_turn_a_group_off_and_on(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    await two_groups(live)
    await row(live, "Nhóm một").get_by_role("checkbox").check()
    await page.get_by_role("button", name="Tắt", exact=True).click()
    await expect(row(live, "Nhóm một")).to_contain_text("Đã tắt")
    await expect(row(live, "Nhóm hai")).not_to_contain_text("Đã tắt")
    await page.get_by_role("button", name="Chạy ngay").click()
    await expect(page.get_by_role("alert")).to_contain_text("Nhóm đang tắt")
    assert live.crawler.started == []
    await page.get_by_role("button", name="Bật", exact=True).click()
    await expect(row(live, "Nhóm một")).not_to_contain_text("Đã tắt")


async def test_pause_and_resume_a_session(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    session = live.make_session()
    await live.add_group(session, "111", "Nhóm một")
    await live.services.sessions.start()  # the app does this at launch: sessions join the database
    await page.reload()
    await (
        page.get_by_role("navigation", name="Menu chính")
        .get_by_role("link", name="Session", exact=True)
        .click()
    )
    line = page.get_by_role("row").filter(has_text="100")
    await expect(line.locator(".tag", has_text="Tạm dừng")).to_have_count(0)
    await line.get_by_role("button", name="Tạm dừng", exact=False).first.click()
    await expect(line.locator(".tag", has_text="Tạm dừng")).to_be_visible()
    await expect(line.locator(".tag", has_text="Chưa kiểm tra")).to_be_visible()
    await line.get_by_role("button", name="Tiếp tục").click()
    await expect(line.locator(".tag", has_text="Tạm dừng")).to_have_count(0)
    assert live.errors == []


async def test_a_limit_can_be_cleared_and_typed_again(app_page: LiveApp) -> None:
    live = app_page
    await two_groups(live)
    dialog = await open_profiles(live)
    box = dialog.get_by_label("Số bài đọc bình luận mỗi lượt")
    await expect(box).to_have_value("20")
    await box.fill("")
    await expect(box).to_have_value("")
    await expect(dialog.get_by_label("Đọc bình luận", exact=True)).to_be_checked()
    await box.press_sequentially("5")
    await dialog.get_by_label(CAP, exact=True).fill("")
    await dialog.get_by_label("Tên bộ cấu hình").fill("Ít bình luận")
    await expect(dialog.get_by_label(CAP, exact=True)).to_have_value("50")  # empty is not kept
    await dialog.get_by_role("button", name="Tạo bộ", exact=True).click()
    await expect(dialog.get_by_role("row").filter(has_text="Ít bình luận")).to_be_visible()
    stored = {p.name: p.limits for p in await live.services.profiles.list()}["Ít bình luận"]
    assert (stored.comment_posts, stored.max_posts) == (5, 50)
