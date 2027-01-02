"""Disk, logs and the connections line on the System screen, in a real browser."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from playwright.async_api import expect

from fbcrawler.api.routes import system
from fbcrawler.core.adapters.database.engine import open_database
from fbcrawler.core.adapters.windows_task import TaskState
from tests.support.task import FakeTask
from tests.ui.conftest import LiveApp

SERVER_LINE = "Kết nối SQL Server, PostgreSQL và MinIO: dành cho bản chạy trên server."


async def open_system(live: LiveApp) -> None:
    await live.page.evaluate("location.hash = '#/he-thong'")
    await live.page.reload()
    await expect(live.page.get_by_role("heading", level=1, name="Hệ thống")).to_be_visible()


async def test_disk_shows_free_and_used_space_and_reads_again(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    await open_system(live)
    panel = page.locator(".panel").filter(has=page.get_by_role("heading", name="Ổ đĩa"))
    await expect(panel).to_contain_text("Còn trống")
    await expect(panel).to_contain_text("App đang dùng")
    (live.services.paths.base / "grow.bin").write_bytes(b"x" * 3_000_000)
    await panel.get_by_role("button", name="Đọc lại").click()
    await expect(panel).to_contain_text("MB")
    assert live.errors == []


async def test_connections_are_one_line_for_the_server_build(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    await open_system(live)
    await expect(page.get_by_text(SERVER_LINE)).to_be_visible()
    assert await page.locator('[data-pending="connections"], [data-pending="disk"]').count() == 0


async def test_log_days_save_and_the_folder_opens(
    app_page: LiveApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    live, page = app_page, app_page.page
    opened: list[object] = []
    monkeypatch.setattr(system, "open_folder", opened.append)
    await open_system(live)
    # Enabled once the saved settings are in the form; before that they would replace the typing.
    await expect(page.get_by_role("button", name="Lưu thay đổi")).to_be_enabled()
    await page.get_by_label("Giữ nhật ký (ngày)").fill("14")
    await page.get_by_role("button", name="Lưu thay đổi").click()
    await expect(page.get_by_role("status").filter(has_text="Đã lưu")).to_be_visible()
    assert live.services.settings.load().log_days == 14
    async with page.expect_response("**/api/system/open-logs"):
        await page.get_by_role("button", name="Mở thư mục nhật ký").click()
    await expect(page.get_by_role("alert")).to_have_count(0)
    assert opened == [live.services.paths.logs]
    assert live.errors == []


async def test_the_data_folder_is_chosen_here_and_can_be_cancelled(
    app_page: LiveApp, tmp_path: Path
) -> None:
    live, page = app_page, app_page.page
    await open_system(live)
    await page.get_by_label("Thư mục mới cho file SQLite").fill(str(tmp_path / "moi"))
    await page.get_by_role("button", name="Đổi nơi lưu").click()
    notice = page.get_by_role("status").filter(has_text="Hãy đóng app rồi mở lại")
    await expect(notice).to_contain_text(str(tmp_path / "moi" / "fbcrawler.db"))
    await page.get_by_role("button", name="Hủy chuyển").click()
    await expect(notice).to_have_count(0)
    await expect(page.get_by_label("Thư mục mới cho file SQLite")).to_be_visible()
    assert live.services.settings.load().next_database is None
    assert live.errors == []


async def test_a_folder_that_holds_data_asks_before_using_it(
    app_page: LiveApp, tmp_path: Path
) -> None:
    live, page = app_page, app_page.page
    there = tmp_path / "co-san"
    there.mkdir()
    open_database(f"sqlite:///{there / 'fbcrawler.db'}").kw["bind"].dispose()
    await open_system(live)
    await page.get_by_label("Thư mục mới cho file SQLite").fill(str(there))
    await page.get_by_role("button", name="Đổi nơi lưu").click()
    await page.get_by_role("button", name="Dùng file có sẵn").click()
    await expect(
        page.get_by_role("status").filter(has_text="Hãy đóng app rồi mở lại")
    ).to_be_visible()
    assert live.services.settings.load().next_database_exists is True


async def test_the_windows_task_is_installed_removed_and_refused_on_the_system_screen(
    app_page: LiveApp,
) -> None:
    live, page = app_page, app_page.page
    task = FakeTask()
    live.services.task = task
    await open_system(live)
    panel = page.get_by_label("Tác vụ Windows")
    await expect(panel).to_contain_text("Chưa cài")
    await expect(panel).to_contain_text(
        "Windows gọi phần chạy ngầm mỗi 5 phút khi bạn đang đăng nhập, kể cả lúc khóa màn hình. "
        "Không cần mật khẩu Windows."
    )
    assert await panel.locator("input").count() == 0
    task.refusal = "Windows không cho tạo tác vụ (mã 0x80070005). Máy do công ty quản lý có thể chặn việc này."
    await panel.get_by_role("button", name="Cài tác vụ").click()
    await expect(panel.get_by_role("alert")).to_contain_text("0x80070005")
    await expect(panel).to_contain_text("Chưa cài")
    task.refusal = None
    await panel.get_by_role("button", name="Cài tác vụ").click()
    await expect(panel).to_contain_text("Đang hoạt động")
    await expect(panel).to_contain_text("Windows chưa gọi lần nào")
    await live.services.work.seen(datetime.now(UTC), by_task=True)
    await page.reload()
    await expect(panel).to_contain_text("Lần gọi gần nhất:")
    task.current = TaskState.WRONG_PROGRAM
    await page.reload()
    await expect(panel).to_contain_text("Trỏ tới thư mục app cũ; hãy cài lại")
    await panel.get_by_role("button", name="Cài lại tác vụ").click()
    await expect(panel).to_contain_text("Đang hoạt động")
    await panel.get_by_role("button", name="Gỡ tác vụ").click()
    await expect(panel).to_contain_text("Chưa cài")
    task.current = TaskState.DISABLED
    await page.reload()
    await expect(panel).to_contain_text("Đang bị tắt")
    task.current = TaskState.UNKNOWN
    await page.reload()
    await expect(panel).to_contain_text("Không đọc được tình trạng")
    assert live.errors == [] or all("409" in e for e in live.errors)


async def test_off_windows_the_panel_says_so_and_has_no_buttons(app_page: LiveApp) -> None:
    live, page = app_page, app_page.page
    await open_system(live)
    panel = page.get_by_label("Tác vụ Windows")
    await expect(panel).to_contain_text(
        "Chỉ có trên Windows. Trên máy này “Chạy ngay” vẫn chạy ngầm được."
    )
    assert await panel.get_by_role("button").count() == 0
