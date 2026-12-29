"""Disk, logs and the connections line on the System screen, in a real browser."""

from __future__ import annotations

import pytest
from playwright.async_api import expect

from fbcrawler.api.routes import system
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
